"use client";

import { useState } from "react";
import { AppShell } from "@/components/AppShell";
import { NoteEditor } from "@/components/NoteEditor";
import { JustSynced, SyncTag } from "@/components/SyncTag";
import { Button, EmptyState, PageTitle, Skeleton } from "@/components/ui";
import type { Note } from "@/lib/db";
import { useConflicts, useNotes, useOutbox, useSession } from "@/lib/hooks";
import { type Seen, seenNow } from "@/lib/sync";
import { dateTime } from "@/lib/text";

function Notes() {
  const notes = useNotes();
  const outbox = useOutbox();
  const conflicts = useConflicts();
  const canWrite = useSession()?.can_write;
  const [editing, setEditing] = useState<{ note?: Note; seen?: Seen } | null>(null);

  const stateOf = (id: string) => {
    const items = outbox?.filter((i) => i.entity_id === id) ?? [];
    if (items.some((i) => i.state === "sending")) return "sending";
    if (items.some((i) => i.state === "waiting")) return "local";
    if (conflicts?.some((c) => c.entity_id === id)) return "conflict";
    return items.length ? "rejected" : null;
  };
  const add = canWrite && <Button onClick={() => setEditing({})}>ملاحظة جديدة</Button>;

  return (
    <>
      <PageTitle action={notes?.length ? add : undefined}>الملاحظات</PageTitle>
      {!notes ? <Skeleton /> : !notes.length ? (
        <EmptyState action={add}>لا ملاحظات بعد. ما تكتبه يُحفظ على الجهاز ويُرفع عند الاتصال.</EmptyState>
      ) : (
        <ul className="flex flex-col gap-3" data-testid="notes">
          {notes.map(({ note, synced_at }) => {
            const state = stateOf(note.id);
            return (
              <li key={note.id}>
                <button type="button" disabled={!canWrite}
                  onClick={async () => setEditing({ note, seen: await seenNow(note) })}
                  className="flex min-h-touch w-full flex-col gap-2 rounded-lg border border-line bg-surface p-4 text-start
                    enabled:hover:bg-surface-subtle">
                  <span className="flex w-full items-start justify-between gap-3">
                    <span className="line-clamp-3 min-w-0 whitespace-pre-wrap break-words" dir="auto">{note.body}</span>
                    {state ? <SyncTag state={state} /> : <JustSynced at={synced_at} />}
                  </span>
                  <span className="text-small text-ink-muted">{note.author} · {dateTime(note.created_at_device)}</span>
                </button>
              </li>
            );
          })}
        </ul>
      )}
      {editing && <NoteEditor {...editing} onClose={() => setEditing(null)} />}
    </>
  );
}

export default function Page() {
  return <AppShell><Notes /></AppShell>;
}
