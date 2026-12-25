"use client";

import { useEffect, useRef, useState } from "react";
import { AppShell } from "@/components/AppShell";
import { Button, DataTable, EmptyState, Input, More, PageTitle, Problem, Select, Skeleton } from "@/components/ui";
import type { Template } from "@/lib/batches";
import { useOutbox } from "@/lib/hooks";
import { usePages, useRemote } from "@/lib/remote";
import { dateTime } from "@/lib/text";

interface Found { document_id: string; number: number; batch: string; template: string | null; external_ref: string; approved_at: string;
                  values: { label: string; value: string }[] }

/** Approved records, by any word in them. */
function Archive() {
  const [typed, setTyped] = useState("");
  const [q, setQ] = useState("");
  const [template, setTemplate] = useState("");
  const templates = useRemote<{ templates: Template[] }>("/templates", true).data?.templates ?? [];
  const page = usePages<Found>(`/records?${new URLSearchParams({ ...(q && { q }), ...(template && { template_id: template }) })}`, "records");
  // What was approved a moment ago may still be on its way. It is looked for again once it has arrived.
  const waiting = useOutbox()?.length;
  const before = useRef(waiting);
  const { reload } = page;
  useEffect(() => {
    if (waiting === 0 && before.current) void reload();
    before.current = waiting;
  }, [waiting, reload]);
  const values = (r: Found) => r.values.filter((v) => v.value).map((v) => `${v.label}: ${v.value}`).join(" · ");
  return (
    <>
      <PageTitle>أرشيف المستندات</PageTitle>
      <form className="flex flex-col gap-3 md:flex-row md:items-end" onSubmit={(e) => { e.preventDefault(); setQ(typed.trim()); }}>
        <Input label="بحث بأي كلمة أو رقم في السجل" type="search" value={typed} onChange={(e) => { setTyped(e.target.value); if (!e.target.value) setQ(""); }} />
        {templates.length > 1 && (
          <Select label="النوع" value={template} onChange={(e) => setTemplate(e.target.value)}>
            <option value="">كل الأنواع</option>{templates.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
          </Select>)}
        <Button type="submit" kind="secondary">بحث</Button>
      </form>
      <Problem>{page.error}</Problem>
      {!page.rows ? page.busy && <Skeleton /> : !page.rows.length ? (
        <EmptyState>{q || template ? "لا سجل معتمد بهذا البحث." : "لا سجلات معتمدة بعد. ما تعتمده يظهر هنا."}</EmptyState>
      ) : (
        <DataTable label="السجلات" rows={page.rows} id={(r) => r.document_id} href={(r) => `/documents/review/?id=${r.document_id}`}
          heads={["السجل", "النوع", "الدفعة", "رقمه في نظامكم", "اعتُمد"]}
          cells={(r) => [values(r) || `مستند رقم ${r.number}`, r.template ?? "نص", r.batch, <bdi key="x" dir="ltr">{r.external_ref}</bdi>, dateTime(r.approved_at)]}
          card={(r) => (
            <>
              <span className="break-words font-medium">{values(r) || `مستند رقم ${r.number}`}</span>
              <span className="text-small">{r.template ?? "نص"} · {r.batch}</span>
              <span className="text-small text-ink-muted">{dateTime(r.approved_at)}</span>
            </>
          )} />
      )}
      <More next={page.next} busy={page.loadingMore} onMore={() => void page.loadMore()} />
    </>
  );
}

export default function Page() {
  return <AppShell><Archive /></AppShell>;
}
