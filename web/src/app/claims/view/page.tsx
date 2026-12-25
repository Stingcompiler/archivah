"use client";

import { useState } from "react";
import { AppShell } from "@/components/AppShell";
import { ClaimTag } from "@/components/ClaimTag";
import { DiffStrip, MoneyValue, ReferenceNumber } from "@/components/money";
import { StoredPicture } from "@/components/Picture";
import { Button, Card, Checkbox, Confirm, EmptyState, Facts, Input, OfflineNotice, PageTitle, Problem, Skeleton, StatusTag,
         Textarea } from "@/components/ui";
import { decides } from "@/lib/access";
import { api } from "@/lib/api";
import type { Claim } from "@/lib/db";
import { useOnline, useParam, useSession } from "@/lib/hooks";
import { claimEvents, reasons } from "@/lib/labels";
import { money } from "@/lib/money";
import { useAction, usePages, useRemote } from "@/lib/remote";
import { dateOnly, dateTime } from "@/lib/text";
import type { BankRow } from "@/lib/types";

interface Details {
  claim: Claim;
  candidates: (BankRow & { by: "reference" | "amount_and_date" })[];
  same_reference: Claim[];
  allocations: { amount: number; reversed: boolean; row: BankRow }[];
  reading: { status: string; reference: string; amount: number | null; paid_on: string | null } | null;
  history: { action: string; at: string; by: string | null; note: string }[];
}

const source: Record<string, string> = { staff: "موظف", page: "صفحة الدافع", api: "نظام مرتبط" };

function CandidateRow({ row, currency, checked, disabled, onPick }:
  { row: BankRow & { by?: string }; currency: string; checked: boolean; disabled: boolean; onPick: (on: boolean) => void }) {
  return (
    <li className={`rounded-md border p-3 ${checked ? "border-brand bg-brand-tint" : "border-line"}`}>
      <Checkbox checked={checked} disabled={disabled} onChange={(e) => onPick(e.target.checked)}>
        <span className="flex flex-wrap items-baseline gap-x-3">
          <MoneyValue minor={row.credit} currency={currency} strong /><span>{dateOnly(row.date)}</span>
          {row.by && <StatusTag tone={row.by === "reference" ? "ok" : "neutral"}>
            {row.by === "reference" ? "رقم العملية نفسه" : "المبلغ والتاريخ"}</StatusTag>}
        </span>
        <span className="block break-words text-small text-ink-muted"><bdi>{row.description || row.reference}</bdi></span>
        {row.free !== row.credit && (
          <span className="block text-small text-warn">المتاح منها: <MoneyValue minor={row.free} currency={currency} /></span>)}
      </Checkbox>
    </li>
  );
}

/** Any row that still has money in it, for what the rules did not suggest. */
function FindRow({ claim, picked, onPick }: { claim: Claim; picked: Set<string>; onPick: (row: BankRow) => void }) {
  const [typed, setTyped] = useState("");
  const [q, setQ] = useState("");
  const found = usePages<BankRow>(q ? `/transactions?${new URLSearchParams({ free: "true", q })}` : null, "transactions");
  return (
    <details>
      <summary className="min-h-touch cursor-pointer py-3 font-medium text-link">ابحث في الكشف عن حركة أخرى</summary>
      <form className="flex flex-col gap-3 md:flex-row md:items-end" onSubmit={(e) => { e.preventDefault(); setQ(typed.trim()); }}>
        <Input label="رقم العملية أو المبلغ أو كلمة من الوصف" value={typed} onChange={(e) => setTyped(e.target.value)} />
        <Button type="submit" kind="secondary">بحث</Button>
      </form>
      <Problem>{q ? found.error : undefined}</Problem>
      {q && found.rows?.length === 0 && <p className="pt-3 text-ink-muted">لا حركة متاحة بهذا البحث.</p>}
      <ul className="flex flex-col gap-2 pt-3">
        {found.rows?.filter((r) => !picked.has(r.id)).slice(0, 20).map((r) => (
          <CandidateRow key={r.id} row={r} currency={claim.currency} checked={false} disabled={false} onPick={() => onPick(r)} />
        ))}
      </ul>
    </details>
  );
}

function Decision({ details, onDone }: { details: Details; onDone: () => Promise<void> }) {
  const { claim } = details;
  const online = useOnline();
  const [rows, setRows] = useState<BankRow[]>(details.candidates);
  const first = claim.status === "matched" ? details.candidates.filter((c) => c.by === "reference").map((c) => c.id) : [];
  const [picked, setPicked] = useState(new Set(first));
  const [note, setNote] = useState("");
  const [anyway, setAnyway] = useState(false);
  const [rejecting, setRejecting] = useState(false);
  const { busy, error, run } = useAction();
  const chosen = rows.filter((r) => picked.has(r.id));
  // Each row gives what it has, until the claim is covered.
  let missing = claim.amount;
  const parts = chosen.map((r) => {
    const amount = Math.min(r.free, Math.max(0, missing));
    missing -= amount;
    return { transaction_id: r.id, amount };
  }).filter((p) => p.amount > 0);
  const given = claim.amount - missing;
  const plain = claim.status === "matched" && picked.size === first.length && first.every((id) => picked.has(id));
  const send = (action: string, body: object) => run(async () => {
    await api(`/claims/${claim.id}/${action}`, { method: "POST", body: { version: claim.version, note, ...body } });
    await onDone();
  });
  const pick = (id: string, on: boolean) => {
    const next = new Set(picked);
    if (on) next.add(id); else next.delete(id);
    setPicked(next);
    setAnyway(false);
  };
  return (
    <>
      <Card title="حركات الكشف المرشحة">
        {!rows.length && <p className="text-ink-muted">لا حركة مرشحة لهذه المطالبة.</p>}
        <ul className="flex flex-col gap-2">
          {rows.map((r) => (
            <CandidateRow key={r.id} row={r} currency={claim.currency} checked={picked.has(r.id)} disabled={!online || busy}
              onPick={(on) => pick(r.id, on)} />
          ))}
        </ul>
        {online && <FindRow claim={claim} picked={new Set(rows.map((r) => r.id))}
          onPick={(r) => { setRows([...rows, r]); pick(r.id, true); }} />}
      </Card>
      <Card title="القرار">
        {!online && <OfflineNotice>يمكنك الاطلاع الآن. الاعتماد والرفض يحتاجان اتصالاً.</OfflineNotice>}
        {picked.size > 0 && <DiffStrip claimed={claim.amount} found={given} currency={claim.currency} />}
        {picked.size > 0 && given !== claim.amount && (
          <Checkbox checked={anyway} onChange={(e) => setAnyway(e.target.checked)}>
            أعتمد {money(given)} فقط، مع وجود الفرق
          </Checkbox>
        )}
        <Textarea label={plain ? "ملاحظة (اختيارية، وإلزامية عند الرفض)" : "سبب القرار"} rows={3} maxLength={500} value={note}
          disabled={!online || busy} onChange={(e) => setNote(e.target.value)} />
        <Problem>{error}</Problem>
        <div className="flex flex-col gap-2 md:flex-row">
          <Button busy={busy} disabled={!online || !parts.length || (!plain && !note.trim()) || (given !== claim.amount && !anyway)}
            onClick={() => void send("confirm", plain ? {} : { allocations: parts, accept_difference: anyway })}>اعتماد</Button>
          <Button kind="danger" disabled={!online || busy || !note.trim()} onClick={() => setRejecting(true)}>رفض</Button>
        </div>
        {!plain && <p className="text-small text-ink-muted">اختر الحركة التي تثبت السداد واكتب السبب للاعتماد، أو اكتب السبب للرفض.</p>}
      </Card>
      {rejecting && (
        <Confirm title="رفض المطالبة" action="رفض" danger busy={busy} error={error} onClose={() => setRejecting(false)}
          onYes={() => void send("reject", {}).then((ok) => { if (ok) setRejecting(false); })}>
          <p>تُرفض مطالبة {claim.payer_name} بهذا السبب: {note}</p>
        </Confirm>
      )}
    </>
  );
}

function Reverse({ claim, onDone }: { claim: Claim; onDone: () => Promise<void> }) {
  const [asking, setAsking] = useState(false);
  const [note, setNote] = useState("");
  const { busy, error, run } = useAction();
  return (
    <>
      <Button kind="danger" onClick={() => setAsking(true)}>إلغاء الاعتماد</Button>
      {asking && (
        <Confirm title="إلغاء الاعتماد" action="إلغاء الاعتماد" danger busy={busy} error={error} onClose={() => setAsking(false)}
          onYes={() => void run(async () => {
            await api(`/claims/${claim.id}/reverse`, { method: "POST", body: { version: claim.version, note } });
            await onDone();
          })}>
          <p>تعود الحركة البنكية متاحة لمطالبة أخرى. يبقى الاعتماد وإلغاؤه في السجل.</p>
          <Textarea label="سبب الإلغاء" rows={3} maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} />
        </Confirm>
      )}
    </>
  );
}

function Review() {
  const session = useSession();
  const id = useParam("id");
  const { data, error, busy, missing, reload } = useRemote<Details>(id ? `/claims/${id}` : null);
  if (!session) return null;
  if (!data) {
    return (
      <>
        <PageTitle back="/claims/">مراجعة المطالبة</PageTitle>
        {missing || !id ? <EmptyState>هذه المطالبة غير موجودة.</EmptyState> : busy ? <Skeleton /> : <Problem>{error}</Problem>}
      </>
    );
  }
  const { claim } = data;
  const open = ["awaiting_statement", "matched", "needs_review"].includes(claim.status);
  return (
    <>
      <PageTitle back="/claims/" action={<ClaimTag claim={claim} />}>مطالبة رقم {claim.number}</PageTitle>
      <Problem>{error}</Problem>
      {claim.reason && open && <p className="rounded-lg bg-warn-bg p-3 text-warn">{reasons[claim.reason]?.[1]}</p>}
      <div className="grid gap-4 lg:grid-cols-2">
        <div className="flex min-w-0 flex-col gap-4">
          <Card title={claim.payer_name}>
            <Facts rows={[
              ["المبلغ", <MoneyValue key="a" minor={claim.amount} currency={claim.currency} strong />],
              ["رقم العملية", <ReferenceNumber key="r" value={claim.reference} copy />],
              ["تاريخ السداد", dateOnly(claim.paid_on)],
              ["رقم الدافع", claim.payer_id && <bdi key="p" dir="ltr">{claim.payer_id}</bdi>],
              ["الغرض", claim.purpose],
              ["المصدر", source[claim.source]],
              ["رقمها في نظامكم", claim.external_id && <bdi key="x" dir="ltr">{claim.external_id}</bdi>],
              ["سبب القرار", claim.note],
            ]} />
          </Card>
          {claim.file_id && (
            <Card title="صورة الإشعار">
              <StoredPicture file={claim.file_id} alt="صورة إشعار السداد" />
              {data.reading?.status === "done" && (data.reading.reference || data.reading.amount !== null) && (
                <Facts rows={[
                  ["المقروء من الصورة", data.reading.reference && <ReferenceNumber key="r" value={data.reading.reference} />],
                  ["المبلغ في الصورة", data.reading.amount !== null && <MoneyValue key="a" minor={data.reading.amount} currency={claim.currency} />],
                ].filter(([, v]) => v) as [string, React.ReactNode][]} />
              )}
              <p className="text-small text-ink-muted">الصورة مرفق للرجوع إليه فقط. إثبات السداد هو الحركة في كشف الحساب.</p>
            </Card>
          )}
          {data.same_reference.length > 0 && (
            <Card title="مطالبات بالرقم نفسه">
              <ul className="flex flex-col">
                {data.same_reference.map((c) => (
                  <li key={c.id} className="flex flex-wrap items-center justify-between gap-3 border-t border-line py-2">
                    <span>رقم {c.number} · {c.payer_name} · <MoneyValue minor={c.amount} currency={c.currency} /></span><ClaimTag claim={c} />
                  </li>
                ))}
              </ul>
            </Card>
          )}
        </div>
        <div className="flex min-w-0 flex-col gap-4">
          {open && decides(session) && <Decision key={`${claim.id}-${claim.version}`} details={data} onDone={reload} />}
          {data.allocations.length > 0 && (
            <Card title="الحركات المخصصة" action={claim.status === "confirmed" && decides(session) && <Reverse claim={claim} onDone={reload} />}>
              <ul className="flex flex-col gap-2">
                {data.allocations.map((a) => (
                  <li key={a.row.id} className="rounded-md bg-surface-subtle p-3">
                    <span className="flex flex-wrap items-baseline justify-between gap-3">
                      <MoneyValue minor={a.amount} currency={claim.currency} strong /><span>{dateOnly(a.row.date)}</span>
                      {a.reversed && <StatusTag tone="neutral">أُلغي تخصيصها</StatusTag>}
                    </span>
                    <span className="block break-words text-small text-ink-muted"><bdi>{a.row.description || a.row.reference}</bdi></span>
                  </li>
                ))}
              </ul>
            </Card>
          )}
          <Card title="السجل">
            <ol className="flex flex-col">
              {data.history.map((h, i) => (
                <li key={i} className="border-t border-line py-2">
                  <span className="font-medium">{claimEvents[h.action] ?? h.action}</span>
                  <span className="block text-small text-ink-muted">{h.by ?? "النظام"} · {dateTime(h.at)}</span>
                  {h.note && <span className="block text-small">{h.note}</span>}
                </li>
              ))}
            </ol>
          </Card>
        </div>
      </div>
    </>
  );
}

export default function Page() {
  return <AppShell><Review /></AppShell>;
}
