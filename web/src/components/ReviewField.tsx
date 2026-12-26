"use client";

import { Plus, Trash2 } from "lucide-react";
import type { DocField } from "@/lib/db";
import { type Item, itemsOf, type TemplateField } from "@/lib/fields";
import { flags, settled } from "@/lib/labels";
import { Button, Input, Select, StatusTag, Textarea } from "./ui";

const LINE: Item = { name: "", qty: "", price: "", total: "" };

/** Invoice lines: what, how many, for how much. */
export function ItemsEditor({ value, disabled, onChange }: { value: string; disabled: boolean; onChange: (value: string) => void }) {
  const rows = itemsOf(value) ?? [];
  const write = (next: Item[]) => onChange(next.length ? JSON.stringify(next) : "");
  return (
    <div className="flex flex-col gap-3">
      <ol className="flex flex-col gap-3">
        {rows.map((row, i) => (
          <li key={i} className="grid grid-cols-3 items-end gap-2 rounded-md bg-surface-subtle p-3">
            <div className="col-span-3"><Input label={`الصنف ${i + 1}`} value={row.name} disabled={disabled}
              onChange={(e) => write(rows.map((r, n) => (n === i ? { ...r, name: e.target.value } : r)))} /></div>
            {([["qty", "الكمية"], ["price", "السعر"], ["total", "الجملة"]] as const).map(([key, label]) => (
              <Input key={key} label={label} dir="ltr" inputMode="decimal" value={row[key]} disabled={disabled}
                onChange={(e) => write(rows.map((r, n) => (n === i ? { ...r, [key]: e.target.value } : r)))} />
            ))}
            {!disabled && <Button kind="text" className="col-span-3" onClick={() => write(rows.filter((_, n) => n !== i))}>
              <Trash2 size={20} aria-hidden />احذف الصنف {i + 1}</Button>}
          </li>
        ))}
      </ol>
      {!disabled && <Button kind="secondary" onClick={() => write([...rows, LINE])}><Plus size={20} aria-hidden />أضف صنفاً</Button>}
    </div>
  );
}

/** One value with its number on the picture, what the engine read, and what the rules say. */
export function ReviewField({ field, number, rules, flag, value, disabled, onFocus, onChange }: {
  field: DocField; number: number; rules?: TemplateField["rules"]; flag: DocField["flag"]; value: string; disabled: boolean;
  onFocus: () => void; onChange: (value: string) => void }) {
  const [tone, text] = flag ? flags[flag] ?? flags.low_score : settled(value, field.read_value);
  const long = field.type === "text" && (field.key.startsWith("page-") || field.read_value.length > 80);
  const props = { label: `${number}. ${field.label}`, value, disabled, onFocus };
  const change = (e: { target: { value: string } }) => onChange(e.target.value);
  const fixed = value !== field.read_value && field.read_value && field.type !== "items";
  return (
    <li className={`flex flex-col gap-2 rounded-lg border bg-surface p-3 ${flag ? "border-control" : "border-line"}`} data-field={field.key}>
      <span className="flex justify-end"><StatusTag tone={tone}>{text}</StatusTag></span>
      {field.type === "items" ? (
        <fieldset onFocus={onFocus}><legend className="pb-2 text-small font-medium">{props.label}</legend>
          <ItemsEditor value={value} disabled={disabled} onChange={onChange} /></fieldset>
      ) : field.type === "choice" && rules?.options ? (
        <Select {...props} onChange={change}>
          <option value="">غير محدد</option>
          {!rules.options.includes(value) && value && <option value={value}>{value} (ليس من القائمة)</option>}
          {rules.options.map((o) => <option key={o} value={o}>{o}</option>)}
        </Select>
      ) : long ? <Textarea {...props} rows={field.key.startsWith("page-") ? 16 : 4} dir="auto" onChange={change} />
        : <Input {...props} onChange={change} autoComplete="off" type={field.type === "date" && (!value || /^\d{4}-\d{2}-\d{2}$/.test(value)) ? "date" : "text"}
            inputMode={field.type === "number" ? "decimal" : undefined} dir={field.type === "text" ? "auto" : "ltr"} />}
      {fixed && !long && <p className="text-small text-ink-muted">المقروء أصلاً: <bdi>{field.read_value}</bdi></p>}
      {field.second_value && field.second_value !== value && !disabled && !long && (
        <Button kind="secondary" onClick={() => onChange(field.second_value)}>خذ القراءة الثانية: <bdi>{field.second_value}</bdi></Button>)}
    </li>
  );
}
