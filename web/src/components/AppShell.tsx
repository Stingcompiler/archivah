"use client";

import { Archive, ArrowLeftRight, Banknote, Camera, ChartNoAxesColumn, Clock, Ellipsis, FileScan, FileSpreadsheet, FileText,
         type LucideIcon, Receipt } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { Fragment, type ReactNode, useEffect, useRef, useState } from "react";
import { decides, has, homeOf, seesAll } from "@/lib/access";
import type { SessionInfo } from "@/lib/db";
import { useConflicts, useOutbox, useSession, useSyncStatus } from "@/lib/hooks";
import { useLock, watchLock } from "@/lib/lock";
import { startSync } from "@/lib/sync";
import { LockScreen } from "./LockScreen";
import { Logo } from "./Logo";
import { SyncBar } from "./SyncBar";
import { Banner, Button, ButtonLink, Dialog, Skeleton } from "./ui";

interface Place { href: string; label: string; Icon: LucideIcon; wide?: boolean }

/** Four on a phone. The side bar has room for more (`wide`). */
function placesFor(s: SessionInfo): Place[] {
  const all: (Place | false)[] = [
    has(s, "payments") && { href: "/claims/", label: "المطالبات", Icon: Banknote },
    has(s, "payments") && seesAll(s) && { href: "/statements/", label: "كشوف الحساب", Icon: FileSpreadsheet, wide: true },
    has(s, "payments") && seesAll(s) && { href: "/transfers/", label: "حركات الكشف", Icon: ArrowLeftRight, wide: true },
    has(s, "payments") && seesAll(s) && { href: "/report/", label: "التقرير", Icon: ChartNoAxesColumn, wide: true },
    has(s, "documents") && { href: "/documents/", label: "المستندات", Icon: FileText },
    has(s, "documents") && { href: "/archive/", label: "الأرشيف", Icon: Archive, wide: true },
    { href: "/pending/", label: "المنتظر", Icon: Clock },
    { href: "/more/", label: "المزيد", Icon: Ellipsis },
  ];
  return all.filter((p) => p !== false);
}

function CaptureMenu({ session, onClose }: { session: SessionInfo; onClose: () => void }) {
  return (
    <Dialog title="ماذا تلتقط؟" onClose={onClose}>
      <div className="flex flex-col gap-3" onClick={onClose}>
        {has(session, "payments") && (
          <ButtonLink kind="secondary" href="/claims/new/"><Receipt size={20} aria-hidden />إشعار سداد</ButtonLink>)}
        {has(session, "documents") && (
          <ButtonLink kind="secondary" href="/capture/"><FileScan size={20} aria-hidden />مستندات</ButtonLink>)}
        <Button kind="text" onClick={onClose}>رجوع</Button>
      </div>
    </Dialog>
  );
}

function NewVersion() {
  const [waiting, setWaiting] = useState<ServiceWorker | null>(null);
  const asked = useRef(false); // only this tab reloads: another may have an open editor
  useEffect(() => {
    if (!("serviceWorker" in navigator) || process.env.NODE_ENV !== "production") return;
    const reload = () => { if (asked.current) location.reload(); };
    navigator.serviceWorker.addEventListener("controllerchange", reload);
    void navigator.serviceWorker.ready.then(({ active }) => {
      if (!navigator.serviceWorker.controller) active?.postMessage("keep-this-page");
    });
    // On a weak network keeping the files may fail in the middle. What arrived stays, and this goes on from there.
    const again = () => { if (!navigator.serviceWorker.controller) void navigator.serviceWorker.register("/sw.js").catch(() => {}); };
    addEventListener("online", again);
    void navigator.serviceWorker.register("/sw.js").then((registration) => {
      const check = () => {
        const next = registration.waiting;
        // Without a controller this is the first install, not an update.
        if (next && navigator.serviceWorker.controller) setWaiting(next);
      };
      check();
      registration.addEventListener("updatefound", () => registration.installing?.addEventListener("statechange", check));
    }).catch(() => {});
    return () => {
      removeEventListener("online", again);
      navigator.serviceWorker.removeEventListener("controllerchange", reload);
    };
  }, []);
  const update = () => { asked.current = true; waiting?.postMessage("use-new-version"); };
  return waiting && (
    <Banner action={<Button kind="secondary" onClick={update}>حدّث الآن</Button>}>
      تتوفر نسخة أحدث من التطبيق.
    </Banner>
  );
}

/** `full` leaves out the navigation: the camera and the review of a document need the whole screen. */
export function AppShell({ children, full = false }: { children: ReactNode; full?: boolean }) {
  const session = useSession();
  const lock = useLock();
  useEffect(watchLock, []);
  const opened = useRef(false); // a screen that was never open is not even drawn behind the lock
  const router = useRouter();

  useEffect(() => { if (session === null) router.replace("/login/"); }, [session, router]);
  const signedIn = Boolean(session);
  useEffect(() => (signedIn ? startSync() : undefined), [signedIn]);

  if (!session || !lock.ready) return <main className="p-gutter"><Skeleton /></main>;
  if (!lock.locked) opened.current = true;
  return (
    <>
      <div className={lock.locked || lock.covered ? "veiled contents" : "contents"}>
        {opened.current && (full ? children : <Frame session={session}>{children}</Frame>)}
      </div>
      {lock.locked && <LockScreen session={session} />}
    </>
  );
}

function Frame({ session, children }: { session: SessionInfo; children: ReactNode }) {
  const path = usePathname();
  const { connection } = useSyncStatus();
  const attention = (useOutbox()?.length ?? 0) + (useConflicts()?.length ?? 0);
  const [capturing, setCapturing] = useState(false);
  const places = placesFor(session);
  const camera = session.can_write && (has(session, "payments") || has(session, "documents"));
  const middle = Math.ceil(places.filter((p) => !p.wide).length / 2);
  return (
    <div className="lg:flex">
      <nav aria-label="التنقل الرئيسي" className="on-dark layer-nav safe-bottom fixed inset-x-0 bottom-0 bg-nav text-on-nav
        lg:sticky lg:top-0 lg:h-screen lg:w-side lg:shrink-0 lg:p-4">
        <Link href={homeOf(session)} className="hidden pb-6 lg:block"><Logo tone="reversed" className="h-10" /></Link>
        <ul className="flex h-bottomnav items-stretch lg:h-auto lg:flex-col lg:gap-1">
          {places.map(({ href, label, Icon, wide }) => {
            const here = path.startsWith(href);
            const order = places.filter((p) => !p.wide).findIndex((p) => p.href === href);
            return (
              <Fragment key={href}>
                {camera && order === middle && (
                  <li className="flex items-center px-1 lg:hidden">
                    <button type="button" aria-label="التقاط" onClick={() => setCapturing(true)}
                      className="flex size-12 items-center justify-center rounded-pill bg-brand text-on-brand">
                      <Camera size={24} aria-hidden />
                    </button>
                  </li>
                )}
                <li className={`min-w-0 flex-1 p-1 lg:p-0 ${wide ? "hidden lg:block" : ""}`}>
                  <Link href={href} aria-current={here ? "page" : undefined}
                    className={`flex h-full flex-col items-center justify-center rounded-md text-caption lg:min-h-control
                      lg:flex-row lg:justify-start lg:gap-3 lg:px-3 lg:text-body
                      ${here ? "bg-nav-active font-semibold text-on-nav" : "text-nav-muted"}`}>
                    <Icon size={20} aria-hidden />
                    <span>{label}{href === "/pending/" && attention > 0 && ` (${attention})`}</span>
                  </Link>
                </li>
              </Fragment>
            );
          })}
        </ul>
      </nav>
      <div className="min-w-0 flex-1">
        <SyncBar />
        <main className="above-nav mx-auto flex max-w-content flex-col gap-4 px-gutter pt-4 lg:pt-8">
          <NewVersion />
          {session.halted && decides(session) && (
            <Banner>وجد الفحص الدوري خللاً في البيانات، فتوقف الاعتماد حتى يُعالج. بقية العمل مستمر. تواصل مع الدعم.</Banner>
          )}
          {connection === "signed_out" && (
            <Banner action={<Link href="/login/" className="font-semibold text-link underline">تسجيل الدخول</Link>}>
              انتهت الجلسة. ما أدخلته محفوظ على الجهاز، ويُرفع بعد تسجيل الدخول بالحساب نفسه.
            </Banner>
          )}
          {children}
        </main>
      </div>
      {capturing && <CaptureMenu session={session} onClose={() => setCapturing(false)} />}
    </div>
  );
}
