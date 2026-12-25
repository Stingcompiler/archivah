"use client";

import { useState } from "react";
import { AppShell } from "@/components/AppShell";
import { MoneyValue } from "@/components/money";
import { Button, Card, DataTable, EmptyState, Input, PageTitle, Problem, Select, Skeleton } from "@/components/ui";
import { download } from "@/lib/api";
import { money, today } from "@/lib/money";
import { useAction, useRemote } from "@/lib/remote";
import type { Account } from "@/lib/types";

interface Answer {
  title: string; statement: string; heads: string[]; rows: (string | number)[][]; money_columns: number[];
  totals: { currency: string; state: string; count: number; amount: number }[]; cut: boolean;
}
const SHOWN = 200;

function Report() {
  const [start, setStart] = useState(`${today().slice(0, 8)}01`);
  const [end, setEnd] = useState(today());
  const [template, setTemplate] = useState("timeline");
  const [account, setAccount] = useState("");
  const accounts = useRemote<{ accounts: Account[] }>("/accounts").data?.accounts ?? [];
  const query = new URLSearchParams({ start, end, template, ...(account && { account_id: account }) }).toString();
  const good = start && end && start <= end;
  const { data, error, busy } = useRemote<Answer>(good ? `/reports/claims?${query}` : null);
  const file = useAction();
  const save = (kind: string) => void file.run(() => download(`/reports/claims?${query}&as_file=${kind}`, `archivah-${start}-${end}.${kind}`));
  const cell = (value: string | number, i: number) => (data!.money_columns.includes(i) ? money(value as number) : String(value));
  return (
    <>
      <PageTitle>تقرير الفترة</PageTitle>
      <Card>
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
          <Input label="من" type="date" value={start} max={end} onChange={(e) => setStart(e.target.value)} error={good ? undefined : "البداية بعد النهاية."} />
          <Input label="إلى" type="date" value={end} onChange={(e) => setEnd(e.target.value)} />
          <Select label="الشكل" value={template} onChange={(e) => setTemplate(e.target.value)}>
            <option value="timeline">سجل زمني</option><option value="daily">ملخص يومي</option><option value="payer">تجميع حسب الدافع</option>
          </Select>
          {accounts.length > 1 && (
            <Select label="الحساب" value={account} onChange={(e) => setAccount(e.target.value)}>
              <option value="">كل الحسابات</option>{accounts.map((a) => <option key={a.id} value={a.id}>{a.bank} · {a.number}</option>)}
            </Select>
          )}
        </div>
        <div className="flex flex-col gap-2 md:flex-row">
          <Button busy={file.busy} disabled={!data?.rows.length} onClick={() => save("xlsx")}>تنزيل Excel</Button>
          <Button kind="secondary" disabled={!data?.rows.length || file.busy} onClick={() => save("csv")}>تنزيل CSV</Button>
        </div>
        <Problem>{file.error}</Problem>
      </Card>
      <Problem>{error}</Problem>
      {!data ? busy && good && <Skeleton /> : !data.rows.length ? <EmptyState>لا مطالبات في هذه الفترة.</EmptyState> : (
        <>
          <Card title="المجموع حسب الحالة">
            <dl className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
              {data.totals.map((t) => (
                <div key={t.currency + t.state} className="rounded-md bg-surface-subtle p-3">
                  <dt className="text-small text-ink-muted">{t.state} ({t.count})</dt>
                  <dd><MoneyValue minor={t.amount} currency={t.currency} strong /></dd>
                </div>
              ))}
            </dl>
          </Card>
          <p className="font-medium">{data.statement}</p>
          {data.cut && <p className="text-warn">الفترة طويلة، فقُطع التقرير عند 20,000 مطالبة. اختر فترة أقصر.</p>}
          {data.rows.length > SHOWN && <p className="text-ink-muted">المعروض أول {SHOWN} صف من {data.rows.length.toLocaleString("en-US")}. الملف فيه كلها.</p>}
          <DataTable label={data.title} heads={data.heads} rows={data.rows.slice(0, SHOWN)} id={(r) => r.join("|")}
            cells={(r) => r.map((v, i) => <bdi key={i} className="figures">{cell(v, i)}</bdi>)}
            card={(r) => (
              <dl className="flex flex-col gap-1">
                {r.map((v, i) => (v === "" ? null : (
                  <div key={i} className="flex justify-between gap-3">
                    <dt className="shrink-0 text-small text-ink-muted">{data.heads[i]}</dt><dd className="min-w-0 break-words text-end"><bdi className="figures">{cell(v, i)}</bdi></dd>
                  </div>)))}
              </dl>
            )} />
        </>
      )}
    </>
  );
}

export default function Page() {
  return <AppShell><Report /></AppShell>;
}
