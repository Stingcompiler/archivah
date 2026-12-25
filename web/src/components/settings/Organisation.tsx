"use client";

import { useEffect, useState } from "react";
import { has } from "@/lib/access";
import { api } from "@/lib/api";
import { useSession } from "@/lib/hooks";
import { type Remote, useAction, useRemote } from "@/lib/remote";
import { CopyText } from "../CopyText";
import { Button, Card, Checkbox, Input, Problem, Skeleton, Textarea } from "../ui";

export interface Options {
  name: string; auto_confirm: boolean; match_window_days: number; unclaimed_after_days: number; external_processing: boolean;
  lease_hours: number; page_slug: string | null; page_open: boolean; page_note: string; setup_done: boolean;
}

/** One form over the organisation's settings. It sends only what its fields hold. */
export function useOptions(names: (keyof Options)[]) {
  const remote: Remote<Options> = useRemote<Options>("/settings");
  const [form, setForm] = useState<Options>();
  const [saved, setSaved] = useState(false);
  const act = useAction();
  useEffect(() => { if (remote.data) setForm((now) => now ?? remote.data); }, [remote.data]);
  const set = (more: Partial<Options>) => { setForm((now) => now && { ...now, ...more }); setSaved(false); };
  const save = (more: Partial<Options> = {}) => act.run(async () => {
    const body = { ...Object.fromEntries(names.map((n) => [n, form![n]])), ...more };
    setForm(await api<Options>("/settings", { method: "POST", body }));
    setSaved(true);
  });
  return { form, set, save, saved, busy: act.busy, error: act.error ?? remote.error };
}

export const Saved = ({ on }: { on: boolean }) => (on ? <p role="status" className="text-ok">حُفظ.</p> : null);

export function Organisation() {
  const session = useSession();
  const { form, set, save, saved, busy, error } = useOptions(
    ["name", "auto_confirm", "match_window_days", "unclaimed_after_days", "external_processing", "lease_hours"]);
  if (!form || !session) return error ? <Problem>{error}</Problem> : <Skeleton />;
  const number = (name: "match_window_days" | "unclaimed_after_days" | "lease_hours", max: number, min = 0) => ({
    type: "number", inputMode: "numeric" as const, min, max, value: form[name],
    onChange: (e: { target: { value: string } }) => set({ [name]: Math.min(max, Math.max(min, Number(e.target.value))) }) });
  return (
    <form className="flex flex-col gap-4" onSubmit={(e) => { e.preventDefault(); void save(); }}>
      <Card title="المؤسسة"><Input label="اسم المؤسسة" required maxLength={200} value={form.name} onChange={(e) => set({ name: e.target.value })} /></Card>
      {has(session, "payments") && (
        <Card title="مطابقة المدفوعات">
          <Checkbox checked={form.auto_confirm} onChange={(e) => set({ auto_confirm: e.target.checked })}>اعتمد تلقائياً كل مطالبة يطابق رقمها ومبلغها حركة واحدة</Checkbox>
          <p className="text-small text-ink-muted">اتركه مغلقاً حتى تراجع نتائج شهر كامل من كشوفكم. بدونه تنتظر المطالبات المطابقة ضغطة منك.</p>
          <div className="grid gap-4 md:grid-cols-2">
            <Input label="أيام البحث حول تاريخ السداد" {...number("match_window_days", 30)} hint="لاقتراح حركة حين لا يوجد رقم العملية في الكشف." />
            <Input label="أيام قبل عدّ التحويل بلا مطالبة" {...number("unclaimed_after_days", 365)} />
          </div>
        </Card>
      )}
      {has(session, "documents") && (
        <Card title="المستندات">
          <Input label="ساعات حجز السجل للمراجع" {...number("lease_hours", 336, 1)} hint="السجل المحجوز لا يراجعه غيره حتى تنتهي هذه المدة. زدها للعمل بلا اتصال." />
        </Card>
      )}
      <Card title="قراءة الصور">
        <Checkbox checked={form.external_processing} onChange={(e) => set({ external_processing: e.target.checked })}>أسمح بإرسال الصور إلى خدمة قراءة خارج خوادم أرشيفه</Checkbox>
        <p className="text-small text-ink-muted">إن تركته مغلقاً تُقرأ الصور داخل خوادمنا فقط.</p>
      </Card>
      <Problem>{error}</Problem>
      <div className="flex flex-col gap-2 md:flex-row md:items-center"><Button type="submit" busy={busy}>حفظ</Button><Saved on={saved} /></div>
    </form>
  );
}

export function PayerPage() {
  const { form, set, save, saved, busy, error } = useOptions(["page_slug", "page_open", "page_note"]);
  if (!form) return error ? <Problem>{error}</Problem> : <Skeleton />;
  const live = saved && form.page_open && form.page_slug;
  return (
    <form className="flex flex-col gap-4" onSubmit={(e) => { e.preventDefault(); void save({ page_slug: form.page_slug || null }); }}>
      <Card title="صفحة الدافع">
        <p>صفحة يُدخل فيها الدافع سداده بنفسه، بلا حساب. يكتب رقمه المسجل عندكم، ثم بيانات التحويل.</p>
        <Input label="عنوان الصفحة" dir="ltr" autoCapitalize="none" maxLength={60} pattern="[a-z0-9][a-z0-9\-]{2,58}[a-z0-9]" value={form.page_slug ?? ""}
          onChange={(e) => set({ page_slug: e.target.value.toLowerCase().trim() })} hint="حروف إنجليزية صغيرة وأرقام وشرطة، مثل: my-college" />
        <Textarea label="تعليمات تظهر للدافع (اختيارية)" rows={3} maxLength={500} value={form.page_note} onChange={(e) => set({ page_note: e.target.value })} />
        <Checkbox checked={form.page_open} onChange={(e) => set({ page_open: e.target.checked })}>الصفحة مفتوحة للدافعين</Checkbox>
        <Problem>{error}</Problem>
        <div className="flex flex-col gap-2 md:flex-row md:items-center"><Button type="submit" busy={busy}>حفظ</Button><Saved on={saved} /></div>
      </Card>
      {live && <CopyText label="رابط الصفحة" text={`${location.origin}/pay/${form.page_slug}`} hint="أرسله إلى الدافعين أو ضعه في موقعكم." />}
    </form>
  );
}
