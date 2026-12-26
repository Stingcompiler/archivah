"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, reasonOf, Unreachable } from "./api";
import { db, deviceNow, keepFor } from "./db";

export interface Remote<T> {
  data: T | undefined;
  /** When `data` is a kept copy and not the server's answer now. */
  from?: number;
  error?: string;
  missing: boolean;
  busy: boolean;
  reload: () => Promise<void>;
}

/** An answer of the server, asked again when the network returns and when the app comes back to the front.
 *  With `keep`, the last answer stays on the device for looking offline. Never for bank rows (R13). */
export function useRemote<T>(path: string | null, keep = false): Remote<T> {
  const [state, setState] = useState<{ path: string | null; data?: T; from?: number; error?: string; missing: boolean; busy: boolean }>(
    { path, missing: false, busy: true });
  const wanted = useRef(path);
  wanted.current = path;

  const asked = useRef(0);

  const load = useCallback(async () => {
    if (!path) return;
    const turn = ++asked.current; // an older answer never covers a newer one
    const current = () => wanted.current === path && asked.current === turn;
    const show = (next: Omit<typeof state, "path">) => { if (current()) setState({ path, ...next }); };
    try {
      const device = keep ? await deviceNow() : undefined;
      const data = await api<T>(path);
      show({ data, missing: false, busy: false });
      if (keep) await keepFor(device, [db.lists], () => db.lists.put({ path, data, at: Date.now() })).catch(() => {});
    } catch (why) {
      const kept = keep && why instanceof Unreachable ? await db.lists.get(path) : undefined;
      if (kept) return show({ data: kept.data as T, from: kept.at, missing: false, busy: false });
      const missing = why instanceof ApiError && why.status === 404;
      setState((now) => (!current() ? now
        : { path, data: now.path === path && !missing ? now.data : undefined, missing, busy: false,
            error: reasonOf(why, "هذه الشاشة تحتاج اتصالاً. ستُفتح وحدها عند عودة الشبكة.") }));
    }
  }, [path, keep]);

  useEffect(() => {
    void load();
    const visible = () => { if (document.visibilityState === "visible") void load(); };
    addEventListener("online", load);
    document.addEventListener("visibilitychange", visible);
    return () => { removeEventListener("online", load); document.removeEventListener("visibilitychange", visible); };
  }, [load]);

  const shown = state.path === path ? state : { missing: false, busy: true, data: undefined, from: undefined, error: undefined };
  return { ...shown, data: shown.data, reload: load };
}

/** One button's request: busy while it runs, and its error in words. */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const run = useCallback(async (work: () => Promise<unknown>): Promise<boolean> => {
    setBusy(true);
    setError(undefined);
    try {
      await work();
      return true;
    } catch (why) {
      setError(reasonOf(why));
      return false;
    } finally {
      setBusy(false);
    }
  }, []);
  return { busy, error, run, setError };
}

/** Pages of a list, one after another. */
export function usePages<T>(path: string | null, name: string, keep = false) {
  const first = useRemote<Record<string, unknown> & { next: string | null }>(path, keep);
  const [more, setMore] = useState<{ path: string | null; rows: T[]; next: string | null; of: unknown }>();
  const action = useAction();
  const mine = more?.path === path && more.of === first.data ? more : undefined;
  const next = mine ? mine.next : first.data?.next;
  const loadMore = () => action.run(async () => {
    const page = await api<Record<string, unknown> & { next: string | null }>(
      `${path}${path!.includes("?") ? "&" : "?"}cursor=${encodeURIComponent(next!)}`);
    setMore({ path, of: first.data, next: page.next, rows: [...(mine?.rows ?? []), ...(page[name] as T[])] });
  });
  const rows = first.data ? [...(first.data[name] as T[]), ...(mine?.rows ?? [])] : undefined;
  return { ...first, rows, next, loadMore, loadingMore: action.busy, error: first.error ?? action.error };
}
