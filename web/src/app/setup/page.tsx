"use client";

import { useRouter } from "next/navigation";
import { type ReactNode, useState } from "react";
import { AppShell } from "@/components/AppShell";
import { AddAccount } from "@/components/settings/Accounts";
import { Invite } from "@/components/settings/Members";
import { PayerPage, useOptions } from "@/components/settings/Organisation";
import { ImportPayers } from "@/components/settings/Payers";
import { type Imported, StatementResult, StatementUpload } from "@/components/Statement";
import { Button, Card, EmptyState, Input, PageTitle, Problem, Skeleton } from "@/components/ui";
import { has, homeOf } from "@/lib/access";
import { useSession } from "@/lib/hooks";
import { useRemote } from "@/lib/remote";
import type { Account } from "@/lib/types";

/** A new organisation gets to its first match alone (ARCHITECTURE 12, phase 4). Every step can be left for later. */
function Setup() {
  const session = useSession();
  const router = useRouter();
  const options = useOptions(["name"]);
  const accounts = useRemote<{ accounts: Account[] }>("/accounts");
  const payers = useRemote<{ total: number }>("/payers");
  const [at, setAt] = useState(0);
  const [sent, setSent] = useState<Imported>();
  if (!session) return null;
  if (session.role !== "admin") return <EmptyState>الإعداد لمدير المؤسسة.</EmptyState>;
  if (!options.form) return options.error ? <Problem>{options.error}</Problem> : <Skeleton />;
  const have = accounts.data?.accounts ?? [];

  const steps: { title: string; done: boolean; body: ReactNode; next?: () => Promise<boolean> }[] = [
    { title: "اسم المؤسسة", done: Boolean(options.form.name), next: () => options.save(), body: (
      <Input label="اسم المؤسسة" maxLength={200} value={options.form.name} onChange={(e) => options.set({ name: e.target.value })}
        hint="يظهر للأعضاء وللدافعين وفي التقارير." />) },
    ...(has(session, "payments") ? [
      { title: "الحساب البنكي", done: have.length > 0, body: (
        <>
          {have.length > 0 && <ul className="list-inside list-disc">{have.map((a) => <li key={a.id}>{a.bank} · <bdi dir="ltr">{a.number}</bdi></li>)}</ul>}
          <p>الحساب الذي يحوّل إليه الدافعون. يمكنك إضافة أكثر من حساب.</p>
          <AddAccount onAdded={() => void accounts.reload()} />
        </>) },
      { title: "قائمة الدافعين", done: Boolean(payers.data?.total), body: (
        <>
          {Boolean(payers.data?.total) && <p className="text-ok">في القائمة {payers.data!.total.toLocaleString("en-US")}.</p>}
          <ImportPayers onDone={() => void payers.reload()} />
        </>) },
      { title: "أول كشف حساب", done: sent?.status === "imported", body: have.length ? (
        <>
          {sent && <StatementResult key={sent.id} first={sent} onEnd={setSent} />}
          <StatementUpload accounts={have} onSent={setSent} />
        </>) : <p>أضف الحساب البنكي أولاً.</p> },
      { title: "صفحة الدافع", done: options.form.page_open, body: <PayerPage /> },
    ] : []),
    { title: "فريق العمل", done: false, body: <Invite onSent={() => {}} /> },
  ];
  const step = steps[at]!;
  const last = at === steps.length - 1;
  const go = async () => {
    if (step.next && !(await step.next())) return;
    if (!last) { setAt(at + 1); scrollTo({ top: 0 }); return; }
    if (await options.save({ setup_done: true })) router.push(homeOf(session));
  };
  return (
    <>
      <PageTitle>إعداد المؤسسة</PageTitle>
      <label className="flex flex-col gap-2 text-small">الخطوة {at + 1} من {steps.length}<progress value={at + 1} max={steps.length} /></label>
      <Card title={step.title}>{step.body}</Card>
      <Problem>{options.error}</Problem>
      <div className="flex flex-col gap-2 md:flex-row">
        <Button busy={options.busy} onClick={() => void go()}>{last ? "إنهاء الإعداد" : step.done ? "التالي" : "لاحقاً، وأكمل"}</Button>
        {at > 0 && <Button kind="secondary" onClick={() => setAt(at - 1)}>السابق</Button>}
      </div>
    </>
  );
}

export default function Page() {
  return <AppShell><Setup /></AppShell>;
}
