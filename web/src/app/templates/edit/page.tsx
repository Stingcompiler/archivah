"use client";

import { ArrowDown, ArrowUp } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";
import type { Ready } from "@/app/templates/page";
import { AppShell } from "@/components/AppShell";
import { StoredPicture, useObjectUrl } from "@/components/Picture";
import { Button, Card, Checkbox, Confirm, EmptyState, FileButton, Input, PageTitle, Problem, Select, Skeleton } from "@/components/ui";
import { has } from "@/lib/access";
import { api } from "@/lib/api";
import type { Template } from "@/lib/batches";
import { uploadNow } from "@/lib/captures";
import type { Rules, TemplateField } from "@/lib/fields";
import { useParam, useSession } from "@/lib/hooks";
import { fieldTypes } from "@/lib/labels";
import { useAction, useRemote } from "@/lib/remote";
import { shrink } from "@/lib/shrink";

const comma = (text: string) => text.split(/[،,\n]/).map((w) => w.trim()).filter(Boolean);

function FieldEditor({ field, first, last, items, onChange, onMove, onRemove }: {
  field: TemplateField; first: boolean; last: boolean; items: TemplateField[]; onChange: (f: TemplateField) => void;
  onMove: (by: number) => void; onRemove: () => void }) {
  const [words, setWords] = useState(field.words.join("، "));
  const [options, setOptions] = useState(field.rules.options?.join("، ") ?? "");
  const session = useSession();
  const invoices = Boolean(session && has(session, "invoices"));
  const rule = (more: Rules) => {
    const rules = { ...field.rules, ...more };
    for (const key of Object.keys(rules) as (keyof Rules)[]) if (rules[key] === undefined || rules[key] === "" || rules[key] === false) delete rules[key];
    onChange({ ...field, rules });
  };
  return (
    <li className="flex flex-col gap-3 rounded-lg border border-line bg-surface p-4">
      <div className="grid items-start gap-3 md:grid-cols-2">
        <Input label="اسم الحقل" required maxLength={80} value={field.label} onChange={(e) => onChange({ ...field, label: e.target.value })} />
        <Select label="نوعه" value={field.type} onChange={(e) => {
          setOptions("");
          onChange({ ...field, type: e.target.value as TemplateField["type"], rules: field.rules.required ? { required: true } : {} });
        }}>
          {Object.entries(fieldTypes).filter(([t]) => t !== "items" || invoices || field.type === "items").map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </Select>
        <Input label="كلمات تسبقه في الورقة" value={words} hint="افصل بينها بفاصلة. مثل: الاسم، اسم الطالب"
          onChange={(e) => { setWords(e.target.value); onChange({ ...field, words: comma(e.target.value).slice(0, 12) }); }} />
        {field.type === "choice" && (
          <Input label="القيم المسموحة" required value={options} hint="افصل بينها بفاصلة."
            onChange={(e) => { setOptions(e.target.value); rule({ options: comma(e.target.value) }); }} />)}
        {field.type === "number" && (
          <>
            <Input label="عدد الخانات" type="number" inputMode="numeric" min={1} max={30} value={field.rules.digits ?? ""}
              onChange={(e) => rule({ digits: e.target.value ? Number(e.target.value) : undefined })} hint="لأرقام ثابتة الطول. اتركه فارغاً إن تغيّر." />
            <Input label="أقل قيمة" dir="ltr" inputMode="decimal" value={field.rules.min ?? ""} onChange={(e) => rule({ min: e.target.value })} />
            <Input label="أكبر قيمة" dir="ltr" inputMode="decimal" value={field.rules.max ?? ""} onChange={(e) => rule({ max: e.target.value })} />
            {items.length > 0 && (
              <Select label="يساوي مجموع" value={field.rules.sum_of ?? ""} onChange={(e) => rule({ sum_of: e.target.value })}>
                <option value="">لا شيء</option>{items.map((i) => <option key={i.key} value={i.key}>{i.label}</option>)}
              </Select>)}
          </>
        )}
      </div>
      <Checkbox checked={field.rules.required ?? false} onChange={(e) => rule({ required: e.target.checked })}>لا يكون فارغاً</Checkbox>
      <div className="flex flex-wrap gap-2">
        <Button kind="secondary" disabled={first} aria-label={`ارفع ${field.label}`} onClick={() => onMove(-1)}><ArrowUp size={20} aria-hidden /></Button>
        <Button kind="secondary" disabled={last} aria-label={`أنزل ${field.label}`} onClick={() => onMove(1)}><ArrowDown size={20} aria-hidden /></Button>
        <Button kind="danger" onClick={onRemove}>احذف الحقل</Button>
      </div>
    </li>
  );
}

function Editor({ from, ready }: { from?: Template; ready?: Ready }) {
  const router = useRouter();
  const start = from ?? ready;
  const [name, setName] = useState(start?.name ?? "");
  const [fields, setFields] = useState<TemplateField[]>(start?.fields ?? []);
  const [sample, setSample] = useState<{ capture_id: string; data?: ArrayBuffer }>();
  const [closing, setClosing] = useState(false);
  const url = useObjectUrl(sample?.data);
  const act = useAction(), upload = useAction();
  const add = () => {
    let n = fields.length + 1;
    while (fields.some((f) => f.key === `field_${n}`)) n++;
    setFields([...fields, { key: `field_${n}`, label: "", words: [], type: "text", rules: {} }]);
  };
  const move = (i: number, by: number) => {
    const next = [...fields];
    [next[i], next[i + by]] = [next[i + by]!, next[i]!];
    setFields(next);
  };
  return (
    <>
      <PageTitle back="/templates/">{from ? "تعديل القالب" : "قالب جديد"}</PageTitle>
      {from && <p className="text-ink-muted">التعديل يسري على المستندات الجديدة. السجلات السابقة تبقى بحقولها.</p>}
      <div className="grid items-start gap-4 lg:grid-cols-2">
        <Card title="نموذج من المستند">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          {url ? <img src={url} alt="نموذج المستند" className="max-w-full rounded-md" />
            : from?.sample_id && !sample ? <StoredPicture file={from.sample_id} alt="نموذج المستند" />
            : <p>{sample ? "رُفع النموذج." : "أضف صورة ورقة من هذا النوع، ثم سمِّ حقولها بجانبها."}</p>}
          <FileButton accept="image/*" disabled={upload.busy} onFiles={([f]) => void upload.run(async () => {
            const small = await shrink(f!);
            const { capture_id } = await uploadNow(small, "document");
            setSample({ capture_id, data: await small.arrayBuffer() });
          })}>{upload.busy ? "جارٍ الرفع" : "صورة النموذج"}</FileButton>
          <Problem>{upload.error}</Problem>
        </Card>
        <form className="flex min-w-0 flex-col gap-4" onSubmit={(e) => {
          e.preventDefault();
          void act.run(async () => {
            const body = { name, ready: from?.ready ?? ready?.key ?? "", ...(sample && { capture_id: sample.capture_id }),
                           fields: fields.map((f) => ({ ...f, words: f.words.length ? f.words : [f.label] })) };
            await api(from ? `/templates/${from.id}` : "/templates", { method: "POST", body });
            router.push("/templates/");
          });
        }}>
          <Input label="اسم القالب" required maxLength={120} value={name} onChange={(e) => setName(e.target.value)} />
          <ol className="flex flex-col gap-3">
            {fields.map((f, i) => (
              <FieldEditor key={f.key} field={f} first={i === 0} last={i === fields.length - 1}
                items={fields.filter((x) => x.type === "items")} onMove={(by) => move(i, by)} onRemove={() => setFields(fields.filter((x) => x !== f))}
                onChange={(next) => setFields(fields.map((x) => (x === f ? next : x)))} />
            ))}
          </ol>
          <Button kind="secondary" disabled={fields.length >= 60} onClick={add}>أضف حقلاً</Button>
          <Problem>{act.error}</Problem>
          <div className="flex flex-col gap-2 md:flex-row">
            <Button type="submit" busy={act.busy} disabled={!fields.length}>حفظ القالب</Button>
            {from && <Button kind="danger" onClick={() => setClosing(true)}>أوقف القالب</Button>}
          </div>
        </form>
      </div>
      {closing && from && (
        <Confirm title="إيقاف القالب" action="إيقاف" danger busy={act.busy} error={act.error} onClose={() => setClosing(false)}
          onYes={() => void act.run(async () => { await api(`/templates/${from.id}/close`, { method: "POST" }); router.push("/templates/"); })}>
          <p>لا تُنشأ به دفعات جديدة. الدفعات والسجلات السابقة تبقى كما هي.</p>
        </Confirm>
      )}
    </>
  );
}

function Edit() {
  const id = useParam("id"), ready = useParam("ready");
  const admin = useSession()?.role === "admin";
  const { data, error } = useRemote<{ templates: Template[]; ready: Ready[] }>("/templates");
  if (!admin) return <EmptyState>القوالب لمدير المؤسسة.</EmptyState>;
  if (!data) return error ? <Problem>{error}</Problem> : <Skeleton />;
  const from = data.templates.find((t) => t.id === id);
  if (id && !from) return <EmptyState>هذا القالب غير موجود.</EmptyState>;
  return <Editor key={id || ready} from={from} ready={data.ready.find((t) => t.key === ready)} />;
}

export default function Page() {
  return <AppShell><Edit /></AppShell>;
}
