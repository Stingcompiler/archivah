"use client";

import { useRouter } from "next/navigation";
import { type FormEvent, useState } from "react";
import { Logo } from "@/components/Logo";
import { Button, Input } from "@/components/ui";
import { ApiError, Unreachable } from "@/lib/api";
import { OtherAccountsWork, signIn } from "@/lib/session";
import { countItems } from "@/lib/text";

export default function Login() {
  const router = useRouter();
  const [login, setLogin] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const [tenants, setTenants] = useState<{ id: string; name: string }[]>();
  const [tenant, setTenant] = useState<string>();
  const [unsent, setUnsent] = useState(0);

  async function submit(tenantId = tenant, discard = false) {
    if (!login.trim() || !password) return setError("اكتب اسم الدخول وكلمة المرور.");
    setBusy(true);
    setError(undefined);
    setTenant(tenantId);
    try {
      await signIn(login, password, tenantId, discard);
      router.replace("/");
    } catch (why) {
      setBusy(false);
      if (why instanceof OtherAccountsWork) setUnsent(why.count);
      else if (why instanceof ApiError && why.code === "choose_tenant")
        setTenants(why.details.tenants as { id: string; name: string }[]);
      else if (why instanceof ApiError) setError(why.message_ar);
      else if (why instanceof Unreachable) setError("تسجيل الدخول أول مرة يحتاج اتصالاً. تحقق من الشبكة ثم أعد المحاولة.");
      else setError("تعذّر الحفظ على هذا الجهاز. تحقق من المساحة ومن أن التصفح ليس خاصاً.");
    }
  }

  return (
    <main className="mx-auto flex min-h-screen w-full max-w-content flex-col justify-center gap-6 px-gutter py-8 lg:w-1/3">
      <h1><Logo variant="stacked" className="mx-auto h-auto w-1/2 dark-hidden" />
        <Logo variant="stacked" tone="reversed" className="mx-auto h-auto w-1/2 light-hidden" decorative /></h1>
      {unsent > 0 ? (
        <section className="flex flex-col gap-4">
          <p>على هذا الجهاز {countItems(unsent)} لم تُرفع من حساب آخر. سجّل الدخول بالحساب السابق لرفعها، أو احذفها وتابع.</p>
          <Button kind="danger" busy={busy} onClick={() => void submit(tenant, true)}>احذفها وتابع بهذا الحساب</Button>
          <Button kind="secondary" onClick={() => { setUnsent(0); setPassword(""); }}>رجوع</Button>
        </section>
      ) : tenants ? (
        <section className="flex flex-col gap-3">
          <h2 className="text-heading font-bold">اختر المؤسسة</h2>
          {tenants.map((t) => (
            <Button key={t.id} kind="secondary" busy={busy && tenant === t.id} disabled={busy}
              onClick={() => void submit(t.id)}>{t.name}</Button>
          ))}
          {error && <p role="alert" className="text-danger">{error}</p>}
        </section>
      ) : (
        <form className="flex flex-col gap-4" noValidate
          onSubmit={(e: FormEvent) => { e.preventDefault(); void submit(); }}>
          <Input label="البريد الإلكتروني أو رقم الهاتف" value={login} onChange={(e) => setLogin(e.target.value)}
            autoComplete="username" autoCapitalize="none" spellCheck={false} dir="ltr" />
          <Input label="كلمة المرور" type="password" value={password} onChange={(e) => setPassword(e.target.value)}
            autoComplete="current-password" dir="ltr" />
          {error && <p role="alert" className="text-danger">{error}</p>}
          <Button type="submit" busy={busy} full>تسجيل الدخول</Button>
        </form>
      )}
    </main>
  );
}
