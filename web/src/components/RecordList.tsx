import { dateTime } from "@/lib/text";
import type { FoundRecord } from "@/lib/types";
import { DataTable } from "./ui";

/** What names a record in a list: its first values. Each stays whole, so a date is not cut at its hyphen. */
export function valuesOf(r: FoundRecord) {
  const filled = r.values.filter((v) => v.value);
  if (!filled.length) return `مستند رقم ${r.number}`;
  return filled.map((v, i) => (
    <span key={v.label}>{i > 0 && " · "}{v.label}: <bdi className={v.value.length < 20 ? "whitespace-nowrap" : ""}>{v.value}</bdi></span>));
}

/** Why a paper was found: nobody checked this text, so it is said to be as read. */
const Found = ({ r }: { r: FoundRecord }) => r.found && (
  <span className="block break-words text-small font-regular text-ink">
    من نص المستند كما قُرئ{r.found.page > 1 && `، صفحة ${r.found.page}`}: <bdi>{r.found.before}<b>{r.found.word}</b>{r.found.after}</bdi>
  </span>);

export function RecordList({ label, rows }: { label: string; rows: FoundRecord[] }) {
  return (
    <DataTable label={label} rows={rows} id={(r) => r.document_id} href={(r) => `/documents/review/?id=${r.document_id}`}
      heads={["السجل", "النوع", "الدفعة", "رقمه في نظامكم", "اعتُمد"]}
      cells={(r) => [<span key="v">{valuesOf(r)}<Found r={r} /></span>, r.template ?? "نص", r.batch, <bdi key="x" dir="ltr">{r.external_ref}</bdi>, dateTime(r.approved_at)]}
      card={(r) => (
        <>
          <span className="break-words font-medium">{valuesOf(r)}</span>
          <Found r={r} />
          <span className="text-small">{r.template ?? "نص"} · {r.batch}</span>
          <span className="text-small text-ink-muted">{dateTime(r.approved_at)}</span>
        </>
      )} />
  );
}
