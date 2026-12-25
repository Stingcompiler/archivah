"use client";

import { type FormEvent, useState } from "react";
import { digits, lockNow, MINUTES, startLock, stopLock, useLock, weakness } from "@/lib/lock";
import { useCode } from "./LockScreen";
import { Button, Card, Dialog, Input, Problem, Select } from "./ui";

const minutesOf = (n: number) => (n === 1 ? "دقيقة واحدة" : n <= 10 ? `${n} دقائق` : `${n} دقيقة`);

function Choose({ onClose }: { onClose: () => void }) {
  const [code, setCode] = useState("");
  const [again, setAgain] = useState("");
  const [minutes, setMinutes] = useState(5);
  const [errors, setErrors] = useState<{ code?: string; again?: string; save?: string }>({});
  const [busy, setBusy] = useState(false);
  async function submit(e: FormEvent) {
    e.preventDefault();
    const weak = weakness(digits(code));
    if (weak) return setErrors({ code: weak });
    if (digits(code) !== digits(again)) return setErrors({ again: "الرمزان مختلفان." });
    setBusy(true);
    try {
      await startLock(code, minutes);
      onClose();
    } catch {
      setErrors({ save: "تعذّر حفظ الرمز على هذا الجهاز. أعد المحاولة." });
      setBusy(false);
    }
  }
  const field = { type: "password", inputMode: "numeric", autoComplete: "off", dir: "ltr", maxLength: 8 } as const;
  return (
    <Dialog title="رمز قفل جديد" onClose={onClose}>
      <form className="flex flex-col gap-4" noValidate onSubmit={submit}>
        <Input label="الرمز" hint="من 4 إلى 8 أرقام." error={errors.code} {...field} value={code}
          onChange={(e) => { setCode(e.target.value); setErrors({}); }} />
        <Input label="الرمز مرة أخرى" error={errors.again} {...field} value={again}
          onChange={(e) => { setAgain(e.target.value); setErrors({}); }} />
        <Select label="اقفل بعد" value={minutes} onChange={(e) => setMinutes(Number(e.target.value))}>
          {MINUTES.map((n) => <option key={n} value={n}>{minutesOf(n)} بلا استعمال</option>)}
        </Select>
        <Problem>{errors.save}</Problem>
        <Button type="submit" busy={busy}>تشغيل القفل</Button>
        <Button kind="secondary" onClick={onClose}>رجوع</Button>
      </form>
    </Dialog>
  );
}

function Stop({ onClose }: { onClose: () => void }) {
  const { submit, busy, waiting, parts } = useCode(async (code) => {
    const answer = await stopLock(code);
    if (answer.ok) onClose();
    return answer;
  });
  return (
    <Dialog title="إيقاف القفل" onClose={onClose}>
      <form className="flex flex-col gap-4" noValidate onSubmit={submit}>
        {parts}
        <Button type="submit" kind="danger" busy={busy} disabled={waiting}>إيقاف القفل</Button>
        <Button kind="secondary" onClick={onClose}>رجوع</Button>
      </form>
    </Dialog>
  );
}

export function LockSettings() {
  const { on, minutes } = useLock();
  const [asking, setAsking] = useState<"start" | "stop">();
  if (typeof crypto === "undefined" || !crypto.subtle) return null; // only where the address is https
  return (
    <Card title="قفل التطبيق">
      <p>{on ? `يُقفل بعد ${minutesOf(minutes)} بلا استعمال، ويُفتح برمزك.` : "رمز يُطلب بعد مدة بلا استعمال، لهاتف يستعمله أكثر من شخص. يعمل بلا اتصال."}</p>
      {on ? (
        <div className="flex flex-wrap gap-2">
          <Button kind="secondary" onClick={() => void lockNow()}>اقفل الآن</Button>
          <Button kind="text" onClick={() => setAsking("stop")}>إيقاف القفل</Button>
        </div>
      ) : <Button kind="secondary" className="self-start" onClick={() => setAsking("start")}>اختر رمزاً</Button>}
      <p className="text-small text-ink-muted">الرمز لهذا الجهاز وحده. يمنع من يمسك الهاتف من رؤية الشاشة، ولا يغني عن قفل الهاتف نفسه.</p>
      {asking === "start" && <Choose onClose={() => setAsking(undefined)} />}
      {asking === "stop" && <Stop onClose={() => setAsking(undefined)} />}
    </Card>
  );
}
