"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { AppShell } from "@/components/AppShell";
import { useObjectUrl } from "@/components/Picture";
import { Button, Card, FileButton, Input, PageTitle, Problem, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { DeviceFull, keepCapture, uploadCapture } from "@/lib/captures";
import { db } from "@/lib/db";
import { useOnline, useSession } from "@/lib/hooks";
import { latinDigits, money, parseMoney, today } from "@/lib/money";
import { useRemote } from "@/lib/remote";
import { createClaim } from "@/lib/sync";
import type { Account, Payer } from "@/lib/types";

interface Reading { id: string; status: "waiting" | "done" | "failed"; reference: string; amount: number | null; paid_on: string | null }

const EMPTY = { payer_id: "", payer_name: "", reference: "", amount: "", paid_on: "", purpose: "" };
type Form = typeof EMPTY;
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
  useEffect(() => { if (exact) change({ payer_name: exact.name }); }, [exact?.id]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <>
      <Input label="رقم الدافع" value={form.payer_id} dir="ltr" autoComplete="off" onChange={(e) => change({ payer_id: e.target.value })}
        hint={exact ? undefined : "الرقم الجامعي أو رقم العميل. اتركه فارغاً إن لم يُعرف."} />
      {!exact && Boolean(data?.payers.length) && (
        <ul className="flex flex-col gap-2" aria-label="دافعون مشابهون">
          {data!.payers.slice(0, 4).map((p) => (
            <li key={p.id}>
              <Button kind="secondary" full onClick={() => change({ payer_id: p.external_id, payer_name: p.name })}>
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

function NewClaim() {
  const session = useSession();
  const router = useRouter();
  const online = useOnline();
  const { data } = useRemote<{ accounts: Account[] }>("/accounts", true);
  const accounts = data?.accounts.filter((a) => a.active) ?? [];
  const [account, setAccount] = useState("");
  const [form, setForm] = useState<Form>({ ...EMPTY, paid_on: today() });
  const [errors, setErrors] = useState<Partial<Record<keyof Form | "picture" | "save", string>>>({});
  const [capture, setCapture] = useState<string>();
  const [picture, setPicture] = useState<ArrayBuffer>();
  const [reading, setReading] = useState<"" | "busy" | "done" | "failed">("");
  const [saved, setSaved] = useState(0);
  const url = useObjectUrl(picture);
  const kept = useRef<string>(undefined);
  const touched = useRef(new Set<keyof Form>());
  const chosen = accounts.find((a) => a.id === account) ?? (accounts.length === 1 ? accounts[0] : undefined);

  // A picture taken for a form that was left does not stay on the device.
  useEffect(() => () => { if (kept.current) void db.captures.delete(kept.current); }, []);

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
        await pause(1500);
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

  async function take(file: File) {
    try {
      const id = await keepCapture(file, "");
      if (kept.current) await db.captures.delete(kept.current);
      kept.current = id;
      setCapture(id);
      setPicture((await db.captures.get(id))?.data);
      setErrors({});
      setSaved(0);
      if (online) void read(id);
    } catch (why) {
      setErrors({ picture: why instanceof DeviceFull ? "امتلأت مساحة التطبيق على الجهاز. ارفع المنتظر أولاً."
        : "تعذّر حفظ الصورة على الجهاز. أعد المحاولة." });
    }
  }

  async function save(another: boolean) {
    const amount = parseMoney(form.amount);
    const wrong = {
      ...(!form.payer_id.trim() && !form.payer_name.trim() && { payer_name: "اكتب رقم الدافع أو اسمه." }),
      ...(badReference(form.reference) && { reference: "اكتب رقم العملية كما في الإشعار." }),
      ...(amount === null && { amount: "اكتب المبلغ بالأرقام، مثل 77000." }),
      ...((!form.paid_on || form.paid_on > today()) && { paid_on: "اختر تاريخ السداد. لا يكون في المستقبل." }),
    };
    if (Object.keys(wrong).length) return setErrors(wrong);
    try {
      await createClaim({ payer_id: latinDigits(form.payer_id).trim(), payer_name: form.payer_name.trim(), account_id: chosen?.id ?? null,
                          reference: latinDigits(form.reference).trim(), amount: amount!, currency: chosen?.currency ?? "SDG",
                          paid_on: form.paid_on, purpose: form.purpose.trim() }, capture ?? null);
      kept.current = undefined; // it belongs to the claim now
      if (!another) return router.push("/claims/");
      touched.current.clear();
      setForm({ ...EMPTY, paid_on: form.paid_on, purpose: form.purpose });
      setCapture(undefined); setPicture(undefined); setReading(""); setErrors({});
      setSaved((n) => n + 1);
      scrollTo({ top: 0 });
    } catch {
      setErrors({ save: "لم تُحفظ على الجهاز. قد تكون المساحة ممتلئة. احذف ملفات من الجهاز ثم أعد المحاولة." });
    }
  }

  if (!session?.can_write) return <PageTitle back="/claims/">لا تسمح صلاحيتك بإدخال المطالبات</PageTitle>;
  return (
    <>
      <PageTitle back="/claims/">مطالبة جديدة</PageTitle>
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
            {reading === "busy" ? "جارٍ قراءة الصورة. يمكنك الإدخال دون انتظار."
              : reading === "done" ? "مُلئت الحقول من الصورة. راجعها قبل الحفظ."
              : reading === "failed" ? "لم تُقرأ الصورة. أدخل البيانات بيدك."
              : online ? "الصورة اختيارية، وتُقرأ منها البيانات إن أمكن." : "بلا اتصال تُحفظ الصورة وتُرفع لاحقاً. أدخل البيانات بيدك الآن."}
          </p>
        </Card>
        <form className="flex flex-col gap-4 rounded-lg border border-line bg-surface p-4" noValidate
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
            <Button type="submit">حفظ</Button>
            <Button kind="secondary" onClick={() => void save(true)}>حفظ وإدخال أخرى</Button>
          </div>
        </form>
      </div>
    </>
  );
}

export default function Page() {
  return <AppShell><NewClaim /></AppShell>;
}
