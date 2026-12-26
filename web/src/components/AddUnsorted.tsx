"use client";

import { Camera } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { reasonOf } from "@/lib/api";
import { addFiles, inbox } from "@/lib/batches";
import { DeviceFull } from "@/lib/captures";
import { Button, Card, Checkbox, FileButton, Problem } from "./ui";

/** Papers of any type, in one step. Nobody makes a batch or picks a type first. */
export function AddUnsorted() {
  const router = useRouter();
  const [split, setSplit] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const run = async (work: (batch: string) => Promise<string>) => {
    setBusy(true);
    setError(undefined);
    try {
      router.push(await work(await inbox()));
    } catch (why) {
      setError(why instanceof DeviceFull ? "امتلأت مساحة التطبيق على الجهاز. ارفع المنتظر أولاً."
        : reasonOf(why, "أول إضافة تحتاج اتصالاً. بعدها يمكنك الإضافة بلا اتصال."));
      setBusy(false);
    }
  };
  return (
    <Card title="إضافة مستندات">
      <p>أضف ملفاتك كما هي، ولو كانت من أنواع مختلفة. تقترح المنصة نوع كل مستند، وبعد اعتماده يدخل ملف صاحبه.</p>
      <div className="flex flex-col gap-2 md:flex-row">
        <FileButton kind="primary" accept="image/*,application/pdf,.pdf" multiple disabled={busy}
          onFiles={(files) => void run(async (batch) => { await addFiles(batch, files, split); return `/documents/batch/?id=${batch}`; })}>اختيار ملفات</FileButton>
        <Button kind="secondary" disabled={busy} onClick={() => void run(async (batch) => `/capture/?batch=${batch}`)}>
          <Camera size={20} aria-hidden />تصوير</Button>
      </div>
      <Checkbox checked={split} onChange={(e) => setSplit(e.target.checked)}>كل صفحة في ملف PDF مستند مستقل</Checkbox>
      <Problem>{error}</Problem>
    </Card>
  );
}
