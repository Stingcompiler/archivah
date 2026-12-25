"use client";

import { useState } from "react";
import { AppShell } from "@/components/AppShell";
import { MoneyValue } from "@/components/money";
import { Button, DataTable, EmptyState, FilterChips, Input, More, PageTitle, Problem, Skeleton, StatusTag } from "@/components/ui";
import { usePages, useRemote } from "@/lib/remote";
import { dateOnly } from "@/lib/text";
import type { Account, BankRow } from "@/lib/types";

const used = (r: BankRow) => (r.free === 0 ? <StatusTag tone="ok">مخصصة</StatusTag>
  : r.free < r.credit ? <StatusTag tone="warn">مخصص بعضها</StatusTag> : <StatusTag tone="neutral">بلا مطالبة معتمدة</StatusTag>);

function Transfers() {
  const [list, setList] = useState<"unclaimed" | "free" | "all">("unclaimed");
  const [typed, setTyped] = useState("");
  const [q, setQ] = useState("");
  const accounts = useRemote<{ accounts: Account[] }>("/accounts").data?.accounts ?? [];
  const currency = (r: BankRow) => accounts.find((a) => a.id === r.account_id)?.currency ?? "";
  const page = usePages<BankRow>(`/transactions?${new URLSearchParams({
    ...(list === "unclaimed" && { unclaimed: "true" }), ...(list === "free" && { free: "true" }), ...(q && { q }) })}`, "transactions");
  return (
    <>
      <PageTitle>حركات الكشف الدائنة</PageTitle>
      <FilterChips label="القائمة" value={list} onChange={setList} options={[
        { value: "unclaimed", label: "تحويلات بلا مطالبة" }, { value: "free", label: "فيها متاح" }, { value: "all", label: "الكل" }]} />
      <form className="flex flex-col gap-3 md:flex-row md:items-end" onSubmit={(e) => { e.preventDefault(); setQ(typed.trim()); }}>
        <Input label="بحث برقم العملية أو المبلغ أو الوصف" type="search" value={typed} onChange={(e) => { setTyped(e.target.value); if (!e.target.value) setQ(""); }} />
        <Button type="submit" kind="secondary">بحث</Button>
      </form>
      <Problem>{page.error}</Problem>
      {!page.rows ? page.busy && <Skeleton /> : !page.rows.length ? (
        <EmptyState>{q ? "لا نتيجة لهذا البحث." : list === "unclaimed" ? "كل التحويلات القديمة لها مطالبات." : "لا حركات بعد. ارفع كشف حساب."}</EmptyState>
      ) : (
        <DataTable label="حركات الكشف" rows={page.rows} id={(r) => r.id} heads={["التاريخ", "المبلغ", "الوصف", "المتاح", "الحالة"]}
          cells={(r) => [dateOnly(r.date), <MoneyValue key="c" minor={r.credit} currency={currency(r)} strong />,
            <bdi key="d" className="break-words">{r.description || r.reference}</bdi>, <MoneyValue key="f" minor={r.free} currency={currency(r)} />, <span key="u">{used(r)}</span>]}
          card={(r) => (
            <>
              <span className="flex items-start justify-between gap-3"><MoneyValue minor={r.credit} currency={currency(r)} strong />{used(r)}</span>
              <span className="break-words text-small"><bdi>{r.description || r.reference}</bdi></span>
              <span className="text-small text-ink-muted">{dateOnly(r.date)}</span>
            </>
          )} />
      )}
      <More next={page.next} busy={page.loadingMore} onMore={() => void page.loadMore()} />
    </>
  );
}

export default function Page() {
  return <AppShell><Transfers /></AppShell>;
}
