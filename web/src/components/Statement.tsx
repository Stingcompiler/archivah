"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { uploadNow } from "@/lib/captures";
import { statementStatus } from "@/lib/labels";
import { useAction } from "@/lib/remote";
import { dateOnly, dateTime } from "@/lib/text";
import type { Account } from "@/lib/types";
import { MoneyValue } from "./money";
import { Button, Facts, FileButton, Problem, Select, StatusTag } from "./ui";

interface Columns { header: string[]; sample: string[][] }
export interface Imported {
  id: string; account: Account; file_name: string; status: string; problem: string; warnings: string[];
  columns: Columns | { dates: [string, string, string][] } | null; period_from: string | null; period_to: string | null;
  opening_balance: number | null; closing_balance: number | null; rows_total: number; rows_new: number;
  claims_matched: number; created_at: string; voided: { at: string; by: string; note: string } | null;
}

export const STATEMENT_FILES = ".pdf,.xlsx,.csv,application/pdf,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";

/** The file goes straight to the server. No copy of a bank statement stays on the device (R13). */
export function StatementUpload({ accounts, onSent }: { accounts: Account[]; onSent: (made: Imported) => void }) {
  const open = accounts.filter((a) => a.active);
  const [account, setAccount] = useState("");
  const [share, setShare] = useState<number>();
  const { busy, error, run } = useAction();
  const chosen = open.length === 1 ? open[0]!.id : account;
  const send = (file: File) => run(async () => {
    setShare(0);
    try {
      const { file_id } = await uploadNow(file, "table", setShare);
      onSent(await api<Imported>("/statements", { method: "POST", body: { account_id: chosen, file_id, file_name: file.name.slice(0, 200) } }));
    } finally {
      setShare(undefined);
    }
  });
  return (
    <div className="flex flex-col gap-3">
      {open.length > 1 && (
        <Select label="الحساب البنكي" value={account} onChange={(e) => setAccount(e.target.value)}>
          <option value="">اختر الحساب</option>
          {open.map((a) => <option key={a.id} value={a.id}>{a.bank} · {a.number}</option>)}
        </Select>
      )}
      <FileButton accept={STATEMENT_FILES} kind="primary" disabled={!chosen || busy} onFiles={([f]) => void send(f!)}>رفع كشف حساب</FileButton>
      {share !== undefined && (
        <label className="flex flex-col gap-1 text-small">جارٍ الرفع {Math.round(share * 100)}%<progress value={share} max={1} /></label>
      )}
      <Problem>{error}</Problem>
      <p className="text-small text-ink-muted">الكشف كما نزّلته من البنك: PDF أو Excel أو CSV. لا تعدّل فيه. رفع كشف متداخل مع سابقه لا يكرر الحركات.</p>
    </div>
  );
}

const COLUMNS = [["other", "لا يهم"], ["date", "التاريخ"], ["description", "الوصف"], ["reference", "رقم العملية"], ["debit", "المدين (خارج)"],
                 ["credit", "الدائن (داخل)"], ["amount", "المبلغ"], ["drcr", "نوع الحركة (مدين أو دائن)"], ["balance", "الرصيد"]] as const;

/** The file has no header this app knows. The person says once what each column is; the account remembers. */
function ChooseColumns({ row, onDone }: { row: Imported; onDone: (now: Imported) => void }) {
  const { header, sample } = row.columns as Columns;
  const [chosen, setChosen] = useState<string[]>(() => header.map(() => "other"));
  const { busy, error, run } = useAction();
  return (
    <form className="flex flex-col gap-4" onSubmit={(e) => {
      e.preventDefault();
      void run(async () => onDone(await api<Imported>(`/statements/${row.id}/columns`, { method: "POST", body: { roles: chosen } })));
    }}>
      <p>لم نتعرف على أعمدة هذا الملف. حدد ما في كل عمود مرة واحدة، ونتذكره لهذا الحساب.</p>
      <div className="grid gap-4 md:grid-cols-2">
        {header.map((name, i) => (
          <Select key={i} label={`العمود ${i + 1}: ${name || "بلا عنوان"}`} value={chosen[i]}
            hint={<bdi>{sample.map((r) => r[i]).filter(Boolean).slice(0, 3).join(" ، ") || "فارغ"}</bdi>}
            onChange={(e) => setChosen(chosen.map((c, n) => (n === i ? e.target.value : c)))}>
            {COLUMNS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </Select>
        ))}
      </div>
      <Problem>{error}</Problem>
      <Button type="submit" busy={busy}>متابعة</Button>
    </form>
  );
}

/** Every date in the file can be read two ways. A wrong guess would put each movement on another day, for good. */
function ChooseDates({ row, dates, onDone }: { row: Imported; dates: [string, string, string][]; onDone: (now: Imported) => void }) {
  const { busy, error, run } = useAction();
  const [printed, day, month] = dates.find(([, a, b]) => a !== b) ?? dates[0]!;
  const choose = (date_order: "day" | "month") => void run(async () =>
    onDone(await api<Imported>(`/statements/${row.id}/columns`, { method: "POST", body: { date_order } })));
  return (
    <div className="flex flex-col gap-3">
      <p>ما معنى التاريخ <bdi dir="ltr" className="font-bold">{printed}</bdi> في هذا الكشف؟ نسأل مرة واحدة ونتذكر الجواب لهذا الحساب.</p>
      <div className="flex flex-col gap-2 md:flex-row">
        <Button kind="secondary" disabled={busy} onClick={() => choose("day")}>{dateOnly(day)}</Button>
        <Button kind="secondary" disabled={busy} onClick={() => choose("month")}>{dateOnly(month)}</Button>
      </div>
      <Problem>{error}</Problem>
    </div>
  );
}

/** What became of one uploaded statement. It follows the reading until it ends. */
export function StatementResult({ first, onEnd }: { first: Imported; onEnd?: (row: Imported) => void }) {
  const [row, setRow] = useState(first);
  useEffect(() => setRow(first), [first]);
  useEffect(() => {
    if (row.status !== "uploaded") return void onEnd?.(row);
    const timer = setInterval(() => void api<Imported>(`/statements/${row.id}`).then(setRow, () => {}), 1500);
    return () => clearInterval(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [row.status, row.id]);
  const [tone, text] = statementStatus[row.status] ?? ["neutral", row.status];
  return (
    <div className="flex flex-col gap-3" role="status">
      <span className="flex flex-wrap items-center justify-between gap-3">
        <span className="min-w-0 break-words font-medium"><bdi>{row.file_name || "كشف حساب"}</bdi></span><StatusTag tone={tone}>{text}</StatusTag>
      </span>
      {row.status === "uploaded" && <p>جارٍ قراءة الكشف والتحقق من كل رصيد فيه.</p>}
      {row.status === "needs_columns" && row.columns && ("dates" in row.columns
        ? <ChooseDates row={row} dates={row.columns.dates} onDone={setRow} /> : <ChooseColumns key={row.id} row={row} onDone={setRow} />)}
      {row.status === "rejected" && (
        <>
          <p className="text-danger">{row.problem}</p>
          <p className="text-small text-ink-muted">لم يُحفظ شيء من هذا الكشف. نزّله من جديد من البنك ثم ارفعه.</p>
        </>
      )}
      {row.voided && (
        <p className="rounded-md bg-neutral-bg p-3 text-neutral">
          أُبطل في {dateTime(row.voided.at)} بقرار من {row.voided.by}. السبب: {row.voided.note}. لا تُثبت حركاته سداداً، إلا ما ورد منها في كشف آخر مقبول.
        </p>
      )}
      {(row.status === "imported" || row.voided) && (
        <>
          <Facts rows={[
            ["الحساب", <span key="a">{row.account.bank} · <bdi dir="ltr">{row.account.number}</bdi></span>],
            ["الفترة", row.period_from && row.period_to && `${dateOnly(row.period_from)} إلى ${dateOnly(row.period_to)}`],
            ["الحركات", `${row.rows_total.toLocaleString("en-US")}، منها ${row.rows_new.toLocaleString("en-US")} جديدة`],
            ["مطالبات طابقت حركات", row.claims_matched.toLocaleString("en-US")],
            ["الرصيد الافتتاحي", row.opening_balance !== null && <MoneyValue key="o" minor={row.opening_balance} currency={row.account.currency} />],
            ["الرصيد الختامي", row.closing_balance !== null && <MoneyValue key="c" minor={row.closing_balance} currency={row.account.currency} />],
            ["رُفع", dateTime(row.created_at)],
          ]} />
          {row.warnings.map((w) => <p key={w} className="rounded-md bg-warn-bg p-3 text-warn">{w}</p>)}
        </>
      )}
    </div>
  );
}
