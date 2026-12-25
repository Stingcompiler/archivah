"use client";

import { AppShell } from "@/components/AppShell";
import { ConflictCard } from "@/components/ConflictCard";
import { SyncTag } from "@/components/SyncTag";
import { Button, EmptyState, PageTitle, Skeleton } from "@/components/ui";
import { getMeta, type OutboxItem } from "@/lib/db";
import { useConflicts, useLive, useOutbox, useSyncStatus } from "@/lib/hooks";
import { discardRejected, resolveConflict, runSync } from "@/lib/sync";
import { dateTime } from "@/lib/text";

const names: Record<OutboxItem["type"], string> = {
  "note.create": "ملاحظة جديدة",
  "note.update": "تعديل ملاحظة",
  "conflict.resolve": "حل تعارض",
};

function Pending() {
  const outbox = useOutbox();
  const conflicts = useConflicts();
  const last = useLive(async () => (await getMeta<number>("last_sync")) ?? null);
  const { sending, connection } = useSyncStatus();
  if (!outbox || !conflicts) return <Skeleton />;
  return (
    <>
      <PageTitle action={<Button busy={Boolean(sending)} onClick={() => void runSync()}>مزامنة الآن</Button>}>المنتظر</PageTitle>
      <p className="text-small text-ink-muted">
        {last ? `آخر مزامنة: ${dateTime(last)}` : "لم تتم مزامنة بعد"}
        {connection === "offline" && ". يمكنك الإدخال والتعديل الآن، ويُرفع كل شيء عند عودة الاتصال."}
      </p>
      {conflicts.length > 0 && (
        <section className="flex flex-col gap-3" aria-labelledby="conflicts">
          <h2 id="conflicts" className="text-heading font-bold">التعارضات</h2>
          {conflicts.map((c) => (
            <ConflictCard key={c.id} mine={c.mine} server={c.server} onChoose={(choice) => void resolveConflict(c, choice)} />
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
                  <span className="font-medium">{names[item.type]}</span>
                  <SyncTag state={item.state === "waiting" ? "local" : item.state} />
                </span>
                {typeof item.payload.body === "string" && (
                  <span className="line-clamp-3 whitespace-pre-wrap break-words" dir="auto">{item.payload.body}</span>
                )}
                <span className="text-small text-ink-muted">{dateTime(item.created_at_device)}</span>
                {item.state === "rejected" && (
                  <>
                    <p className="text-danger">{item.reason}</p>
                    <Button kind="danger" onClick={() => void discardRejected(item)}>احذف من الجهاز</Button>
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
