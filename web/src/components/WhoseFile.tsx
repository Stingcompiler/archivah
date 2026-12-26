"use client";

import Link from "next/link";
import { useState } from "react";
import { api } from "@/lib/api";
import { useAction } from "@/lib/remote";
import type { Filing, Subject } from "@/lib/types";
import { Button, Input, Problem } from "./ui";

/** Whose document it is. What is sure was filed by itself. The rest is asked here, and a mistake is moved here. */
export function WhoseFile({ document_id, filing, can_write, onDone }:
  { document_id: string; filing: Filing; can_write: boolean; onDone: () => void }) {
  const [moving, setMoving] = useState(false);
  const [name, setName] = useState(filing.name ?? "");
  const [searched, setSearched] = useState<Subject[]>();
  const act = useAction();
  const file = (body: { subject_id?: string; name?: string; none?: boolean }) => void act.run(async () => {
    await api(`/documents/${document_id}/file`, { method: "POST", body });
    setMoving(false);
    onDone();
  });
  if (filing.state !== "waiting" && !moving)
    return (
      <div className="flex flex-wrap items-center justify-between gap-3">
        {filing.subject ? <p>في ملف <Link className="font-semibold text-link underline" href={`/archive/file/?id=${filing.subject.id}`}>{filing.subject.name}</Link></p>
          : <p>لا يخص شخصاً بعينه.</p>}
        {can_write && <Button kind="text" onClick={() => setMoving(true)}>{filing.subject ? "انقله إلى ملف آخر" : "ضعه في ملف"}</Button>}
      </div>
    );
  if (!can_write) return <p>بانتظار من يحدد صاحبه.</p>;
  const found = filing.state === "waiting" ? filing.found ?? [] : [];
  return (
    <div className="flex flex-col gap-3">
      {found.length > 0 && <p>قد يكون لأحد هؤلاء. تأكد من الصورة ثم اختر:</p>}
      {found.map((f) => (
        <Button key={f.id} kind="secondary" disabled={act.busy} onClick={() => file({ subject_id: f.id })}>
          <span className="min-w-0 break-words">{f.name}، يطابق {f.by}</span></Button>))}
      <Input label="اسم صاحب المستند" maxLength={200} value={name} onChange={(e) => { setName(e.target.value); setSearched(undefined); }} />
      {searched?.map((s) => (
        <Button key={s.id} kind="secondary" disabled={act.busy} onClick={() => file({ subject_id: s.id })}>
          <span className="min-w-0 break-words">{s.name}{s.numbers[0] && <>، {s.numbers[0].label} <bdi dir="ltr">{s.numbers[0].value}</bdi></>}</span></Button>))}
      {searched && !searched.length && <p role="status">لا ملف بهذا الاسم.</p>}
      <div className="flex flex-col gap-2 md:flex-row md:flex-wrap">
        <Button kind="secondary" disabled={act.busy || !name.trim()} onClick={() => void act.run(async () => {
          setSearched((await api<{ subjects: Subject[] }>(`/subjects?q=${encodeURIComponent(name.trim())}`)).subjects.slice(0, 8)); })}>ابحث في الملفات</Button>
        <Button kind="secondary" disabled={act.busy || !name.trim()} onClick={() => file({ name: name.trim() })}>افتح ملفاً جديداً بهذا الاسم</Button>
        {filing.state !== "none" && <Button kind="text" disabled={act.busy} onClick={() => file({ none: true })}>لا يخص شخصاً</Button>}
        {moving && <Button kind="text" onClick={() => setMoving(false)}>رجوع</Button>}
      </div>
      <Problem>{act.error}</Problem>
    </div>
  );
}
