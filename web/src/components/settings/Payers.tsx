"use client";

import { useState } from "react";
import { api } from "@/lib/api";
import { uploadNow } from "@/lib/captures";
import { latinDigits } from "@/lib/money";
import { useAction, usePages } from "@/lib/remote";
import type { Payer } from "@/lib/types";
import { Button, Card, DataTable, EmptyState, FileButton, Input, More, Problem, Skeleton } from "../ui";

interface Saved { added: number; updated: number; skipped_lines?: number[] }

export function ImportPayers({ onDone }: { onDone: (saved: Saved) => void }) {
  const { busy, error, run } = useAction();
  const [saved, setSaved] = useState<Saved>();
  return (
    <div className="flex flex-col gap-3 md:items-start">
      <p>ملف Excel أو CSV، في أول صف منه عناوين الأعمدة: الرقم، الاسم، الهاتف. الهاتف اختياري. إعادة الرفع تحدّث الأسماء ولا تكررها.</p>
      <FileButton accept=".xlsx,.csv,text/csv" disabled={busy} onFiles={([file]) => void run(async () => {
        const { file_id } = await uploadNow(file!, "table");
        const answer = await api<Saved>("/payers/import", { method: "POST", body: { file_id } });
        setSaved(answer);
        onDone(answer);
      })}>{busy ? "جارٍ الرفع" : "رفع القائمة"}</FileButton>
      <Problem>{error}</Problem>
      {saved && (
        <p role="status" className="text-ok">أُضيف {saved.added} وحُدّث {saved.updated}.
          {Boolean(saved.skipped_lines?.length) && <span className="text-warn"> صفوف ناقصة لم تُضف: {saved.skipped_lines!.join("، ")}.</span>}
        </p>
      )}
    </div>
  );
}

export function Payers() {
  const [typed, setTyped] = useState("");
  const [q, setQ] = useState("");
  const page = usePages<Payer>(`/payers?${new URLSearchParams({ q })}`, "payers");
  const [one, setOne] = useState({ external_id: "", name: "", phone: "" });
  const add = useAction();
  const total = (page.data as { total?: number } | undefined)?.total;
  const field = (name: keyof typeof one) => ({ value: one[name], onChange: (e: { target: { value: string } }) => setOne({ ...one, [name]: e.target.value }) });
  return (
    <>
      <Card title="رفع قائمة الدافعين"><ImportPayers onDone={() => void page.reload()} /></Card>
      <Card title="إضافة دافع أو تعديله">
        <form className="grid items-start gap-4 md:grid-cols-3" onSubmit={(e) => {
          e.preventDefault();
          void add.run(async () => {
            await api("/payers", { method: "POST", body: { payers: [{ ...one, external_id: latinDigits(one.external_id).trim() }] } });
            setOne({ external_id: "", name: "", phone: "" });
            await page.reload();
          });
        }}>
          <Input label="الرقم" required maxLength={80} dir="ltr" {...field("external_id")} />
          <Input label="الاسم" required maxLength={200} {...field("name")} />
          <Input label="الهاتف (اختياري)" maxLength={30} dir="ltr" inputMode="tel" {...field("phone")} />
          <div className="flex flex-col gap-2 md:col-span-3 md:items-start"><Problem>{add.error}</Problem>
            <Button type="submit" kind="secondary" busy={add.busy}>حفظ</Button></div>
        </form>
      </Card>
      <Card title={total === undefined ? "الدافعون" : `الدافعون (${total.toLocaleString("en-US")})`}>
        <form className="flex flex-col gap-3 md:flex-row md:items-end" onSubmit={(e) => { e.preventDefault(); setQ(typed.trim()); }}>
          <Input label="بحث بالاسم أو الرقم" type="search" value={typed} onChange={(e) => { setTyped(e.target.value); if (!e.target.value) setQ(""); }} />
          <Button type="submit" kind="secondary">بحث</Button>
        </form>
        <Problem>{page.error}</Problem>
        {!page.rows ? page.busy && <Skeleton rows={1} /> : !page.rows.length ? <EmptyState>{q ? "لا نتيجة." : "القائمة فارغة."}</EmptyState> : (
          <DataTable label="الدافعون" rows={page.rows} id={(p) => p.id} heads={["الرقم", "الاسم", "الهاتف"]}
            cells={(p) => [<bdi key="i" dir="ltr">{p.external_id}</bdi>, p.name, <bdi key="p" dir="ltr">{p.phone}</bdi>]}
            card={(p) => <><span className="font-medium">{p.name}</span><span className="text-small text-ink-muted"><bdi dir="ltr">{p.external_id}</bdi>{p.phone && <> · <bdi dir="ltr">{p.phone}</bdi></>}</span></>} />
        )}
        <More next={page.next} busy={page.loadingMore} onMore={() => void page.loadMore()} />
      </Card>
    </>
  );
}
