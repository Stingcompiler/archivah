"use client";

import { AppShell } from "@/components/AppShell";
import { ConflictCard } from "@/components/ConflictCard";
import { SyncTag } from "@/components/SyncTag";
import { useState } from "react";
import { Banner, Button, ButtonLink, EmptyState, PageTitle, Select, Skeleton } from "@/components/ui";
import type { Batch } from "@/lib/batches";
import { capturesOf } from "@/lib/captures";
import { type Claim, type Conflict, db, type Doc, getMeta, type OutboxItem, setMeta } from "@/lib/db";
import { itemsOf } from "@/lib/fields";
import { useConflicts, useLive, useOutbox, useSyncStatus } from "@/lib/hooks";
import { operations } from "@/lib/labels";
import { useRemote } from "@/lib/remote";
import { discardRejected, heldForWifi, resolveConflict, runSync, tryAgain } from "@/lib/sync";
import { dateTime } from "@/lib/text";

type Details = Map<string, Doc | Claim>;

/** The conflict in words: which thing, which field, and both values as a person reads them. */
function described(c: Conflict, details: Details): { what: string; mine: string; server: string } {
  if (c.entity_type !== "document") return { what: "عدّل شخص آخر هذه الملاحظة قبل وصول تعديلك.", mine: c.mine, server: c.server };
  const doc = details.get(c.entity_id) as Doc | undefined;
  const field = doc?.record?.fields.find((f) => f.key === c.field);
  const read = (value: string) => (field?.type === "items"
    ? itemsOf(value)?.map((r) => `${r.name}: ${r.qty || 1} × ${r.price || r.total} = ${r.total}`).join("\n") ?? value : value);
  return { what: `تغيّر الحقل «${field?.label ?? c.field}» في المستند${doc?.number ? ` رقم ${doc.number}` : ""} قبل وصول مراجعتك. بعد الاختيار افتح المستند واعتمده.`,
           mine: read(c.mine), server: read(c.server) };
}

const about = (item: OutboxItem, details: Details): string => {
  const thing = details.get(item.entity_id);
  if (item.type === "claim.create") {
    const { payer_name, payer_id, reference } = item.payload as Record<string, string>;
    return `${payer_name || payer_id} · ${reference}`;
  }
  if (item.type === "document.create") return `عدد الصفحات: ${(item.payload.captures as string[]).length}`;
  if (item.type === "document.review") return thing && "record" in thing ? `المستند رقم ${thing.number}` : "";
  return typeof item.payload.body === "string" ? item.payload.body : "";
};

/** How much of the pictures has arrived. A cut in the middle goes on from there. */
function Uploading({ item }: { item: OutboxItem }) {
  const files = useLive(() => db.captures.bulkGet(capturesOf(item)), [item.op_id]);
  const all = files?.reduce((sum, f) => sum + (f?.data.byteLength ?? 0), 0) ?? 0;
  if (!all || item.state === "rejected") return null;
  const sent = files!.reduce((sum, f) => sum + (f ? (f.uploaded ? f.data.byteLength : f.sent) : 0), 0);
  return (
    <label className="flex flex-col gap-1 text-small text-ink-muted">
      الصور: {(sent / 1024 ** 2).toFixed(1)} من {(all / 1024 ** 2).toFixed(1)} ميغابايت<progress value={sent} max={all} />
    </label>
  );
}

/** The batch was completed while the pages were on their way: they go to another one. */
function OtherBatch({ item }: { item: OutboxItem }) {
  const { data } = useRemote<{ batches: Batch[] }>("/batches", true);
  const [chosen, setChosen] = useState("");
  const open = data?.batches.filter((b) => b.status === "open" && b.id !== item.payload.batch_id) ?? [];
  if (!open.length) return null;
  return (
    <div className="flex flex-col gap-2 md:flex-row md:items-end">
      <Select label="انقلها إلى دفعة أخرى" value={chosen} onChange={(e) => setChosen(e.target.value)}>
        <option value="">اختر الدفعة</option>
        {open.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
      </Select>
      <Button kind="secondary" disabled={!chosen} onClick={() => void tryAgain(item, { batch_id: chosen })}>انقل وأرسل</Button>
    </div>
  );
}

/** What can be done about a refused change besides sending the same again. */
function Remedy({ item }: { item: OutboxItem }) {
  if (item.type === "document.create") return <OtherBatch item={item} />;
  if (item.type === "document.review")
    return <ButtonLink kind="secondary" href={`/documents/review/?id=${item.entity_id}`}>افتح المستند وما كتبته فيه</ButtonLink>;
  if (item.type !== "claim.create") return null;
  return (
    <div className="flex flex-col gap-2 md:flex-row">
      <ButtonLink kind="secondary" href={`/claims/new/?fix=${item.entity_id}`}>صحّح البيانات</ButtonLink>
      {Boolean(item.payload.capture_id) && (
        <Button kind="secondary" onClick={() => void tryAgain(item, { capture_id: null })}>أرسل بلا صورة</Button>)}
    </div>
  );
}

function Pending() {
  const outbox = useOutbox();
  const conflicts = useConflicts();
  const held = useLive(heldForWifi, [outbox?.length]);
  const details = useLive<Details>(async () => {
    const rows = await db.entities.where("type").anyOf("document", "paymentclaim").toArray();
    return new Map(rows.map((r) => [r.id, r.data as Doc | Claim]));
  });
  const last = useLive(async () => (await getMeta<number>("last_sync")) ?? null);
  const { sending, connection } = useSyncStatus();
  if (!outbox || !conflicts || !details) return <Skeleton />;
  return (
    <>
      <PageTitle action={<Button busy={Boolean(sending)} onClick={() => void runSync()}>مزامنة الآن</Button>}>المنتظر</PageTitle>
      <p className="text-small text-ink-muted">
        {last ? `آخر مزامنة: ${dateTime(last)}` : "لم تتم مزامنة بعد"}
        {connection === "offline" && ". يمكنك الإدخال والتعديل الآن، ويُرفع كل شيء عند عودة الاتصال."}
      </p>
      {held && (
        <Banner action={<Button kind="secondary" onClick={() => void setMeta("wifi_only", false).then(() => runSync())}>ارفع الآن على أي حال</Button>}>
          صور المستندات كثيرة، وتنتظر شبكة Wi-Fi حتى لا تستهلك باقة الهاتف. ما سواها يُرسل الآن.
        </Banner>
      )}
      {conflicts.length > 0 && (
        <section className="flex flex-col gap-3" aria-labelledby="conflicts">
          <h2 id="conflicts" className="text-heading font-bold">التعارضات</h2>
          {conflicts.map((c) => (
            <ConflictCard key={c.id} {...described(c, details)} onChoose={(choice) => void resolveConflict(c, choice)} />
          ))}
        </section>
      )}
      {outbox.length > 0 ? (
        <section className="flex flex-col gap-3" aria-labelledby="waiting">
          <h2 id="waiting" className="text-heading font-bold">بانتظار الرفع</h2>
          <ul className="flex flex-col gap-3">
            {outbox.map((item) => (
              <li key={item.op_id} className="flex flex-col gap-2 rounded-lg border border-line bg-surface p-4">
                <span className="flex items-start justify-between gap-3">
                  <span className="font-medium">{operations[item.type]}</span>
                  <SyncTag state={item.state === "waiting" ? "local" : item.state} />
                </span>
                <span className="line-clamp-3 whitespace-pre-wrap break-words" dir="auto">{about(item, details)}</span>
                <Uploading item={item} />
                <span className="text-small text-ink-muted">{dateTime(item.created_at_device)}</span>
                {item.state === "rejected" && (
                  <>
                    <p className="text-danger">{item.reason}</p>
                    <Remedy item={item} />
                    <div className="flex flex-col gap-2 md:flex-row">
                      <Button kind="secondary" onClick={() => void tryAgain(item)}>أعد الإرسال</Button>
                      <Button kind="danger" onClick={() => void discardRejected(item)}>احذف من الجهاز</Button>
                    </div>
                  </>
                )}
              </li>
            ))}
          </ul>
        </section>
      ) : !conflicts.length && <EmptyState>لا شيء بانتظار الرفع.</EmptyState>}
    </>
  );
}

export default function Page() {
  return <AppShell><Pending /></AppShell>;
}
