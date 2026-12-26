"use client";

import { liveQuery } from "dexie";
import { useSearchParams } from "next/navigation";
import { type DependencyList, useEffect, useState, useSyncExternalStore } from "react";
import { type Claim, type Conflict, db, type Doc, getMeta, type Note, type OutboxItem, type SessionInfo, setMeta } from "./db";
import { getStatus, onStatus, type SyncStatus } from "./sync";

/** The current answer of a local query, kept up to date. `undefined` only until the first answer. */
export function useLive<T>(query: () => Promise<T>, deps: DependencyList = []): T | undefined {
  const [value, setValue] = useState<T>();
  useEffect(() => {
    const subscription = liveQuery(query).subscribe({ next: setValue, error: (e) => console.error(e?.name) });
    return () => subscription.unsubscribe();
    // The caller names what the query depends on.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  return value;
}

export const useSyncStatus = (): SyncStatus => useSyncExternalStore(onStatus, getStatus, getStatus);
export const useOutbox = () => useLive<OutboxItem[]>(() => db.outbox.orderBy("order").toArray());
/** When the server last took in something this device sent. */
export const useArrived = () => useLive<number | undefined>(() => getMeta<number>("arrived"));
export const useSession = () => useLive<SessionInfo | null>(async () => (await getMeta<SessionInfo>("session")) ?? null);
export const useConflicts = () =>
  useLive<Conflict[]>(async () => {
    const [rows, outbox] = await Promise.all([
      db.entities.where("type").equals("syncconflict").toArray(), db.outbox.toArray()]);
    const answered = new Set(outbox.filter((i) => i.state !== "rejected").map((i) => i.entity_id));
    return rows.map((r) => r.data as Conflict).filter((c) => c.status === "open" && !answered.has(c.id));
  });
export interface NoteRow {
  note: Note;
  synced_at?: number;
}
export const useNotes = () =>
  useLive<NoteRow[]>(async () => {
    const rows = await db.entities.where("type").equals("note").toArray();
    return rows.map((r) => ({ note: r.data as Note, synced_at: r.synced_at }))
      .sort((a, b) => (a.note.id < b.note.id ? 1 : -1)); // UUIDv7: newest first
  });

/** What this device entered, newest first, with where each one stands on its way. */
export const useMyClaims = () =>
  useLive<Claim[]>(async () => {
    const rows = await db.entities.where("type").equals("paymentclaim").toArray();
    return rows.map((r) => r.data as Claim).sort((a, b) => (a.id < b.id ? 1 : -1));
  });
export const useDocs = (batch_id: string) =>
  useLive<Doc[]>(async () => {
    const rows = await db.entities.where("type").equals("document").toArray();
    return rows.map((r) => r.data as Doc).filter((d) => d.batch_id === batch_id)
      .sort((a, b) => (a.number || Infinity) - (b.number || Infinity) || (a.id < b.id ? -1 : 1));
  }, [batch_id]);

/** A choice kept on this device. The screen follows the finger, not the store. */
export function useSetting<T>(key: string, before: T): [T, (value: T) => void] {
  const kept = useLive(() => getMeta<T>(key), [key]);
  const [chosen, setChosen] = useState<T>();
  return [chosen ?? kept ?? before, (value) => { setChosen(value); void setMeta(key, value); }];
}

/** The part of the address after "?". The whole app is static files, so an id cannot be part of the path. */
export const useParam = (name: string) => useSearchParams().get(name) ?? "";

export function useOnline(): boolean {
  return useSyncStatus().connection !== "offline";
}
