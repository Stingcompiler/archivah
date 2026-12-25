"use client";

import { ArrowRight } from "lucide-react";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Suspense, useEffect, useMemo, useRef, useState } from "react";
import { AppShell } from "@/components/AppShell";
import { CopyText } from "@/components/CopyText";
import { DocumentViewer, type Frame } from "@/components/DocumentViewer";
import { useObjectUrl } from "@/components/Picture";
import { ReviewField } from "@/components/ReviewField";
import { SyncBar } from "@/components/SyncBar";
import { Button, Checkbox, Confirm, Input, OfflineNotice, Problem, Skeleton, StatusTag, Textarea } from "@/components/ui";
import { decides } from "@/lib/access";
import { api, download, reasonOf } from "@/lib/api";
import { type Batch, heldElsewhere, heldHere, keepUnsaved, localPages, nextToReview, putDoc, type Template, templatePath, type Unsaved,
         unsavedOf } from "@/lib/batches";
import { db, type Doc, type DocField, type SessionInfo } from "@/lib/db";
import { flagsFor } from "@/lib/fields";
import { useConflicts, useDocs, useLive, useOnline, useOutbox, useParam, useSession } from "@/lib/hooks";
import { docStatus } from "@/lib/labels";
import { useAction, useRemote } from "@/lib/remote";
import { reviewDocument, type Typed } from "@/lib/sync";

// Only who makes a verification code needs it.
const QrPicture = dynamic(() => import("@/components/QrPicture"), { ssr: false });

/** The page from this device when it is here, and from the server when it is not. */
function PagePicture({ file, local, number, frames, active }:
  { file: string | null; local?: ArrayBuffer; number: number; frames: Frame[]; active?: number }) {
  const kept = useLive(async () => (file && (await db.pictures.get(file))?.data) || null, [file]);
  const own = useObjectUrl(kept ?? local);
  const [link, setLink] = useState<{ file: string; url: string }>();
  const [error, setError] = useState<string>();
  useEffect(() => {
    setError(undefined);
    if (kept !== null || !file) return;
    let here = true;
    api<{ url: string }>(`/files/${file}/link`).then(
      ({ url }) => { if (here) setLink({ file, url }); },
      (why) => { if (here) setError(reasonOf(why, "صورة هذه الصفحة ليست على الجهاز. تظهر عند عودة الاتصال.")); });
    return () => { here = false; };
  }, [file, kept]);
  const src = own ?? (link?.file === file ? link.url : undefined);
  if (src) return <DocumentViewer src={src} alt={`صورة الصفحة ${number}`} frames={frames} active={active} />;
  return <div className="flex h-full items-center justify-center rounded-md bg-neutral-bg p-4 text-center text-neutral" role="status">
    {error ?? (file ? "جارٍ تحميل الصورة." : "الصورة قيد التجهيز.")}</div>;
}

/** After approval: link it to the client's own record, give it a code to check, download it, or delete it. */
function AfterApproval({ doc, convert, session }: { doc: Doc; convert: boolean; session: SessionInfo }) {
  const remote = useRemote<{ tokens: { id: string; path: string; shown: string[] }[] }>(`/documents/${doc.id}`);
  const fields = doc.record!.fields.filter((f) => f.type !== "items");
  const [shown, setShown] = useState<string[]>([]);
  const [reference, setReference] = useState(doc.external_ref);
  const [saved, setSaved] = useState(false);
  const act = useAction();
  const kinds = [["docx", "Word"], ["pdf", "PDF"], ["md", "Markdown"]] as const;
  if (convert)
    return (
      <section className="flex flex-col gap-3 rounded-lg border border-line bg-surface p-4">
        <h2 className="text-heading font-bold">تنزيل النص</h2>
        <div className="grid grid-cols-3 gap-2">
          {kinds.map(([kind, name]) => <Button key={kind} kind="secondary" disabled={act.busy}
            onClick={() => void act.run(() => download(`/documents/${doc.id}/export?as_file=${kind}`, `document-${doc.number}.${kind}`))}>{name}</Button>)}
        </div>
        <Problem>{act.error}</Problem>
      </section>
    );
  return (
    <>
      {session.tenant.kind === "organisation" && session.can_write && (
        <form className="flex flex-col gap-3 rounded-lg border border-line bg-surface p-4" onSubmit={(e) => {
          e.preventDefault();
          void act.run(async () => { await api(`/records/${doc.record!.id}/reference`, { method: "POST", body: { external_ref: reference } }); setSaved(true); });
        }}>
          <Input label="رقمه في نظامكم" dir="ltr" maxLength={120} value={reference} onChange={(e) => { setReference(e.target.value); setSaved(false); }}
            hint={saved ? "حُفظ." : "يربط هذا السجل بسجلكم، ويُبحث به."} />
          <Button type="submit" kind="secondary" disabled={act.busy}>حفظ الرقم</Button>
        </form>
      )}
      {session.tenant.kind === "organisation" && decides(session) && (
        <section className="flex flex-col gap-3 rounded-lg border border-line bg-surface p-4">
          <h2 className="text-heading font-bold">رمز التحقق</h2>
          <p className="text-small text-ink-muted">صفحة عامة تعرض ما تختاره فقط، لمن معه الرابط. إلغاء الرمز يوقفها فوراً.</p>
          {remote.data?.tokens.map((t) => (
            <div key={t.id} className="flex flex-col gap-2">
              <CopyText label="رابط التحقق" text={location.origin + t.path}
                hint={`يعرض: ${fields.filter((f) => t.shown.includes(f.key)).map((f) => f.label).join("، ")}`} />
              <QrPicture text={location.origin + t.path} name={`verify-${doc.number}`} />
              <Button kind="danger" disabled={act.busy} onClick={() => void act.run(async () => {
                await api(`/tokens/${t.id}/revoke`, { method: "POST" }); await remote.reload(); })}>إلغاء الرمز</Button>
            </div>
          ))}
          <fieldset><legend className="text-small font-medium">ما يظهر في الصفحة</legend>
            {fields.filter((f) => f.value).map((f) => (
              <Checkbox key={f.key} checked={shown.includes(f.key)}
                onChange={(e) => setShown(e.target.checked ? [...shown, f.key] : shown.filter((k) => k !== f.key))}>{f.label}</Checkbox>))}
          </fieldset>
          <Button kind="secondary" disabled={!shown.length || act.busy} onClick={() => void act.run(async () => {
            await api(`/records/${doc.record!.id}/tokens`, { method: "POST", body: { shown } });
            setShown([]);
            await remote.reload();
          })}>إنشاء رمز</Button>
        </section>
      )}
      <Problem>{act.error}</Problem>
    </>
  );
}

function Purge({ doc }: { doc: Doc }) {
  const router = useRouter();
  const [asking, setAsking] = useState(false);
  const act = useAction();
  return (
    <>
      <Button kind="danger" onClick={() => setAsking(true)}>احذف المستند نهائياً</Button>
      {asking && (
        <Confirm title="حذف المستند" action="احذف نهائياً" danger busy={act.busy} error={act.error} onClose={() => setAsking(false)}
          onYes={() => void act.run(async () => {
            await api(`/documents/${doc.id}/purge`, { method: "POST" });
            await db.pictures.bulkDelete(doc.pages.flatMap((p) => p.file_id ?? []));
            await db.entities.delete(["document", doc.id]);
            router.replace(`/documents/batch/?id=${doc.batch_id}`);
          })}>
          <p>تُحذف الصور والنص والحقول من خوادمنا ومن هذا الجهاز. لا يمكن استعادتها، ولا يعود ما خُصم من الرصيد.</p>
        </Confirm>
      )}
    </>
  );
}

/** What was typed is kept apart from what the server says. A newer copy changes the fields nobody touched, and
 *  never what the person wrote. */
function Editor({ doc, session, before }: { doc: Doc; session: SessionInfo; before: Unsaved }) {
  const router = useRouter();
  const online = useOnline();
  const docs = useDocs(doc.batch_id);
  const conflicts = useConflicts()?.filter((c) => c.entity_id === doc.id) ?? [];
  const batch = useRemote<{ batch: Batch }>(`/batches/${doc.batch_id}`, true).data?.batch;
  const rules = useRemote<Template>(batch?.template && doc.record?.template_version
    ? templatePath(batch.template.id, doc.record.template_version) : null, true).data;
  const local = useLive(() => (doc.number ? Promise.resolve([]) : localPages(doc.id)), [doc.id, doc.number]);
  const fields = doc.record?.fields ?? [];
  const [typed, setTyped] = useState<Typed>(before.typed);
  const [page, setPage] = useState(1);
  const [active, setActive] = useState<number>();
  const [note, setNote] = useState(before.note || (doc.record?.note ?? ""));
  const [rejecting, setRejecting] = useState(false);
  const [tried, setTried] = useState(false);
  const [error, setError] = useState<string>();
  // The next record appears under the finger that approved the last one: a second tap must not approve it unseen.
  const [seen, setSeen] = useState(false);
  useEffect(() => { const timer = setTimeout(() => setSeen(true), 600); return () => clearTimeout(timer); }, []);
  const deciding = useRef(false);
  const touched = useRef(false);
  useEffect(() => {
    if (touched.current && !deciding.current) void keepUnsaved({ id: doc.id, typed, note });
  }, [doc.id, typed, note]);

  const values = useMemo(() => Object.fromEntries(fields.map((f) =>
    [f.key, doc.status === "needs_review" ? typed[f.key]?.to ?? f.value : f.value])), [fields, typed, doc.status]);
  const type = (f: DocField, to: string) => {
    touched.current = true;
    setTyped((now) => {
      const last = now[f.key];
      // Once saved, what was typed is what stands there, and typing on starts from it.
      return { ...now, [f.key]: { from: last && last.to !== f.value ? last.from : f.value, to } };
    });
    setError(undefined);
  };
  const waitsForRules = Boolean(doc.record?.template_version) && !rules;

  const broken = useMemo(() => (rules ? flagsFor(rules.fields, values) : {}), [rules, values]);
  const mine = heldHere(doc, session), others = heldElsewhere(doc, session);
  const open = doc.status === "needs_review" && session.can_write && !others && !conflicts.length;
  const changed = fields.some((f) => values[f.key] !== f.value);
  // What the rules say about the value now. The engine's doubts stay until the person changes the value.
  const flagOf = (f: DocField): DocField["flag"] =>
    broken[f.key] ?? (values[f.key] !== f.value || f.flag === "rule" || f.flag === "sum" ? "" : f.flag);
  const frames: Frame[] = fields.flatMap((f, i) => (f.box && f.page === page
    ? [{ number: i + 1, box: f.box, look: f.flag === "not_read" ? "neutral" : f.flag ? "warn" : "" } satisfies Frame] : []));
  const shown = doc.pages.find((p) => p.number === page);

  async function decide(decision: "" | "approved" | "rejected") {
    if (deciding.current) return;
    setError(undefined);
    if (decision === "approved" && Object.keys(broken).length && !note.trim()) {
      setTried(true);
      return setError("في السجل حقول تخالف قواعدها. صححها، أو اكتب سبب اعتمادها كما هي.");
    }
    deciding.current = true;
    try {
      await reviewDocument(doc, typed, decision, note.trim());
    } catch {
      deciding.current = false;
      return setError("لم تُحفظ المراجعة على الجهاز. قد تكون المساحة ممتلئة.");
    }
    const next = decision && docs ? nextToReview(docs, session, doc.id, !online) : undefined;
    router.replace(next ? `/documents/review/?id=${next.id}` : `/documents/batch/?id=${doc.batch_id}`);
  }

  const [tone, state] = docStatus[doc.status];
  return (
    <div className="flex h-dvh flex-col">
      <SyncBar />
      <header className="flex items-center justify-between gap-3 border-b border-line bg-surface px-gutter py-1">
        <Link href={`/documents/batch/?id=${doc.batch_id}`} className="inline-flex min-h-touch items-center gap-2 font-medium text-link"><ArrowRight size={20} aria-hidden />الدفعة</Link>
        <h1 className="min-w-0 truncate text-body font-bold">{doc.number ? `مستند رقم ${doc.number}` : "مستند جديد"}</h1>
        <StatusTag tone={tone}>{state}</StatusTag>
      </header>
      <main className="flex min-h-0 flex-1 flex-col lg:flex-row">
        <div className="flex h-1/2 min-h-0 flex-col gap-2 p-2 lg:h-full lg:w-1/2 lg:p-4">
          <div className="min-h-0 flex-1"><PagePicture file={shown?.file_id ?? null} local={local?.[page - 1]} number={page} frames={frames} active={active} /></div>
          {doc.pages.length > 1 && (
            <div className="flex items-center justify-between gap-3">
              <Button kind="secondary" disabled={page === 1} onClick={() => setPage(page - 1)}>السابقة</Button>
              <span role="status">صفحة {page} من {doc.pages.length}</span>
              <Button kind="secondary" disabled={page === doc.pages.length} onClick={() => setPage(page + 1)}>التالية</Button>
            </div>
          )}
        </div>
        <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto border-t border-line p-gutter lg:border-s lg:border-t-0">
          {others && doc.status === "needs_review" && <OfflineNotice>هذا السجل محجوز الآن لدى {doc.record!.lease!.user}.</OfflineNotice>}
          {!online && open && !mine && <OfflineNotice>هذا السجل غير محجوز لك. إن راجعه غيرك قبل عودة الاتصال، تختار بين القيمتين.</OfflineNotice>}
          {conflicts.length > 0 && <OfflineNotice>في هذا السجل تعارض. <Link href="/pending/" className="font-semibold text-link underline">اختر القيمة التي تبقى</Link>، ثم عد لاعتماده.</OfflineNotice>}
          {!doc.record && <OfflineNotice>{doc.number ? "الصفحات قيد القراءة. تظهر الحقول بعد قليل." : "المستند على الجهاز، ولم يُرفع بعد. تظهر حقوله بعد رفعه وقراءته."}</OfflineNotice>}
          {doc.pages.some((p) => p.problem) && doc.status === "needs_review" && (
            <p className="rounded-md bg-warn-bg p-3 text-warn">لم تُقرأ كل الصفحات آلياً. أدخل القيم من الصورة.</p>)}
          <ol className="flex flex-col gap-3">
            {fields.map((f, i) => (
              <ReviewField key={f.key} field={f} number={i + 1} rules={rules?.fields.find((t) => t.key === f.key)?.rules} disabled={!open}
                flag={open ? flagOf(f) : f.flag} value={values[f.key] ?? ""}
                onFocus={() => { setActive(i + 1); if (f.page) setPage(f.page); }}
                onChange={(value) => type(f, value)} />
            ))}
          </ol>
          {open && (tried || note) && (
            <Textarea label="سبب الاعتماد كما هي" rows={2} maxLength={300} value={note} onChange={(e) => { touched.current = true; setNote(e.target.value); }} />)}
          {doc.record?.note && !open && <p>السبب: {doc.record.note}</p>}
          {doc.status === "approved" && doc.record && online && <AfterApproval doc={doc} convert={batch?.mode === "convert"} session={session} />}
          {session.tenant.kind === "individual" && doc.number > 0 && online && <Purge doc={doc} />}
        </div>
      </main>
      {open && doc.record && (
        <footer className="safe-bottom border-t border-line bg-surface">
          <div className="flex flex-col gap-2 px-gutter py-2">
            <Problem>{error}</Problem>
            {waitsForRules && seen && <p className="text-small text-ink-muted">قواعد القالب ليست على هذا الجهاز بعد. احفظ تصحيحك الآن، واعتمد بعد وصولها.</p>}
            <div className="flex gap-2">
              <Button className="flex-1" disabled={!seen || waitsForRules} onClick={() => void decide("approved")}>اعتماد</Button>
              {changed && <Button kind="secondary" onClick={() => void decide("")}>حفظ فقط</Button>}
              <Button kind="danger" onClick={() => setRejecting(true)}>رفض</Button>
            </div>
          </div>
        </footer>
      )}
      {rejecting && (
        <Confirm title="رفض المستند" action="رفض" danger onClose={() => setRejecting(false)} error={error}
          onYes={() => { if (note.trim()) void decide("rejected"); else setError("اكتب سبب الرفض."); }}>
          <p>المستند المرفوض لا يخرج في التصدير، وتبقى صورته في الدفعة.</p>
          <Textarea label="سبب الرفض" rows={3} maxLength={300} value={note} onChange={(e) => { setNote(e.target.value); setError(undefined); }} />
        </Confirm>
      )}
    </div>
  );
}

function Review() {
  const id = useParam("id");
  const session = useSession();
  const outbox = useOutbox();
  const doc = useLive(async () => ((await db.entities.get(["document", id]))?.data as Doc | undefined) ?? null, [id]);
  const before = useLive(() => unsavedOf(id), [id]);
  const [problem, setProblem] = useState<string>();
  const device = session?.device_id;
  const role = session?.can_write;
  useEffect(() => {
    if (!id || role === undefined) return;
    // Holding it says who is on it; without a network the copy on the device is enough.
    const ask = () => api<{ document: Doc }>(role ? `/documents/${id}/open` : `/documents/${id}`, role ? { method: "POST" } : {})
      .then(({ document }) => putDoc(document, device))
      .catch(async (why) => {
        // Held by someone else, or not read yet: what it says now can still be seen.
        const seen = await api<{ document: Doc }>(`/documents/${id}`).catch(() => null);
        if (seen) await putDoc(seen.document, device);
        else if (!(await db.entities.get(["document", id]))) setProblem(reasonOf(why, "هذا المستند ليس على الجهاز. يُفتح عند عودة الاتصال."));
      });
    void ask();
    addEventListener("online", ask);
    return () => removeEventListener("online", ask);
  }, [id, role, device]);
  if (!session || doc === undefined || !outbox) return <main className="p-gutter"><Skeleton /></main>;
  if (!doc)
    return (
      <main className="flex flex-col gap-4 p-gutter">
        <Link href="/documents/" className="inline-flex min-h-touch items-center gap-2 font-medium text-link"><ArrowRight size={20} aria-hidden />المستندات</Link>
        {problem || !id ? <Problem>{problem ?? "الرابط ناقص."}</Problem> : <Skeleton />}
      </main>
    );
  if (doc.id !== id || before?.id !== id) return <main className="p-gutter"><Skeleton /></main>;
  return <Editor key={doc.id} doc={doc} session={session} before={before} />;
}

export default function Page() {
  return <Suspense><AppShell full><Review /></AppShell></Suspense>;
}
