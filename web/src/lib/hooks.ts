"use client";

import { liveQuery } from "dexie";
import { type DependencyList, useEffect, useState, useSyncExternalStore } from "react";
import { type Conflict, db, getMeta, type Note, type OutboxItem, type SessionInfo } from "./db";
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
