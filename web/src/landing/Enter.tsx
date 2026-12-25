"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { homeOf } from "@/lib/access";
import { useSession } from "@/lib/hooks";

const installed = () => matchMedia("(display-mode: standalone)").matches || Boolean((navigator as { standalone?: boolean }).standalone);

/** Takes a signed-in person, and anyone in the installed app, to the first thing they work on. */
export function Enter() {
  const session = useSession();
  const router = useRouter();
  useEffect(() => {
    if (session === undefined) return;
    try { if (session) localStorage.setItem("works-here", "1"); else localStorage.removeItem("works-here"); } catch { /* only a hint */ }
    if (session || installed()) {
      router.replace(session ? homeOf(session) : "/login/");
      return () => { delete document.documentElement.dataset.entering; };
    }
    delete document.documentElement.dataset.entering;
  }, [session, router]);
  return null;
}
