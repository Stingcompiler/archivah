"use client";

import { useState } from "react";
import { AppShell } from "@/components/AppShell";
import { type Imported, StatementResult } from "@/components/Statement";
import { Button, Card, Confirm, EmptyState, Input, PageTitle, Problem, Skeleton } from "@/components/ui";
import { decides } from "@/lib/access";
import { api } from "@/lib/api";
import { useParam, useSession } from "@/lib/hooks";
import { useAction, useRemote } from "@/lib/remote";

/** For a file brought in under the wrong account. Nothing is deleted: its rows stop proving payments. */
function Void({ id, onDone }: { id: string; onDone: () => Promise<void> }) {
  const [asking, setAsking] = useState(false);
  const [note, setNote] = useState("");
  const { busy, error, run } = useAction();
  return (
    <>
      <Button kind="danger" className="self-start" onClick={() => setAsking(true)}>إبطال الكشف</Button>
      {asking && (
        <Confirm title="إبطال الكشف" action="إبطال الكشف" danger busy={busy} error={error} onClose={() => setAsking(false)}
          onYes={() => void run(async () => {
            await api(`/statements/${id}/void`, { method: "POST", body: { note } });
            setAsking(false);
            await onDone();
          })}>
          <p>لكشف رُفع تحت حساب خطأ أو بملف خطأ. تبقى حركاته في السجل ولا تُثبت سداداً، وتُراجَع المطالبات التي طابقتها من جديد. يمكنك رفع الكشف بعدها في مكانه الصحيح.</p>
          <Input label="السبب" required maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} />
        </Confirm>
      )}
    </>
  );
}

function Statement() {
  const id = useParam("id");
  const session = useSession();
  const { data, error, missing, reload } = useRemote<Imported>(id ? `/statements/${id}` : null);
  return (
    <>
      <PageTitle back="/statements/">نتيجة الكشف</PageTitle>
      <Problem>{!missing && error}</Problem>
      {data ? (
        <Card>
          <StatementResult first={data} />
          {data.status === "imported" && session && decides(session) && <Void id={id} onDone={reload} />}
        </Card>
      )
        : missing || !id ? <EmptyState>هذا الكشف غير موجود.</EmptyState> : !error && <Skeleton />}
    </>
  );
}

export default function Page() {
  return <AppShell><Statement /></AppShell>;
}
