"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Entrance } from "@/components/Entrance";
import { Button, Input, Problem } from "@/components/ui";
import { homeOf } from "@/lib/access";
import { api } from "@/lib/api";
import { signIn } from "@/lib/session";
import { useAction } from "@/lib/remote";

/** One person's own account. The server refuses until the owner opens it (gate G3). */
export default function SignUp() {
  const router = useRouter();
  const [form, setForm] = useState({ name: "", phone: "", password: "" });
  const { busy, error, run } = useAction();
  const field = (name: keyof typeof form) => ({ value: form[name], required: true,
    onChange: (e: { target: { value: string } }) => setForm({ ...form, [name]: e.target.value }) });
  return (
    <Entrance>
      <form className="flex flex-col gap-4" onSubmit={(e) => {
        e.preventDefault();
        void run(async () => {
          const { login } = await api<{ login: string }>("/public/signup", { method: "POST", body: form });
          router.replace(homeOf(await signIn(login, form.password)));
        });
      }}>
        <h2 className="text-title font-bold">حساب جديد للأفراد</h2>
        <Input label="الاسم" maxLength={200} autoComplete="name" {...field("name")} />
        <Input label="رقم الهاتف" type="tel" dir="ltr" autoComplete="tel" hint="تدخل به إلى التطبيق." {...field("phone")} />
        <Input label="كلمة المرور" type="password" dir="ltr" minLength={10} autoComplete="new-password" hint="10 أحرف على الأقل." {...field("password")} />
        <Problem>{error}</Problem>
        <Button type="submit" busy={busy} full>إنشاء الحساب</Button>
        <Link href="/login/" className="flex min-h-touch items-center justify-center font-medium text-link">لي حساب</Link>
      </form>
    </Entrance>
  );
}
