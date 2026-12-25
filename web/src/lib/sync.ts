import { api, ApiError, Unreachable } from "./api";
import { type Conflict, db, type EntityData, type EntityType, getMeta, type Note, type OutboxItem, pendingItems,
         type SessionInfo, setMeta } from "./db";
import { uuid7 } from "./uuid7";

const BATCH = 50;
const SCOPES = ["notes", "conflicts:mine"];

export type Connection = "unknown" | "online" | "offline" | "signed_out" | "server_error";
export interface SyncStatus {
  connection: Connection;
  /** Set while sending: how many are done, out of how many. */
  sending: { done: number; total: number } | null;
}
let status: SyncStatus = { connection: "unknown", sending: null };
const listeners = new Set<() => void>();
export const getStatus = () => status;
export const onStatus = (listener: () => void) => (listeners.add(listener), () => void listeners.delete(listener));
function set(change: Partial<SyncStatus>) {
  status = { ...status, ...change };
  listeners.forEach((l) => l());
}

interface PushResult {
  op_id: string;
  status: "applied" | "duplicate" | "rejected" | "conflict";
  original?: "applied" | "rejected" | "conflict";
  message_ar?: string;
  entity: EntityData[EntityType] | null;
}
interface PullPage {
  changes: { type: EntityType; id: string; deleted: boolean; data: EntityData[EntityType] | null }[];
  next: number;
  more: boolean;
}

const entityOf = (item: OutboxItem): EntityType => (item.type === "conflict.resolve" ? "syncconflict" : "note");

/** Takes in the server's answer about one operation. Nothing leaves the outbox any other way. */
async function settle(item: OutboxItem, result: PushResult) {
  const type = entityOf(item);
  await db.transaction("rw", db.outbox, db.entities, async () => {
    const outcome = result.status === "duplicate" ? result.original : result.status;
    if (outcome === "rejected") {
      // Kept, with its reason, until the user has seen it.
      await db.outbox.update(item.order, { state: "rejected", reason: result.message_ar || "رفض الخادم هذا التغيير." });
    } else {
      await db.outbox.delete(item.order);
    }
    const later = await db.outbox.where("entity_id").equals(item.entity_id).filter((i) => i.state !== "rejected").count();
    if (result.entity && !later)
      await db.entities.put({ type, id: item.entity_id, data: result.entity,
                              synced_at: outcome === "applied" ? Date.now() : undefined });
  });
}

async function push() {
  let done = 0;
  for (;;) {
    const waiting = await pendingItems();
    if (!waiting.length) return;
    const batch = waiting.slice(0, BATCH);
    set({ sending: { done, total: done + waiting.length } });
    await db.outbox.where("order").anyOf(batch.map((i) => i.order)).modify({ state: "sending" });
    const { results } = await api<{ results: PushResult[] }>("/sync/push", {
      method: "POST",
      body: { ops: batch.map(({ op_id, type, entity_id, payload, created_at_device }) =>
        ({ op_id, type, entity_id, payload, created_at_device })) },
    });
    const answers = new Map(results.map((r) => [r.op_id, r]));
    for (const item of batch) {
      const answer = answers.get(item.op_id);
      if (!answer) throw new Unreachable("an operation got no answer");
      await settle(item, answer);
      set({ sending: { done: ++done, total: done + waiting.length - batch.indexOf(item) - 1 } });
    }
  }
}

async function pull(scope: string) {
  for (;;) {
    const since = (await getMeta<number>(`since:${scope}`)) ?? 0;
    const page = await api<PullPage>(`/sync/pull?scope=${encodeURIComponent(scope)}&since=${since}`);
    await db.transaction("rw", db.outbox, db.entities, db.meta, async () => {
      for (const change of page.changes) {
        // A local change still on its way stays visible. Its own answer will bring the server's value.
        if (await db.outbox.where("entity_id").equals(change.id).filter((i) => i.state !== "rejected").count()) continue;
        const known = await db.entities.get([change.type, change.id]);
        // This device's own change comes back here too: it keeps its confirmation.
        const synced_at = known?.data.version === change.data?.version ? known?.synced_at : undefined;
        if (change.data) await db.entities.put({ type: change.type, id: change.id, data: change.data, synced_at });
        else await db.entities.delete([change.type, change.id]);
      }
      await setMeta(`since:${scope}`, page.next);
    });
    if (!page.more) return;
  }
}

async function refreshSession() {
  const now = await api<{ signed_in: boolean } & SessionInfo>("/session");
  const known = await getMeta<SessionInfo>("session");
  // Another account may have signed in elsewhere in this browser: never send one user's work as another's.
  if (!now.signed_in || !known || now.user.id !== known.user.id || now.tenant.id !== known.tenant.id)
    throw new ApiError(401, "session_ended", "");
  await setMeta("session", now);
}

async function syncOnce() {
  if (!(await getMeta("session"))) return;
  try {
    await refreshSession();
    set({ connection: "online" });
    await push();
    for (const scope of SCOPES) await pull(scope);
    await setMeta("last_sync", Date.now());
  } catch (error) {
    if (error instanceof Unreachable) set({ connection: "offline" });
    else if (error instanceof ApiError) set({ connection: error.status === 401 ? "signed_out" : "server_error" });
    else throw error;
  } finally {
    await db.outbox.toCollection().modify((i) => { if (i.state === "sending") i.state = "waiting"; });
    set({ sending: null });
  }
}

let running: Promise<void> | null = null;
let queued: Promise<void> | null = null;

/** One sync at a time on the device, across tabs. A call during a sync gets a fresh one after it. */
export function runSync(): Promise<void> {
  if (queued) return queued;
  const start = () => {
    queued = null;
    running = (typeof navigator !== "undefined" && navigator.locks
      ? navigator.locks.request("archivah-sync", syncOnce).then(() => {})
      : syncOnce()
    ).finally(() => { running = null; });
    return running;
  };
  if (!running) return start();
  queued = running.catch(() => {}).then(start);
  return queued;
}

async function enqueue(type: OutboxItem["type"], entity_id: string, payload: Record<string, unknown>) {
  await db.outbox.add({ op_id: uuid7(), type, entity_id, payload, created_at_device: new Date().toISOString(),
                        state: "waiting" });
}

function requestSync() {
  void runSync();
  // Chrome on Android can finish the job after the app is closed. iPhone cannot (ARCHITECTURE 4.8).
  if (typeof navigator !== "undefined" && "serviceWorker" in navigator)
    void navigator.serviceWorker.getRegistration()
      .then((r) => (r as unknown as { sync?: { register(tag: string): Promise<void> } } | undefined)?.sync?.register("outbox"))
      .catch(() => {});
}

export async function createNote(body: string): Promise<string> {
  const id = uuid7();
  await db.transaction("rw", db.outbox, db.entities, db.meta, async () => {
    const now = new Date().toISOString();
    const author = (await getMeta<SessionInfo>("session"))?.user.name ?? "";
    await db.entities.put({ type: "note", id, data: { id, body, version: 0, author, created_at_device: now, updated_at: now } });
    await enqueue("note.create", id, { body });
  });
  requestSync();
  return id;
}

/** What the user is looking at when an editor opens. The server compares against exactly this. */
export type Seen = { base_version: number } | { after_op: string };
export async function seenNow(note: Note): Promise<Seen> {
  const own = await db.outbox.where("entity_id").equals(note.id).filter((i) => i.state !== "rejected").sortBy("order");
  const last = own.at(-1);
  return last ? { after_op: last.op_id } : { base_version: note.version };
}

export async function updateNote(id: string, body: string, seen: Seen): Promise<void> {
  await db.transaction("rw", db.outbox, db.entities, async () => {
    const row = await db.entities.get(["note", id]);
    if (!row) return;
    await db.entities.put({ type: "note", id, data: { ...(row.data as Note), body } });
    await enqueue("note.update", id, { body, ...seen });
  });
  requestSync();
}

export async function resolveConflict(conflict: Conflict, choice: "mine" | "server"): Promise<void> {
  await enqueue("conflict.resolve", conflict.id, { choice });
  requestSync();
}

/** Drops a change the server refused. A note that never reached the server goes with it. */
export async function discardRejected(item: OutboxItem): Promise<void> {
  await db.transaction("rw", db.outbox, db.entities, async () => {
    await db.outbox.delete(item.order);
    if (item.type === "note.create") {
      const row = await db.entities.get(["note", item.entity_id]);
      if ((row?.data as Note | undefined)?.version === 0) await db.entities.delete(["note", item.entity_id]);
    }
  });
}

/** Keeps the device up to date while the app is open. Returns how to stop it. */
export function startSync(): () => void {
  let timer: ReturnType<typeof setTimeout>;
  let wait = 0;
  let stopped = false;
  const tick = async () => {
    clearTimeout(timer);
    if (document.visibilityState === "visible") await runSync().catch(() => set({ connection: "server_error" }));
    // Every 30 seconds when all is well. After a failure: 5, 10, 20, 40, then 60.
    wait = status.connection === "online" ? 0 : Math.min(60_000, wait ? wait * 2 : 5_000);
    clearTimeout(timer);
    if (!stopped) timer = setTimeout(tick, wait || 30_000);
  };
  const now = () => void tick();
  const offline = () => set({ connection: "offline" });
  void tick();
  addEventListener("online", now);
  addEventListener("offline", offline);
  document.addEventListener("visibilitychange", now);
  return () => {
    stopped = true;
    clearTimeout(timer);
    removeEventListener("online", now);
    removeEventListener("offline", offline);
    document.removeEventListener("visibilitychange", now);
  };
}
