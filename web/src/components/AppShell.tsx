"use client";

import { Clock, Ellipsis, NotebookPen } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { useConflicts, useOutbox, useSession, useSyncStatus } from "@/lib/hooks";
import { startSync } from "@/lib/sync";
import { Logo } from "./Logo";
import { SyncBar } from "./SyncBar";
import { Banner, Button, Skeleton } from "./ui";

// Payments and documents join here when their phase opens and the tenant has the feature.
const places = [
  { href: "/", label: "الملاحظات", Icon: NotebookPen },
  { href: "/pending/", label: "المنتظر", Icon: Clock },
  { href: "/more/", label: "المزيد", Icon: Ellipsis },
];

function NewVersion() {
  const [waiting, setWaiting] = useState<ServiceWorker | null>(null);
  const asked = useRef(false); // only this tab reloads: another may have an open editor
  useEffect(() => {
    if (!("serviceWorker" in navigator) || process.env.NODE_ENV !== "production") return;
    const reload = () => { if (asked.current) location.reload(); };
    navigator.serviceWorker.addEventListener("controllerchange", reload);
    void navigator.serviceWorker.register("/sw.js").then((registration) => {
      const check = () => {
        const next = registration.waiting;
        // Without a controller this is the first install, not an update.
        if (next && navigator.serviceWorker.controller) setWaiting(next);
      };
      check();
      registration.addEventListener("updatefound", () => registration.installing?.addEventListener("statechange", check));
    }).catch(() => {});
    return () => navigator.serviceWorker.removeEventListener("controllerchange", reload);
  }, []);
  const update = () => { asked.current = true; waiting?.postMessage("use-new-version"); };
  return waiting && (
    <Banner action={<Button kind="secondary" onClick={update}>حدّث الآن</Button>}>
      تتوفر نسخة أحدث من التطبيق.
    </Banner>
  );
}

export function AppShell({ children }: { children: ReactNode }) {
  const session = useSession();
  const router = useRouter();
  const path = usePathname();
  const { connection } = useSyncStatus();
  const attention = (useOutbox()?.length ?? 0) + (useConflicts()?.length ?? 0);

  useEffect(() => { if (session === null) router.replace("/login/"); }, [session, router]);
  const signedIn = Boolean(session);
  useEffect(() => (signedIn ? startSync() : undefined), [signedIn]);

  if (!session) return <main className="p-gutter"><Skeleton /></main>;
  return (
    <div className="lg:flex">
      <nav aria-label="التنقل الرئيسي" className="on-dark layer-nav safe-bottom fixed inset-x-0 bottom-0 bg-nav text-on-nav
        lg:sticky lg:top-0 lg:h-screen lg:w-side lg:shrink-0 lg:p-4">
        <div className="hidden pb-6 lg:block"><Logo tone="reversed" className="h-10" /></div>
        <ul className="flex h-bottomnav lg:h-auto lg:flex-col lg:gap-1">
          {places.map(({ href, label, Icon }) => {
            const here = path === href;
            return (
              <li key={href} className="flex-1 p-1 lg:p-0">
                <Link href={href} aria-current={here ? "page" : undefined}
                  className={`flex h-full flex-col items-center justify-center rounded-md text-caption lg:min-h-control
                    lg:flex-row lg:justify-start lg:gap-3 lg:px-3 lg:text-body
                    ${here ? "bg-nav-active font-semibold text-on-nav" : "text-nav-muted"}`}>
                  <Icon size={20} aria-hidden />
                  <span>{label}{href === "/pending/" && attention > 0 && ` (${attention})`}</span>
                </Link>
              </li>
            );
          })}
        </ul>
      </nav>
      <div className="min-w-0 flex-1">
        <SyncBar />
        <main className="above-nav mx-auto flex max-w-content flex-col gap-4 px-gutter pt-4 lg:pt-8">
          <NewVersion />
          {connection === "signed_out" && (
            <Banner action={<Link href="/login/" className="font-semibold text-link underline">تسجيل الدخول</Link>}>
              انتهت الجلسة. ما أدخلته محفوظ على الجهاز، ويُرفع بعد تسجيل الدخول بالحساب نفسه.
            </Banner>
          )}
          {children}
        </main>
      </div>
    </div>
  );
}
