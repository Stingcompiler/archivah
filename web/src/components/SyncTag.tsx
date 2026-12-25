"use client";

import { useEffect, useState } from "react";
import { StatusTag } from "./ui";

export type SyncState = "local" | "sending" | "synced" | "conflict" | "rejected";
const looks = {
  local: ["neutral", "على الجهاز"],
  sending: ["warn", "جارٍ الرفع"],
  synced: ["ok", "تمت المزامنة"],
  conflict: ["danger", "تعارض"],
  rejected: ["danger", "مرفوض"],
} as const;

export function SyncTag({ state }: { state: SyncState }) {
  const [tone, text] = looks[state];
  return <StatusTag tone={tone}>{text}</StatusTag>;
}

const SHOWN_FOR = 5_000;
/** "تمت المزامنة" shows for a moment after the server confirms, then goes. */
export function JustSynced({ at }: { at?: number }) {
  const [, again] = useState(0);
  const left = at ? at + SHOWN_FOR - Date.now() : 0;
  useEffect(() => {
    if (left <= 0) return;
    const timer = setTimeout(() => again((n) => n + 1), left);
    return () => clearTimeout(timer);
  }, [left]);
  return left > 0 ? <SyncTag state="synced" /> : null;
}
