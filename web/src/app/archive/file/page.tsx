"use client";

import { Suspense, useState } from "react";
import { AppShell } from "@/components/AppShell";
import { MoneyValue } from "@/components/money";
import { RecordList } from "@/components/RecordList";
import { Button, Card, DataTable, Dialog, EmptyState, Facts, Input, PageTitle, Problem, Skeleton, StatusTag } from "@/components/ui";
import { api } from "@/lib/api";
import { useParam, useSession } from "@/lib/hooks";
import { claimStatus } from "@/lib/labels";
import { useAction, useRemote } from "@/lib/remote";
import { dateOnly } from "@/lib/text";
import type { FoundRecord, PaymentRow, Subject } from "@/lib/types";

type OneFile = Subject & { records: FoundRecord[]; payments?: PaymentRow[] };

function Rename({ file, onClose }: { file: OneFile; onClose: (saved: boolean) => void }) {
  const [name, setName] = useState(file.name);
  const act = useAction();
  return (
    <Dialog title="تصحيح اسم الملف" onClose={() => onClose(false)}>
      <form className="flex flex-col gap-4" onSubmit={(e) => {
        e.preventDefault();
        void act.run(async () => { await api(`/subjects/${file.id}`, { method: "POST", body: { name: name.trim() } }); onClose(true); });
      }}>
        <Input label="اسم صاحب الملف" required maxLength={200} value={name} onChange={(e) => setName(e.target.value)} hint="المستندات نفسها لا تتغير." />
        <Problem>{act.error}</Problem>
        <div className="flex flex-col gap-2 lg:flex-row">
          <Button type="submit" busy={act.busy}>حفظ</Button><Button kind="secondary" onClick={() => onClose(false)}>رجوع</Button>
        </div>
      </form>
    </Dialog>
  );
}

/** Everything about one person, in the order it was approved. */
function PersonFile() {
  const id = useParam("id");
  const session = useSession();
  const { data: file, error, missing, reload } = useRemote<OneFile>(id ? `/subjects/${id}` : null);
  const [renaming, setRenaming] = useState(false);
  if (!session) return null;
  if (!file)
    return <><PageTitle back="/archive/">الملف</PageTitle>{missing || !id ? <EmptyState>هذا الملف غير موجود.</EmptyState> : error ? <Problem>{error}</Problem> : <Skeleton />}</>;
  const status = (p: PaymentRow) => <StatusTag key="s" tone={claimStatus[p.status][0]}>{claimStatus[p.status][1]}</StatusTag>;
  return (
    <>
      <PageTitle back="/archive/" action={session.can_write && <Button kind="secondary" onClick={() => setRenaming(true)}>تصحيح الاسم</Button>}>{file.name}</PageTitle>
      <Problem>{error}</Problem>
      {file.numbers.length > 0 && <Card title="أرقامه"><Facts rows={file.numbers.map((n) => [n.label, <bdi key="n" dir="ltr">{n.value}</bdi>])} /></Card>}
      <h2 className="text-heading font-bold">مستنداته ({file.records.length})</h2>
      {file.records.length ? <RecordList label="مستندات الملف" rows={file.records} /> : <EmptyState>نُقلت مستندات هذا الملف إلى ملف آخر.</EmptyState>}
      {file.payments && file.payments.length > 0 && (
        <>
          <h2 className="text-heading font-bold">مدفوعاته ({file.payments.length})</h2>
          <DataTable label="مدفوعات صاحب الملف" rows={file.payments} id={(p) => p.id} href={(p) => `/claims/view/?id=${p.id}`}
            heads={["المطالبة", "المبلغ", "تاريخ السداد", "الحالة"]}
            cells={(p) => [`رقم ${p.number}`, <MoneyValue key="m" minor={p.amount} currency={p.currency} />, dateOnly(p.paid_on), status(p)]}
            card={(p) => (
              <>
                <span className="flex items-start justify-between gap-3"><span className="font-medium">مطالبة رقم {p.number}</span>{status(p)}</span>
                <MoneyValue minor={p.amount} currency={p.currency} />
                <span className="text-small text-ink-muted">{dateOnly(p.paid_on)}</span>
              </>
            )} />
        </>
      )}
      {renaming && <Rename file={file} onClose={(saved) => { setRenaming(false); if (saved) void reload(); }} />}
    </>
  );
}

export default function Page() {
  return <Suspense><AppShell><PersonFile /></AppShell></Suspense>;
}
