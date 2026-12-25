"use client";

import { useState } from "react";
import { AppShell } from "@/components/AppShell";
import { MoneyValue, ReferenceNumber } from "@/components/money";
import { Button, Card, EmptyState, Input, PageTitle, Problem, Select, Skeleton, StatusTag, type Tone } from "@/components/ui";
import { api } from "@/lib/api";
import { useSession } from "@/lib/hooks";
import { parseMoney, today } from "@/lib/money";
import { useAction, useRemote } from "@/lib/remote";
import { dateTime } from "@/lib/text";
import type { Account } from "@/lib/types";

interface Credit {
  balance: number; unit_price: number; keep_days: number; accounts: Account[];
  topups: { number: number; reference: string; amount: number; status: string; at: string }[];
  entries: { kind: string; units: number; balance: number; at: string }[];
}
const states: Record<string, [Tone, string]> = { waiting: ["warn", "بانتظار المطابقة"], credited: ["ok", "أُضيف"],
                                                 rejected: ["danger", "مرفوض"], reversed: ["neutral", "أُلغي"] };
const kinds: Record<string, string> = { free: "رصيد مجاني", topup: "شحن", spent: "قراءة صفحات", returned: "أُعيد: صفحات لم تُقرأ", reversed: "أُلغي شحن" };

function CreditScreen() {
  const person = useSession()?.tenant.kind === "individual";
  const { data, error, reload } = useRemote<Credit>(person ? "/credit" : null);
  const [form, setForm] = useState({ account_id: "", reference: "", amount: "", paid_on: today() });
  const [wrong, setWrong] = useState<string>();
  const [sent, setSent] = useState<number>();
  const act = useAction();
  if (!person) return <EmptyState>هذه الشاشة لحسابات الأفراد.</EmptyState>;
  if (!data) return error ? <Problem>{error}</Problem> : <Skeleton />;
  const account = data.accounts.find((a) => a.id === form.account_id) ?? data.accounts[0];
  return (
    <>
      <PageTitle back="/more/">الرصيد والشحن</PageTitle>
      <Card title="رصيدك"><p className="text-display font-bold">{data.balance.toLocaleString("en-US")} صفحة</p>
        <p className="text-small text-ink-muted">تُخصم وحدة عن كل صفحة تُقرأ. تُحذف مستنداتك تلقائياً بعد {data.keep_days} أيام، ولك حذفها قبل ذلك.</p></Card>
      {account && data.unit_price > 0 && (
        <Card title="شحن الرصيد">
          <p>حوّل إلى هذا الحساب، ثم اكتب بيانات التحويل. يُضاف الرصيد بعد ظهور التحويل في كشف حسابنا. سعر الصفحة: <MoneyValue minor={data.unit_price} currency={account.currency} />.</p>
          <form className="flex flex-col gap-4 md:items-start" onSubmit={(e) => {
            e.preventDefault();
            const amount = parseMoney(form.amount);
            if (!amount) return setWrong("اكتب المبلغ بالأرقام.");
            void act.run(async () => {
              setSent((await api<{ number: number }>("/credit/topups", { method: "POST", body: { ...form, account_id: account.id, amount } })).number);
              setForm({ ...form, reference: "", amount: "" });
              await reload();
            });
          }}>
            {data.accounts.length > 1 ? (
              <Select label="الحساب" value={account.id} onChange={(e) => setForm({ ...form, account_id: e.target.value })}>
                {data.accounts.map((a) => <option key={a.id} value={a.id}>{a.bank} · {a.number}</option>)}</Select>
            ) : <p className="font-medium">{account.bank} · <ReferenceNumber value={account.number} copy /> {account.holder}</p>}
            <Input label="رقم العملية" required dir="ltr" maxLength={80} value={form.reference} onChange={(e) => setForm({ ...form, reference: e.target.value })} />
            <Input label="المبلغ" required dir="ltr" inputMode="decimal" error={wrong} value={form.amount} onChange={(e) => { setWrong(undefined); setForm({ ...form, amount: e.target.value }); }} />
            <Input label="تاريخ التحويل" required type="date" max={today()} value={form.paid_on} onChange={(e) => setForm({ ...form, paid_on: e.target.value })} />
            <Problem>{act.error}</Problem>
            {sent !== undefined && <p role="status" className="text-ok">وصل طلب الشحن رقم {sent}. نراجعه مع كشف الحساب.</p>}
            <Button type="submit" busy={act.busy}>إرسال</Button>
          </form>
        </Card>
      )}
      {data.topups.length > 0 && (
        <Card title="طلبات الشحن"><ul className="flex flex-col">
          {data.topups.map((t) => (
            <li key={t.number} className="flex flex-wrap items-center justify-between gap-3 border-t border-line py-2">
              <span>رقم {t.number} · <MoneyValue minor={t.amount} currency={account?.currency} /> · <ReferenceNumber value={t.reference} /></span>
              <StatusTag tone={states[t.status]?.[0] ?? "neutral"}>{states[t.status]?.[1] ?? t.status}</StatusTag></li>))}
        </ul></Card>
      )}
      <Card title="حركة الرصيد">
        {!data.entries.length && <p className="text-ink-muted">لا حركة بعد.</p>}
        <ul className="flex flex-col">
          {data.entries.map((e, i) => (
            <li key={i} className="flex items-center justify-between gap-3 border-t border-line py-2">
              <span><span className="block">{kinds[e.kind] ?? e.kind}</span><span className="block text-small text-ink-muted">{dateTime(e.at)}</span></span>
              <span className="figures font-semibold"><bdi dir="ltr">{e.units > 0 ? "+" : ""}{e.units}</bdi></span></li>))}
        </ul>
      </Card>
    </>
  );
}

export default function Page() {
  return <AppShell><CreditScreen /></AppShell>;
}
