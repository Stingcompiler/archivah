"use client";

/** Every component in all its states, for checking both modes at 360 and 1280 (DESIGN_SYSTEM 12). */
import { useState } from "react";
import { ConflictCard } from "@/components/ConflictCard";
import { Logo } from "@/components/Logo";
import { SyncTag } from "@/components/SyncTag";
import { Banner, Button, Dialog, EmptyState, Input, Skeleton, StatusTag, Textarea } from "@/components/ui";

export default function Preview() {
  const [open, setOpen] = useState(false);
  return (
    <main className="mx-auto flex max-w-content flex-col gap-6 p-gutter">
      <h1 className="text-display font-bold">معاينة المكوّنات</h1>
      <div className="flex flex-wrap items-center gap-4">
        <Logo className="h-10" /><Logo variant="mark" className="h-10" />
        <span className="rounded-md bg-nav p-2"><Logo tone="reversed" className="h-10" /></span>
      </div>
      <div className="flex flex-wrap gap-3">
        {(["primary", "secondary", "danger", "text"] as const).map((kind) => (
          <span key={kind} className="flex gap-2">
            <Button kind={kind}>اعتماد</Button><Button kind={kind} disabled>معطّل</Button><Button kind={kind} busy>جارٍ</Button>
          </span>
        ))}
      </div>
      <Input label="رقم الهاتف" inputMode="numeric" defaultValue="0912345678" dir="ltr" />
      <Input label="الاسم" error="اكتب الاسم أولاً." />
      <Textarea label="النص" defaultValue="من المخزن الثاني" />
      <div className="flex flex-wrap gap-2">
        {(["local", "sending", "synced", "conflict", "rejected"] as const).map((s) => <SyncTag key={s} state={s} />)}
        <StatusTag tone="warn">يحتاج نظرك</StatusTag>
      </div>
      <Banner action={<Button kind="secondary">حدّث الآن</Button>}>تتوفر نسخة أحدث من التطبيق.</Banner>
      <EmptyState action={<Button>ملاحظة جديدة</Button>}>لا ملاحظات بعد.</EmptyState>
      <Skeleton rows={1} />
      <ConflictCard what="عدّل شخص آخر هذه الملاحظة قبل وصول تعديلك." mine="الرف الثالث" server="الرف الرابع" onChoose={() => {}} />
      <Button kind="secondary" onClick={() => setOpen(true)}>افتح مربع الحوار</Button>
      {open && <Dialog title="عنوان" onClose={() => setOpen(false)}><p>نص يشرح الفعل.</p><Button onClick={() => setOpen(false)}>حسناً</Button></Dialog>}
    </main>
  );
}
