"use client";

import { ChevronLeft } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { AppShell } from "@/components/AppShell";
import { LockSettings } from "@/components/LockSettings";
import { Banner, Button, Checkbox, Dialog, PageTitle } from "@/components/ui";
import { has, seesAll } from "@/lib/access";
import { api, ApiError } from "@/lib/api";
import type { SessionInfo } from "@/lib/db";
import { useSession, useSetting } from "@/lib/hooks";
import { roles } from "@/lib/labels";
import { signOut, unsentAfterTrying } from "@/lib/session";
import { countItems, dateTime } from "@/lib/text";

const card = "flex flex-col gap-3 rounded-lg border border-line bg-surface p-4";

interface InstallPrompt extends Event { prompt(): Promise<void> }

function Install() {
  const [offer, setOffer] = useState<InstallPrompt>();
  const [installed, setInstalled] = useState(true);
  useEffect(() => {
    setInstalled(matchMedia("(display-mode: standalone)").matches);
    const keep = (e: Event) => { e.preventDefault(); setOffer(e as InstallPrompt); };
    const done = () => setInstalled(true);
    addEventListener("beforeinstallprompt", keep);
    addEventListener("appinstalled", done);
    return () => { removeEventListener("beforeinstallprompt", keep); removeEventListener("appinstalled", done); };
  }, []);
  if (installed) return null;
  return (
    <section className={card}>
      <h2 className="text-heading font-bold">تثبيت التطبيق</h2>
      <p>ثبّت أرشيفه على الشاشة الرئيسية قبل العمل الميداني. المتصفح قد يمسح بيانات المواقع غير المثبتة.</p>
      {offer ? <Button kind="secondary" onClick={() => void offer.prompt()}>تثبيت</Button>
        : <p className="text-small text-ink-muted">على iPhone: زر المشاركة، ثم «إضافة إلى الشاشة الرئيسية». على أندرويد: قائمة المتصفح، ثم «تثبيت التطبيق».</p>}
    </section>
  );
}

function Storage() {
  const [space, setSpace] = useState<{ used: number; share: number; kept: boolean }>();
  useEffect(() => {
    void (async () => {
      const { usage = 0, quota = 0 } = (await navigator.storage?.estimate?.()) ?? {};
      setSpace({ used: usage / 1024 ** 2, share: quota ? usage / quota : 0,
                 kept: (await navigator.storage?.persisted?.()) ?? false });
    })();
  }, []);
  if (!space) return null;
  return (
    <section className={card}>
      <h2 className="text-heading font-bold">التخزين على الجهاز</h2>
      {space.share >= 0.8 && <Banner>امتلأت مساحة التطبيق بنسبة {Math.round(space.share * 100)}%. ارفع المنتظر قبل إضافة المزيد.</Banner>}
      <p>المستخدم: {space.used.toFixed(1)} ميغابايت.</p>
      <p className="text-small text-ink-muted">
        {space.kept ? "التخزين دائم على هذا الجهاز." : "لم يمنح المتصفح تخزيناً دائماً بعد. تثبيت التطبيق يساعد على ذلك."}
      </p>
    </section>
  );
}

function Theme() {
  const [theme, setTheme] = useState("");
  useEffect(() => setTheme(localStorage.getItem("theme") ?? ""), []);
  const choose = (value: string) => {
    setTheme(value);
    if (value) { localStorage.setItem("theme", value); document.documentElement.dataset.theme = value; }
    else { localStorage.removeItem("theme"); delete document.documentElement.dataset.theme; }
  };
  return (
    <fieldset className={card}>
      <legend className="float-start text-heading font-bold">المظهر</legend>
      {[["", "حسب الجهاز"], ["light", "فاتح"], ["dark", "داكن"]].map(([value, label]) => (
        <label key={value} className="flex min-h-touch items-center gap-3">
          <input type="radio" name="theme" value={value} checked={theme === value} onChange={() => choose(value!)}
            className="size-5 accent-brand" />
          {label}
        </label>
      ))}
    </fieldset>
  );
}

interface Device { id: string; name: string; user: string; last_seen_at: string; current: boolean; wipe: boolean; wipe_told_at: string | null }

function Devices() {
  const [devices, setDevices] = useState<Device[]>();
  const [message, setMessage] = useState<string>();
  const [asking, setAsking] = useState<Device>();
  const [lost, setLost] = useState(false);
  const load = useCallback(async () => {
    try {
      setDevices((await api<{ devices: Device[] }>("/devices")).devices);
      setMessage(undefined);
    } catch (why) {
      setMessage(why instanceof ApiError ? why.message_ar : "قائمة الأجهزة تحتاج اتصالاً.");
    }
  }, []);
  useEffect(() => { void load(); addEventListener("online", load); return () => removeEventListener("online", load); }, [load]);
  async function revoke(device: Device) {
    setAsking(undefined);
    try {
      await api(`/devices/${device.id}/revoke`, { method: "POST", body: { wipe: lost } });
      await load();
    } catch (why) {
      setMessage(why instanceof ApiError ? why.message_ar : "إلغاء الجهاز يحتاج اتصالاً.");
    }
  }
  return (
    <section className={card}>
      <h2 className="text-heading font-bold">الأجهزة المسجّلة</h2>
      {message && <p role="status" className="text-ink-muted">{message}</p>}
      <ul className="flex flex-col">
        {devices?.map((d) => (
          <li key={d.id} className="flex items-center justify-between gap-3 border-t border-line py-2">
            <span>
              <span className="block font-medium">{d.user}</span>
              <span className="block text-small text-ink-muted"><bdi>{d.name}</bdi> · آخر ظهور {dateTime(d.last_seen_at)}</span>
            </span>
            {d.current || d.wipe ? (
              <span className="shrink-0 text-small text-ink-muted">
                {d.current ? "هذا الجهاز" : d.wipe_told_at ? "وصله أمر المسح" : "ملغى، ويُمسح حين يتصل"}
              </span>
            ) : <Button kind="danger" onClick={() => { setLost(false); setAsking(d); }}>إلغاء</Button>}
          </li>
        ))}
      </ul>
      {asking && (
        <Dialog title="إلغاء الجهاز" onClose={() => setAsking(undefined)}>
          <p>تنتهي جلسة {asking.user} على <bdi>{asking.name}</bdi> فوراً. {lost
            ? "يُمسح كل ما عليه حين يُفتح التطبيق وهو متصل، ومعه ما لم يُرفع. حتى ذلك الحين يبقى عليه."
            : "ما لم يُرفع منه يبقى عليه حتى يسجّل الدخول من جديد."}</p>
          <Checkbox checked={lost} onChange={(e) => setLost(e.target.checked)}>الجهاز ضائع أو مسروق: امسح ما عليه</Checkbox>
          <div className="flex flex-col gap-2 lg:flex-row">
            <Button kind="danger" onClick={() => void revoke(asking)}>إلغاء الجهاز</Button>
            <Button kind="secondary" onClick={() => setAsking(undefined)}>رجوع</Button>
          </div>
        </Dialog>
      )}
    </section>
  );
}

function Places({ session: s }: { session: SessionInfo }) {
  const admin = s.role === "admin", person = s.tenant.kind === "individual";
  const all: [string, string, boolean][] = [
    ["/statements/", "كشوف الحساب", has(s, "payments") && seesAll(s)],
    ["/transfers/", "حركات الكشف", has(s, "payments") && seesAll(s)],
    ["/report/", "تقرير الفترة", has(s, "payments") && seesAll(s)],
    ["/archive/", "أرشيف المستندات", has(s, "documents")],
    ["/templates/", "قوالب المستندات", has(s, "documents") && admin],
    ["/credit/", "الرصيد والشحن", person],
    ["/notes/", "الملاحظات", !person],
    ["/settings/", "إعدادات المؤسسة", admin && !person],
  ];
  return (
    <nav aria-label="بقية الشاشات">
      <ul className="rounded-lg border border-line bg-surface">
        {all.filter(([, , show]) => show).map(([href, label]) => (
          <li key={href} className="border-b border-line last:border-b-0">
            <Link href={href} className="flex min-h-touch items-center justify-between gap-3 rounded-lg px-4 font-medium">
              {label}<ChevronLeft size={20} aria-hidden />
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}

function WifiOnly() {
  const [only, setOnly] = useSetting("wifi_only", true);
  return (
    <section className={card}>
      <h2 className="text-heading font-bold">رفع الصور الكثيرة</h2>
      <label className="flex min-h-touch items-center gap-3">
        <input type="checkbox" className="size-5 shrink-0 accent-brand" checked={only}
          onChange={(e) => setOnly(e.target.checked)} />
        انتظر Wi-Fi حين يزيد المنتظر على 10 صور مستندات
      </label>
      <p className="text-small text-ink-muted">بعض المتصفحات، ومنها متصفح iPhone، لا تخبر التطبيق بنوع الشبكة، فيبدأ الرفع عند أي اتصال.</p>
    </section>
  );
}

function More() {
  const session = useSession();
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [unsent, setUnsent] = useState(0);
  if (!session) return null;

  async function leave(force = false) {
    setBusy(true);
    const left = force ? 0 : await unsentAfterTrying();
    if (left) { setUnsent(left); setBusy(false); return; }
    await signOut();
    router.replace("/login/");
  }

  return (
    <>
      <PageTitle>المزيد</PageTitle>
      <section className={card}>
        <h2 className="text-heading font-bold">{session.tenant.name}</h2>
        <p>{session.user.name} · {roles[session.role]}</p>
        <Button kind="secondary" busy={busy} onClick={() => void leave()}>تسجيل الخروج</Button>
      </section>
      <Places session={session} />
      <Install />
      <LockSettings />
      {has(session, "documents") && <WifiOnly />}
      <Storage />
      <Theme />
      {session.role === "admin" && <Devices />}
      {unsent > 0 && (
        <Dialog title="لم يُرفع كل شيء" onClose={() => setUnsent(0)}>
          <p>على هذا الجهاز {countItems(unsent)} لم تصل إلى الخادم. تسجيل الخروج يحذفها نهائياً.</p>
          <div className="flex flex-col gap-2 lg:flex-row">
            <Button onClick={() => setUnsent(0)}>ابقَ لرفعها</Button>
            <Button kind="danger" busy={busy} onClick={() => void leave(true)}>احذفها واخرج</Button>
          </div>
        </Dialog>
      )}
    </>
  );
}

export default function Page() {
  return <AppShell><More /></AppShell>;
}
