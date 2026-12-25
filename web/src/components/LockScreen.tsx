"use client";

import Link from "next/link";
import { type FormEvent, useEffect, useRef, useState } from "react";
import type { SessionInfo } from "@/lib/db";
import { type Answer, DIALOG_SHOWN, unlock } from "@/lib/lock";
import { Entrance } from "./Entrance";
import { Button, Input, Problem } from "./ui";

/** Asks for the code, and says how long to wait after too many wrong ones. */
export function useCode(send: (code: string) => Promise<Answer>) {
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const [until, setUntil] = useState(0);
  const [now, setNow] = useState(0);
  useEffect(() => {
    if (!until) return;
    const timer = setInterval(() => { setNow(Date.now()); if (Date.now() >= until) setUntil(0); }, 500);
    return () => clearInterval(timer);
  }, [until]);
  async function submit(e: FormEvent) {
    e.preventDefault();
    if (busy || until) return;
    if (!code) return setError("اكتب الرمز.");
    setBusy(true);
    try {
      const answer = await send(code);
      if (!answer.ok) {
        setError("الرمز غير صحيح.");
        setNow(Date.now());
        setUntil(answer.wait && Date.now() + answer.wait);
      }
    } catch {
      setError("تعذّر فحص الرمز على هذا الجهاز. أعد المحاولة.");
    }
    setCode("");
    setBusy(false);
  }
  const left = Math.max(0, Math.ceil((until - now) / 1000));
  return { submit, busy, waiting: until > 0, parts: (
    <>
      <Input label="رمز القفل" type="password" inputMode="numeric" autoComplete="off" dir="ltr" autoFocus maxLength={8}
        value={code} onChange={(e) => { setCode(e.target.value); setError(undefined); }} />
      <Problem>{until ? "محاولات كثيرة خاطئة." : error}</Problem>
      {until > 0 && <p>يمكنك المحاولة بعد <bdi>{Math.floor(left / 60)}:{String(left % 60).padStart(2, "0")}</bdi>.</p>}
    </>) };
}

/** Over everything, open dialogs too: a modal one is the only thing that can be. What is under it stays as it was. */
export function LockScreen({ session }: { session: SessionInfo }) {
  const ref = useRef<HTMLDialogElement>(null);
  const [before] = useState(() => document.activeElement); // where the writing goes on after opening
  const show = () => { if (ref.current && !ref.current.open) ref.current.showModal(); };
  useEffect(() => {
    const raise = () => { ref.current?.close(); show(); };
    show();
    addEventListener(DIALOG_SHOWN, raise);
    return () => {
      removeEventListener(DIALOG_SHOWN, raise);
      if (before instanceof HTMLElement) before.focus();
    };
  }, [before]);
  const { submit, busy, waiting, parts } = useCode(unlock);
  return (
    <dialog ref={ref} aria-label="التطبيق مقفل" onCancel={(e) => e.preventDefault()} onClose={show}
      className="m-0 h-full max-h-full w-full max-w-full bg-ground text-ink">
      <Entrance>
        <form className="flex flex-col gap-4" noValidate onSubmit={submit}>
          <h2 className="text-heading font-bold">التطبيق مقفل</h2>
          <p>{session.user.name} · {session.tenant.name}</p>
          {parts}
          <Button type="submit" busy={busy} disabled={waiting} full>فتح</Button>
        </form>
        <p className="text-small text-ink-muted">
          نسيت الرمز؟ <Link href="/login/" className="inline-flex min-h-touch items-center font-semibold text-link underline">سجّل الدخول بكلمة المرور</Link>.
          {" "}يحتاج ذلك اتصالاً، ويلغي الرمز، ولا يحذف ما لم يُرفع.
        </p>
      </Entrance>
    </dialog>
  );
}
