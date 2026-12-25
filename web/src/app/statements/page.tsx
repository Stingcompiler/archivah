"use client";

import { useState } from "react";
import { AppShell } from "@/components/AppShell";
import { type Imported, StatementResult, StatementUpload } from "@/components/Statement";
import { ButtonLink, Card, DataTable, EmptyState, More, PageTitle, Problem, Skeleton, StatusTag } from "@/components/ui";
import { decides } from "@/lib/access";
import { useSession } from "@/lib/hooks";
import { statementStatus } from "@/lib/labels";
import { usePages, useRemote } from "@/lib/remote";
import { dateOnly, dateTime } from "@/lib/text";
import type { Account } from "@/lib/types";

const period = (s: Imported) => (s.period_from && s.period_to ? `${dateOnly(s.period_from)} إلى ${dateOnly(s.period_to)}` : "");
const Tag = ({ s }: { s: Imported }) => {
  const [tone, text] = statementStatus[s.status] ?? ["neutral" as const, s.status];
  return <StatusTag tone={tone}>{text}</StatusTag>;
};

function Statements() {
  const session = useSession();
  const accounts = useRemote<{ accounts: Account[] }>("/accounts");
  const page = usePages<Imported>("/statements", "statements");
  const [sent, setSent] = useState<Imported>();
  if (!session) return null;
  const none = accounts.data && !accounts.data.accounts.some((a) => a.active);
  return (
    <>
      <PageTitle>كشوف الحساب</PageTitle>
      {decides(session) && (none ? (
        <EmptyState action={session.role === "admin" && <ButtonLink href="/settings/?part=accounts">أضف حساباً بنكياً</ButtonLink>}>
          أضف الحساب البنكي أولاً، ثم ارفع كشفه.
        </EmptyState>
      ) : (
        <Card title="كشف جديد">
          {sent && <StatementResult key={sent.id} first={sent} onEnd={() => void page.reload()} />}
          <StatementUpload accounts={accounts.data?.accounts ?? []} onSent={setSent} />
        </Card>
      ))}
      <h2 className="text-heading font-bold">الكشوف السابقة</h2>
      <Problem>{page.error}</Problem>
      {!page.rows ? page.busy && <Skeleton /> : !page.rows.length ? <EmptyState>لم يُرفع كشف بعد.</EmptyState> : (
        <DataTable label="كشوف الحساب" rows={page.rows} id={(s) => s.id} href={(s) => `/statements/view/?id=${s.id}`}
          heads={["الفترة", "الحساب", "الحركات الجديدة", "مطالبات طابقت", "رُفع", "الحالة"]}
          cells={(s) => [period(s) || <bdi key="f">{s.file_name}</bdi>, s.account.bank, s.rows_new, s.claims_matched, dateTime(s.created_at), <Tag key="t" s={s} />]}
          card={(s) => (
            <>
              <span className="flex items-start justify-between gap-3"><span className="font-medium">{period(s) || <bdi>{s.file_name}</bdi>}</span><Tag s={s} /></span>
              <span>{s.account.bank} · {s.rows_new} حركة جديدة</span>
              <span className="text-small text-ink-muted">{dateTime(s.created_at)}</span>
            </>
          )} />
      )}
      <More next={page.next} busy={page.loadingMore} onMore={() => void page.loadMore()} />
    </>
  );
}

export default function Page() {
  return <AppShell><Statements /></AppShell>;
}
