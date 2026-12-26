"use client";

import { useEffect, useState } from "react";
import { AppShell } from "@/components/AppShell";
import { SyncTag } from "@/components/SyncTag";
import { Button, ButtonLink, Card, Checkbox, Confirm, DataTable, EmptyState, FileButton, FilterChips, Input, OfflineNotice, PageTitle,
         Problem, Skeleton, StatusTag } from "@/components/ui";
import { api, download } from "@/lib/api";
import { addFiles, type Batch, followBatch, heldElsewhere, heldHere, nextToReview, takeForOffline, tidyPictures, typeOf } from "@/lib/batches";
import { DeviceFull } from "@/lib/captures";
import { db, type Doc, type SessionInfo } from "@/lib/db";
import { useDocs, useLive, useOnline, useOutbox, useParam, useSession } from "@/lib/hooks";
import { docStatus } from "@/lib/labels";
import { useAction, useRemote } from "@/lib/remote";
import { runSync } from "@/lib/sync";

const flagged = (d: Doc) => d.record?.fields.filter((f) => f.flag).length ?? 0;
/** What names a document in a list: its first filled value. */
const titleOf = (d: Doc) => d.record?.fields.find((f) => f.type !== "items" && f.value)?.value.slice(0, 80) ?? "";

function AddFiles({ batch }: { batch: Batch }) {
  const [split, setSplit] = useState(false);
  const [error, setError] = useState<string>();
  const [busy, setBusy] = useState(false);
  async function add(files: File[]) {
    setBusy(true);
    setError(undefined);
    try {
      await addFiles(batch.id, files, split);
    } catch (why) {
      setError(why instanceof DeviceFull ? "امتلأت مساحة التطبيق على الجهاز. ارفع المنتظر أولاً." : "تعذّر حفظ الملف على الجهاز. أعد المحاولة.");
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-col gap-2 md:flex-row">
        <ButtonLink href={`/capture/?batch=${batch.id}`}>تصوير مستندات</ButtonLink>
        <FileButton accept="image/*,application/pdf,.pdf" multiple disabled={busy} onFiles={(f) => void add(f)}>إضافة صور أو PDF</FileButton>
      </div>
      <Checkbox checked={split} onChange={(e) => setSplit(e.target.checked)}>كل صفحة في ملف PDF مستند مستقل</Checkbox>
      <Problem>{error}</Problem>
    </div>
  );
}

function Offline({ batch, docs, session }: { batch: Batch; docs: Doc[]; session: SessionInfo }) {
  const [count, setCount] = useState(20);
  const [progress, setProgress] = useState<[number, number]>();
  const { busy, error, run } = useAction();
  const online = useOnline();
  const held = docs.filter((d) => heldHere(d, session));
  const pictures = useLive(async () => new Set(await db.pictures.where("batch_id").equals(batch.id).primaryKeys()), [batch.id]);
  // Promised for offline only when every page is really here.
  const ready = held.filter((d) => d.pages.every((p) => p.file_id && pictures?.has(p.file_id))).length;
  const mine = held.length, missing = pictures ? mine - ready : 0;
  const take = () => run(async () => {
    try {
      await takeForOffline(batch, count, (done, all) => setProgress([done, all]));
    } finally {
      setProgress(undefined);
    }
  });
  return (
    <Card title="المراجعة بلا اتصال">
      {ready > 0 && <p>على هذا الجهاز {ready} سجل محجوز لك. يمكنك مراجعته ولو انقطعت الشبكة.</p>}
      {missing > 0 && !busy && <p>{missing} سجل محجوز لك لم تصل صوره إلى هذا الجهاز. نزّلها قبل أن تنقطع الشبكة.</p>}
      {!mine && <p>نزّل جزءاً من الدفعة لتراجعه بلا اتصال. يُحجز لك فلا يراجعه غيرك.</p>}
      {online && (
        <div className="flex flex-wrap items-end gap-3">
          <Input label="عدد السجلات" type="number" inputMode="numeric" min={1} max={50} value={count}
            onChange={(e) => setCount(Math.min(50, Math.max(1, Number(e.target.value))))} />
          <Button kind="secondary" busy={busy} disabled={!batch.to_review} onClick={() => void take()}>تنزيل للمراجعة</Button>
          {mine > 0 && <Button kind="text" disabled={busy} onClick={() => void run(async () => {
            await runSync(); // what was reviewed here goes first
            await api(`/batches/${batch.id}/release`, { method: "POST" });
            await runSync();
            await tidyPictures();
          })}>أعد ما حجزته</Button>}
        </div>
      )}
      {progress && <label className="flex flex-col gap-1 text-small">الصور {progress[0]} من {progress[1]}<progress value={progress[0]} max={progress[1] || 1} /></label>}
      <Problem>{error}</Problem>
    </Card>
  );
}

function OneBatch() {
  const id = useParam("id");
  const session = useSession();
  const online = useOnline();
  const outbox = useOutbox();
  const docs = useDocs(id);
  const { data, error, missing, reload } = useRemote<{ batch: Batch }>(id ? `/batches/${id}` : null, true);
  const [filter, setFilter] = useState<"" | Doc["status"]>("");
  const [ending, setEnding] = useState(false);
  const act = useAction();
  const file = useAction();

  useEffect(() => { if (id) void followBatch(id).then(tidyPictures); }, [id]);
  // While pages are being read, ask often. The sync itself comes every half minute.
  const waiting = online && docs?.some((d) => d.status === "reading");
  useEffect(() => {
    if (!waiting) return;
    const timer = setInterval(() => void runSync(), 4000);
    return () => clearInterval(timer);
  }, [waiting]);
  const states = docs?.map((d) => `${d.status}${d.number}`).join();
  const unsent = outbox?.length; // what was approved offline counts on the server only once it is there
  useEffect(() => { if (states !== undefined && online) void reload(); }, [states, online, unsent]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!session) return null;
  if (!data)
    return <><PageTitle back="/documents/">الدفعة</PageTitle>{missing || !id ? <EmptyState>هذه الدفعة غير موجودة.</EmptyState> : error ? <Problem>{error}</Problem> : <Skeleton />}</>;
  const { batch } = data;
  const onTheWay = new Map(outbox?.map((i) => [i.entity_id, i.state === "waiting" ? "local" as const : i.state]));
  const count = (status: Doc["status"]) => docs?.filter((d) => d.status === status).length ?? 0;
  const shown = docs?.filter((d) => !filter || d.status === filter);
  const next = docs && session.can_write ? nextToReview(docs, session, "", !online) : undefined;
  const open = batch.status === "open";
  const total = Math.max(batch.documents_total, docs?.length ?? 0);
  const done = count("approved") + count("rejected");
  const mixed = batch.mode === "mixed";
  const kindOf = (d: Doc) => (!d.record ? "" : d.template?.name ?? (d.status === "needs_review" ? "نوعه غير معروف" : "نص"));
  const Tag = ({ d }: { d: Doc }) => {
    const way = onTheWay.get(d.id);
    if (way) return <SyncTag state={way} />;
    const [tone, text] = docStatus[d.status];
    return <StatusTag tone={tone}>{d.status === "needs_review" && heldElsewhere(d, session) ? `لدى ${d.record!.lease!.user}`
      : d.status === "needs_review" && flagged(d) ? `${flagged(d)} يحتاج نظرك` : text}</StatusTag>;
  };
  return (
    <>
      <PageTitle back="/documents/" action={next && <ButtonLink href={`/documents/review/?id=${next.id}`}>ابدأ المراجعة</ButtonLink>}>{batch.name}</PageTitle>
      <p className="text-ink-muted">{typeOf(batch)}{!open && " · مكتملة"}</p>
      <label className="flex flex-col gap-1 text-small">أُنجز {done} من {total}، والباقي {total - done}<progress value={done} max={total || 1} /></label>
      <Problem>{error}</Problem>
      {!online && <OfflineNotice>بلا اتصال. يمكنك التصوير، ومراجعة السجلات المحجوزة لك على هذا الجهاز.</OfflineNotice>}
      {open && session.can_write && <Card title="إضافة مستندات"><AddFiles batch={batch} /></Card>}
      <div className="grid items-start gap-4 lg:grid-cols-2">
        {open && session.can_write && docs && <Offline batch={batch} docs={docs} session={session} />}
        {(batch.approved > 0 || open) && (
          <Card title="النتيجة">
            <p>يخرج من المنصة المعتمد فقط: {batch.approved} سجل.</p>
            <div className="flex flex-col gap-2 md:flex-row md:flex-wrap">
              {batch.mode !== "convert" && (
                <>
                  <Button kind="secondary" busy={file.busy} disabled={!online || !batch.approved}
                    onClick={() => void file.run(() => download(`/batches/${id}/export?as_file=xlsx`, `${batch.name}.xlsx`))}>تنزيل Excel</Button>
                  <Button kind="secondary" disabled={!online || !batch.approved || file.busy}
                    onClick={() => void file.run(() => download(`/batches/${id}/export?as_file=json`, `${batch.name}.json`))}>تنزيل JSON</Button>
                </>
              )}
              {open && session.can_write && (
                <Button kind="secondary" disabled={!online || !batch.documents_total || batch.reading + batch.to_review > 0} onClick={() => setEnding(true)}>إنهاء الدفعة</Button>)}
            </div>
            <Problem>{file.error}</Problem>
          </Card>
        )}
      </div>
      <FilterChips label="الحالة" value={filter} onChange={setFilter} options={[
        { value: "", label: "الكل", count: docs?.length }, { value: "needs_review", label: "للمراجعة", count: count("needs_review") },
        { value: "reading", label: "قيد القراءة", count: count("reading") }, { value: "approved", label: "معتمد", count: count("approved") },
        { value: "rejected", label: "مرفوض", count: count("rejected") }]} />
      {!shown ? <Skeleton /> : !shown.length ? <EmptyState>{filter ? "لا مستندات بهذه الحالة." : "لا مستندات بعد. صوّر أو أضف ملفاً."}</EmptyState> : (
        <DataTable label="المستندات" rows={shown} id={(d) => d.id} href={(d) => `/documents/review/?id=${d.id}`}
          heads={["المستند", ...(mixed ? ["النوع"] : []), "أول حقل", "الصفحات", "الحالة"]}
          cells={(d) => [d.number ? `رقم ${d.number}` : "جديد", ...(mixed ? [kindOf(d)] : []), titleOf(d), d.pages.length, <Tag key="t" d={d} />]}
          card={(d) => (
            <>
              <span className="flex items-start justify-between gap-3">
                <span className="font-medium">{d.number ? `مستند رقم ${d.number}` : "مستند جديد"}</span><Tag d={d} /></span>
              {mixed && <span className="text-small">{kindOf(d)}</span>}
              <span className="break-words">{titleOf(d)}</span>
              <span className="text-small text-ink-muted">{d.pages.length === 1 ? "صفحة واحدة" : `الصفحات: ${d.pages.length}`}</span>
            </>
          )} />
      )}
      {ending && (
        <Confirm title="إنهاء الدفعة" action="إنهاء الدفعة" busy={act.busy} error={act.error} onClose={() => setEnding(false)}
          onYes={() => void act.run(async () => { await api(`/batches/${id}/complete`, { method: "POST" }); setEnding(false); await reload(); })}>
          <p>لا تُضاف إليها مستندات بعد ذلك. ويُبلَّغ نظامكم إن كان مرتبطاً.</p>
        </Confirm>
      )}
    </>
  );
}

export default function Page() {
  return <AppShell><OneBatch /></AppShell>;
}
