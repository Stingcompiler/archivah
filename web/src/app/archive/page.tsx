"use client";

import { type ReactNode, Suspense, useEffect, useRef, useState } from "react";
import { AddUnsorted } from "@/components/AddUnsorted";
import { AppShell } from "@/components/AppShell";
import { RecordList, valuesOf } from "@/components/RecordList";
import { Banner, Button, ButtonLink, Card, DataTable, EmptyState, FilterChips, Input, More, PageTitle, Problem, Select, Skeleton } from "@/components/ui";
import { WhoseFile } from "@/components/WhoseFile";
import type { Template } from "@/lib/batches";
import { useArrived, useParam, useSession } from "@/lib/hooks";
import { usePages, useRemote } from "@/lib/remote";
import { countItems } from "@/lib/text";
import type { Filing, FoundRecord, Subject } from "@/lib/types";

/** What was approved a moment ago may still be on its way. The list is asked for again once the server has it,
 *  also when that happened just after this screen asked. */
function useArrival(reload: () => Promise<void>) {
  const arrived = useArrived();
  const asked = useRef(Date.now());
  useEffect(() => {
    if (!arrived || arrived < asked.current) return;
    asked.current = Date.now();
    void reload();
  }, [arrived, reload]);
}

/** The field keeps its own text: in WebKit, a word put in just as the screen appeared was wiped by a redraw. */
function Search({ label, onSearch, children }: { label: string; onSearch: (q: string) => void; children?: ReactNode }) {
  return (
    <form className="flex flex-col gap-3 md:flex-row md:items-end"
      onSubmit={(e) => { e.preventDefault(); onSearch(String(new FormData(e.currentTarget).get("q")).trim()); }}>
      <Input label={label} type="search" name="q" onChange={(e) => { if (!e.target.value) onSearch(""); }} />
      {children}
      <Button type="submit" kind="secondary">بحث</Button>
    </form>
  );
}

/** One file for each person, by name. */
function Files() {
  const [q, setQ] = useState("");
  const page = usePages<Subject>(`/subjects?${new URLSearchParams(q && { q })}`, "subjects");
  useArrival(page.reload);
  const number = (s: Subject) => s.numbers[0] && <>{s.numbers[0].label}: <bdi dir="ltr">{s.numbers[0].value}</bdi></>;
  return (
    <>
      <Search label="بحث باسم صاحب الملف أو رقمه" onSearch={setQ} />
      <Problem>{page.error}</Problem>
      {!page.rows ? page.busy && <Skeleton /> : !page.rows.length ? (
        <EmptyState>{q ? "لا ملف بهذا البحث." : "لا ملفات بعد. حين تعتمد مستنداً فيه اسم صاحبه، يُفتح له ملف هنا، وتجتمع فيه مستنداته التالية."}</EmptyState>
      ) : (
        <DataTable label="الملفات" rows={page.rows} id={(s) => s.id} href={(s) => `/archive/file/?id=${s.id}`}
          heads={["صاحب الملف", "رقمه", "فيه", "المستندات"]}
          cells={(s) => [s.name, number(s) ?? "", s.types.join("، "), s.documents]}
          card={(s) => (
            <>
              <span className="break-words font-medium">{s.name}</span>
              {number(s) && <span className="text-small">{number(s)}</span>}
              <span className="text-small text-ink-muted">{s.types.join("، ")} · المستندات: {s.documents}</span>
            </>
          )} />
      )}
      <More next={page.next} busy={page.loadingMore} onMore={() => void page.loadMore()} />
    </>
  );
}

/** Approved, and the platform is not sure whose they are. */
function WaitingList({ can_write, onDone }: { can_write: boolean; onDone: () => void }) {
  const page = usePages<FoundRecord & Filing>("/waiting", "records");
  useArrival(page.reload);
  return (
    <>
      <p>مستندات معتمدة لم تتأكد المنصة من صاحبها. تشابه الاسم وحده لا يكفي، فالقرار لك.</p>
      <Problem>{page.error}</Problem>
      {!page.rows ? page.busy && <Skeleton /> : !page.rows.length && <EmptyState>كل مستند معتمد في ملف صاحبه.</EmptyState>}
      {page.rows?.map((r) => (
        <Card key={r.document_id} title={r.template ?? "نص"} action={<ButtonLink kind="text" href={`/documents/review/?id=${r.document_id}`}>افتح المستند</ButtonLink>}>
          <p className="break-words">{valuesOf(r)}</p>
          <WhoseFile document_id={r.document_id} filing={r} can_write={can_write} onDone={() => { void page.reload(); onDone(); }} />
        </Card>
      ))}
      <More next={page.next} busy={page.loadingMore} onMore={() => void page.loadMore()} />
    </>
  );
}

/** Approved records, by any word in them or in the text of the paper. */
function Records() {
  const [q, setQ] = useState("");
  const [template, setTemplate] = useState("");
  const templates = useRemote<{ templates: Template[] }>("/templates", true).data?.templates ?? [];
  const page = usePages<FoundRecord>(`/records?${new URLSearchParams({ ...(q && { q }), ...(template && { template_id: template }) })}`, "records");
  useArrival(page.reload);
  return (
    <>
      <Search label="بحث بأي كلمة أو رقم في السجل أو في نص المستند" onSearch={setQ}>
        {templates.length > 1 && (
          <Select label="النوع" value={template} onChange={(e) => setTemplate(e.target.value)}>
            <option value="">كل الأنواع</option>{templates.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
          </Select>)}
      </Search>
      <Problem>{page.error}</Problem>
      {!page.rows ? page.busy && <Skeleton /> : !page.rows.length
        ? <EmptyState>{q || template ? "لا سجل معتمد بهذا البحث." : "لا سجلات معتمدة بعد. ما تعتمده يظهر هنا."}</EmptyState>
        : <RecordList label="السجلات" rows={page.rows} />}
      <More next={page.next} busy={page.loadingMore} onMore={() => void page.loadMore()} />
    </>
  );
}

const LISTS = ["files", "waiting", "records"] as const;

function Archive() {
  const session = useSession();
  const asked = useParam("list");
  const counts = useRemote<{ waiting: number; to_review: number }>(session?.tenant.kind === "organisation" ? "/subjects" : null);
  useArrival(counts.reload);
  const now = counts.data;
  if (!session) return null;
  const files = session.tenant.kind === "organisation"; // one person's own papers are all theirs
  const list = files ? LISTS.find((l) => l === asked) ?? "files" : "records";
  return (
    <>
      <PageTitle>أرشيف المستندات</PageTitle>
      {session.can_write && <AddUnsorted />}
      {Boolean(now?.to_review) && (
        <Banner action={<ButtonLink kind="secondary" href="/documents/">إلى المراجعة</ButtonLink>}>
          {countItems(now!.to_review)} بانتظار المراجعة. لا يدخل الأرشيف مستند قبل اعتماده.</Banner>)}
      {files && ( // not the router: it may fetch this same page again first, and on a weak network the button seems dead
        <FilterChips label="عرض الأرشيف" value={list}
          onChange={(l) => history.replaceState(null, "", l === "files" ? "/archive/" : `/archive/?list=${l}`)}
          options={[{ value: "files", label: "ملفات الأشخاص" }, { value: "waiting", label: "بلا ملف", count: now?.waiting },
                    { value: "records", label: "كل السجلات" }]} />)}
      {list === "files" ? <Files /> : list === "waiting"
        ? <WaitingList can_write={session.can_write} onDone={() => void counts.reload()} /> : <Records />}
    </>
  );
}

export default function Page() {
  return <Suspense><AppShell><Archive /></AppShell></Suspense>;
}
