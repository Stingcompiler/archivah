"use client";

import { useRouter } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";
import { AppShell } from "@/components/AppShell";
import { useObjectUrl } from "@/components/Picture";
import { Banner, Button, Card, FileButton, Input, PageTitle, Problem, Select, Skeleton } from "@/components/ui";
import { api } from "@/lib/api";
import { DeviceFull, keepCapture, uploadCapture } from "@/lib/captures";
import { db, getMeta, type OutboxItem, setMeta } from "@/lib/db";
import { useOnline, useParam, useSession } from "@/lib/hooks";
import { latinDigits, money, parseMoney, today } from "@/lib/money";
import { useRemote } from "@/lib/remote";
import { createClaim, discardRejected } from "@/lib/sync";
import type { Account, Payer } from "@/lib/types";

interface Reading { id: string; status: "waiting" | "done" | "failed"; reference: string; amount: number | null; paid_on: string | null }

const EMPTY = { payer_id: "", payer_name: "", reference: "", amount: "", paid_on: "", purpose: "" };
type Form = typeof EMPTY;
/** The form as it was left: the phone may close the app while its own camera is open. */
interface Draft { form: Form; account: string; capture?: string }
interface Begin extends Draft { refused?: OutboxItem; restored: boolean }

async function beginning(fix: string): Promise<Begin> {
  const refused = fix ? await db.outbox.where("entity_id").equals(fix).filter((i) => i.state === "rejected").first() : undefined;
  if (refused) {
    const p = refused.payload as unknown as Record<keyof Form, string> & { amount: number; account_id: string | null; capture_id: string | null };
    return { refused, restored: false, account: p.account_id ?? "", capture: p.capture_id ?? undefined, form: {
      payer_id: p.payer_id, payer_name: p.payer_name, reference: p.reference, amount: money(p.amount), paid_on: p.paid_on, purpose: p.purpose } };
  }
  const left = await getMeta<Draft>("claim_draft");
  return left ? { ...left, restored: true } : { form: { ...EMPTY, paid_on: today() }, account: "", restored: false };
}
const pause = (ms: number) => new Promise((done) => setTimeout(done, ms));

/** The number given by the bank: at least four signs with a digit among them. The server checks the same. */
const badReference = (text: string) => {
  const key = latinDigits(text).replace(/[^\p{L}\p{N}]/gu, "");
  return key.length < 4 || !/\d/.test(key);
};

function PayerFields({ form, change, errors }:
  { form: Form; change: (more: Partial<Form>) => void; errors: Partial<Record<keyof Form, string>> }) {
  const q = latinDigits(form.payer_id).trim();
  const [asked, setAsked] = useState("");
  useEffect(() => {
    const timer = setTimeout(() => setAsked(q), 350);
    return () => clearTimeout(timer);
  }, [q]);
  const { data } = useRemote<{ payers: Payer[] }>(asked.length >= 2 ? `/payers?${new URLSearchParams({ q: asked })}` : null);
  const exact = data?.payers.find((p) => p.external_id === q);
  const given = useRef(""); // a name that came with a number leaves with it
  const fill = (payer_id: string, payer_name: string) => { given.current = payer_name; change({ payer_id, payer_name }); };
  useEffect(() => { if (exact) fill(form.payer_id, exact.name); }, [exact?.id]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <>
      <Input label="رقم الدافع" value={form.payer_id} dir="ltr" autoComplete="off" onChange={(e) => change({ payer_id: e.target.value,
        ...(given.current && given.current === form.payer_name && { payer_name: "" }) })}
        hint={exact ? undefined : "الرقم الجامعي أو رقم العميل. اتركه فارغاً إن لم يُعرف."} />
      {!exact && Boolean(data?.payers.length) && (
        <ul className="flex flex-col gap-2" aria-label="دافعون مشابهون">
          {data!.payers.slice(0, 4).map((p) => (
            <li key={p.id}>
              <Button kind="secondary" full onClick={() => fill(p.external_id, p.name)}>
                {p.name} · <bdi dir="ltr">{p.external_id}</bdi>
              </Button>
            </li>
          ))}
        </ul>
      )}
      <Input label="اسم الدافع" value={form.payer_name} readOnly={Boolean(exact)} error={errors.payer_name} maxLength={200}
        onChange={(e) => change({ payer_name: e.target.value })} />
    </>
  );
}

function ClaimForm({ begin }: { begin: Begin }) {
  const router = useRouter();
  const online = useOnline();
  const { data } = useRemote<{ accounts: Account[] }>("/accounts", true);
  const accounts = data?.accounts.filter((a) => a.active) ?? [];
  const [account, setAccount] = useState(begin.account);
  const [form, setForm] = useState<Form>(begin.form);
  const [restored, setRestored] = useState(begin.restored);
  const [busy, setBusy] = useState(false);
  const [preparing, setPreparing] = useState(false);
  const [errors, setErrors] = useState<Partial<Record<keyof Form | "picture" | "save", string>>>({});
  const [capture, setCapture] = useState(begin.capture);
  const [picture, setPicture] = useState<ArrayBuffer>();
  const [reading, setReading] = useState<"" | "busy" | "done" | "failed">("");
  const [saved, setSaved] = useState(0);
  const url = useObjectUrl(picture);
  const kept = useRef(begin.capture);
  const picking = useRef<Promise<void>>(undefined);
  const saving = useRef(false);
  const box = useRef<HTMLFormElement>(null);
  const touched = useRef(new Set<keyof Form>());
  const chosen = accounts.find((a) => a.id === account) ?? (accounts.length === 1 ? accounts[0] : undefined);

  useEffect(() => { if (begin.capture) void db.captures.get(begin.capture).then((c) => setPicture(c?.data)); }, [begin.capture]);
  useEffect(() => {
    if (begin.refused || saving.current) return;
    const typed = capture || form.payer_id || form.payer_name || form.reference || form.amount;
    void (typed ? setMeta("claim_draft", { form, account, capture } satisfies Draft) : db.meta.delete("claim_draft"));
  }, [begin.refused, form, account, capture]);

  const change = (more: Partial<Form>) => {
    for (const name of Object.keys(more)) touched.current.add(name as keyof Form);
    setForm((now) => ({ ...now, ...more }));
    setErrors({});
    setSaved(0);
  };

  /** Fills what the person has not typed. They look at it before saving (R15). */
  async function read(id: string) {
    setReading("busy");
    try {
      await uploadCapture(id);
      let answer = await api<Reading>("/readings", { method: "POST", body: { capture_id: id } });
      for (let i = 0; answer.status === "waiting" && i < 40 && kept.current === id; i++) {
        await pause(i < 10 ? 1500 : 4000); // about two minutes: a server without a graphics card is slow
        answer = await api<Reading>(`/readings/${answer.id}`);
      }
      if (kept.current !== id) return;
      const found: Partial<Form> = {};
      if (answer.reference && !touched.current.has("reference")) found.reference = answer.reference;
      if (answer.amount && !touched.current.has("amount")) found.amount = money(answer.amount);
      if (answer.paid_on && !touched.current.has("paid_on")) found.paid_on = answer.paid_on;
      setForm((now) => ({ ...now, ...found }));
      setReading(answer.status === "done" && Object.keys(found).length ? "done" : "failed");
    } catch {
      if (kept.current === id) setReading(""); // the picture goes with the claim later
    }
  }

  const take = (file: File) => (picking.current = prepare(file));
  async function prepare(file: File) {
    setPreparing(true);
    try {
      const id = await keepCapture(file, "");
      if (kept.current && kept.current !== begin.refused?.payload.capture_id) await db.captures.delete(kept.current);
      kept.current = id;
      setCapture(id);
      setPicture((await db.captures.get(id))?.data);
      setErrors({});
      setSaved(0);
      if (online) void read(id);
    } catch (why) {
      setErrors({ picture: why instanceof DeviceFull ? "امتلأت مساحة التطبيق على الجهاز. ارفع المنتظر أولاً."
        : "تعذّر حفظ الصورة على الجهاز. أعد المحاولة." });
    } finally {
      setPreparing(false);
    }
  }

  function clear(next: Form) {
    touched.current.clear();
    kept.current = undefined;
    setForm(next);
    setCapture(undefined); setPicture(undefined); setReading(""); setErrors({}); setRestored(false);
  }
  async function restart() {
    if (kept.current) await db.captures.delete(kept.current);
    clear({ ...EMPTY, paid_on: today() });
  }

  async function save(another: boolean) {
    const amount = parseMoney(form.amount);
    const wrong = {
      ...(!form.payer_id.trim() && !form.payer_name.trim() && { payer_name: "اكتب رقم الدافع أو اسمه." }),
      ...(badReference(form.reference) && { reference: "اكتب رقم العملية كما في الإشعار." }),
      ...(amount === null && { amount: "اكتب المبلغ بالأرقام، مثل 77000." }),
      ...((!form.paid_on || form.paid_on > today()) && { paid_on: "اختر تاريخ السداد. لا يكون في المستقبل." }),
    };
    if (Object.keys(wrong).length) {
      setErrors(wrong);
      // The first wrong field may be above the screen: the button would seem to do nothing.
      return void setTimeout(() => box.current?.querySelector<HTMLElement>("[aria-invalid=true]")?.focus());
    }
    if (saving.current) return;
    saving.current = true;
    setBusy(true);
    try {
      await picking.current; // a large picture takes a moment to be made smaller
      await createClaim({ payer_id: latinDigits(form.payer_id).trim(), payer_name: form.payer_name.trim(), account_id: chosen?.id ?? null,
                          reference: latinDigits(form.reference).trim(), amount: amount!, currency: chosen?.currency ?? "SDG",
                          paid_on: form.paid_on, purpose: form.purpose.trim() }, kept.current ?? null);
      if (begin.refused) await discardRejected(begin.refused);
      else await db.meta.delete("claim_draft");
      if (!another || begin.refused) return router.push("/claims/");
      clear({ ...EMPTY, paid_on: form.paid_on, purpose: form.purpose });
      saving.current = false;
      setBusy(false);
      setSaved((n) => n + 1);
      scrollTo({ top: 0 });
    } catch {
      saving.current = false;
      setBusy(false);
      setErrors({ save: "لم تُحفظ على الجهاز. قد تكون المساحة ممتلئة. احذف ملفات من الجهاز ثم أعد المحاولة." });
    }
  }

  return (
    <>
      <PageTitle back="/claims/">{begin.refused ? "تصحيح مطالبة" : "مطالبة جديدة"}</PageTitle>
      {begin.refused && <p className="rounded-lg bg-warn-bg p-3 text-warn">{begin.refused.reason}</p>}
      {restored && (
        <Banner action={<Button kind="secondary" onClick={() => void restart()}>ابدأ من جديد</Button>}>هذا ما كتبته ولم تحفظه.</Banner>)}
      {saved > 0 && <p role="status" className="rounded-lg bg-ok-bg p-3 text-ok">حُفظت المطالبة على الجهاز. أدخل التالية.</p>}
      <div className="grid items-start gap-4 lg:grid-cols-2">
        <Card title="صورة الإشعار">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          {url && <img src={url} alt="الإشعار الملتقط" className="mx-auto max-h-screen max-w-full rounded-md lg:max-h-side" />}
          <div className="grid gap-2 md:grid-cols-2">
            <FileButton accept="image/*" camera onFiles={([f]) => void take(f!)}>{url ? "صوّر من جديد" : "صوّر الإشعار"}</FileButton>
            <FileButton accept="image/*" onFiles={([f]) => void take(f!)}>اختر من الصور</FileButton>
          </div>
          <Problem>{errors.picture}</Problem>
          <p role="status" className="text-small text-ink-muted">
            {preparing ? "جارٍ تجهيز الصورة." : reading === "busy" ? "جارٍ قراءة الصورة. يمكنك الإدخال دون انتظار."
              : reading === "done" ? "مُلئت الحقول من الصورة. راجعها قبل الحفظ."
              : reading === "failed" ? "لم تُقرأ الصورة. أدخل البيانات بيدك."
              : online ? "الصورة اختيارية، وتُقرأ منها البيانات إن أمكن." : "بلا اتصال تُحفظ الصورة وتُرفع لاحقاً. أدخل البيانات بيدك الآن."}
          </p>
        </Card>
        <form ref={box} className="flex flex-col gap-4 rounded-lg border border-line bg-surface p-4" noValidate
          onSubmit={(e) => { e.preventDefault(); void save(false); }}>
          <PayerFields form={form} change={change} errors={errors} />
          <Input label="رقم العملية" value={form.reference} dir="ltr" autoComplete="off" error={errors.reference} maxLength={80}
            onChange={(e) => change({ reference: e.target.value })} />
          <Input label={`المبلغ${chosen ? ` (${chosen.currency})` : ""}`} value={form.amount} dir="ltr" inputMode="decimal" autoComplete="off"
            error={errors.amount} onChange={(e) => change({ amount: e.target.value })} />
          <Input label="تاريخ السداد" type="date" value={form.paid_on} max={today()} error={errors.paid_on}
            onChange={(e) => change({ paid_on: e.target.value })} />
          {accounts.length > 1 && (
            <Select label="الحساب الذي حُوّل إليه" value={account} onChange={(e) => setAccount(e.target.value)}>
              <option value="">غير معروف</option>
              {accounts.map((a) => <option key={a.id} value={a.id}>{a.bank} · {a.number}</option>)}
            </Select>
          )}
          <Input label="الغرض (اختياري)" value={form.purpose} maxLength={200} onChange={(e) => change({ purpose: e.target.value })} />
          <Problem>{errors.save}</Problem>
          <div className="flex flex-col gap-2 md:flex-row">
            <Button type="submit" busy={busy}>حفظ</Button>
            {!begin.refused && <Button kind="secondary" disabled={busy} onClick={() => void save(true)}>حفظ وإدخال أخرى</Button>}
          </div>
        </form>
      </div>
    </>
  );
}

function NewClaim() {
  const session = useSession();
  const fix = useParam("fix");
  const [begin, setBegin] = useState<Begin>();
  useEffect(() => { void beginning(fix).then(setBegin); }, [fix]);
  if (!session || !begin) return <Skeleton />;
  if (!session.can_write) return <PageTitle back="/claims/">لا تسمح صلاحيتك بإدخال المطالبات</PageTitle>;
  return <ClaimForm begin={begin} />;
}

export default function Page() {
  return <Suspense><AppShell><NewClaim /></AppShell></Suspense>;
}
