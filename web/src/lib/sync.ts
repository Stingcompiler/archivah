import { api, ApiError, Unreachable } from "./api";
import { capturesOf, tidyCaptures, uploadCapture } from "./captures";
import { type Claim, type Conflict, db, deviceNow, type Doc, type EntityData, type EntityType, getMeta, keepFor, type Note,
         type OutboxItem, pendingItems, type SessionInfo, setMeta, SignedOut, wipe } from "./db";
import { uuid7 } from "./uuid7";

const BATCH = 50;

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

const KINDS: Record<string, EntityType> = {
  note: "note", conflict: "syncconflict", claim: "paymentclaim", document: "document" };
export const entityOf = (type: OutboxItem["type"]): EntityType => KINDS[type.split(".")[0]!]!;
const versionOf = (data: EntityData[EntityType] | null | undefined) =>
  data && ("record" in data ? data.record?.version : data.version);

/** Takes in the server's answer about one operation. Nothing leaves the outbox any other way. */
async function settle(item: OutboxItem, result: PushResult, device: string) {
  const type = entityOf(item.type);
  await keepFor(device, [db.outbox, db.entities, db.captures], async () => {
    const outcome = result.status === "duplicate" ? result.original : result.status;
    if (outcome === "rejected") {
      // Kept, with its reason, until the user has seen it.
      await db.outbox.update(item.order, { state: "rejected", reason: result.message_ar || "رفض الخادم هذا التغيير." });
    } else {
      await db.outbox.delete(item.order);
      await db.captures.bulkDelete(capturesOf(item)); // the server has the picture now
      await setMeta("arrived", Date.now());
    }
    const later = await db.outbox.where("entity_id").equals(item.entity_id).filter((i) => i.state !== "rejected").count();
    if (result.entity && !later)
      await db.entities.put({ type, id: item.entity_id, data: result.entity,
                              synced_at: outcome === "applied" ? Date.now() : undefined });
  });
}

async function push(device: string) {
  let done = 0;
  for (;;) {
    let waiting = await pendingItems();
    if (await heldForWifi()) waiting = await withoutPages(waiting);
    if (!waiting.length) return;
    // In order. A change goes only after its pictures have arrived.
    const ready = [];
    for (const item of waiting.slice(0, BATCH)) {
      const missing = (await db.captures.bulkGet(capturesOf(item))).filter((c) => c && !c.uploaded);
      if (!missing.length) { ready.push(item); continue; }
      if (ready.length) break;
      set({ sending: { done, total: done + waiting.length } });
      await db.outbox.update(item.order, { state: "sending" });
      try {
        for (const capture of missing) await uploadCapture(capture!.id);
        ready.push(item);
      } catch (why) {
        if (!(why instanceof ApiError) || why.status === 401 || why.status >= 500 || why.status === 429) throw why;
        // This picture will never be accepted. It must not hold up what comes after it.
        await db.outbox.update(item.order, { state: "rejected", reason: why.message_ar || "رفض الخادم الصورة." });
      }
      break;
    }
    if (!ready.length) continue;
    const batch = ready;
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
      await settle(item, answer, device);
      set({ sending: { done: ++done, total: done + waiting.length - batch.indexOf(item) - 1 } });
    }
  }
}

/** Many pages on mobile data cost money: they wait for Wi-Fi unless the user says otherwise (ARCHITECTURE 4.6). */
const MANY = 10;
export async function heldForWifi(): Promise<boolean> {
  const link = (navigator as unknown as { connection?: { type?: string } }).connection;
  if (link?.type !== "cellular" || (await getMeta<boolean>("wifi_only")) === false) return false;
  return (await db.captures.filter((c) => c.purpose === "document" && !c.uploaded).count()) > MANY;
}

/** What can go while the pages wait. A payment or a decision is small, and does not wait for a photograph. */
async function withoutPages(items: OutboxItem[]): Promise<OutboxItem[]> {
  const held = new Set(await db.captures.filter((c) => c.purpose === "document" && !c.uploaded).primaryKeys());
  return items.filter((i) => !capturesOf(i).some((id) => held.has(id)));
}

async function pull(scope: string, device: string) {
  for (;;) {
    const since = (await getMeta<number>(`since:${scope}`)) ?? 0;
    const page = await api<PullPage>(`/sync/pull?scope=${encodeURIComponent(scope)}&since=${since}`);
    await keepFor(device, [db.outbox, db.entities], async () => {
      for (const change of page.changes) {
        // A local change still on its way stays visible. Its own answer will bring the server's value.
        if (await db.outbox.where("entity_id").equals(change.id).filter((i) => i.state !== "rejected").count()) continue;
        const known = await db.entities.get([change.type, change.id]);
        // This device's own change comes back here too: it keeps its confirmation.
        const synced_at = versionOf(known?.data) === versionOf(change.data) ? known?.synced_at : undefined;
        if (change.data) await db.entities.put({ type: change.type, id: change.id, data: change.data, synced_at });
        else await db.entities.delete([change.type, change.id]);
      }
      await setMeta(`since:${scope}`, page.next);
    });
    if (!page.more) return;
  }
}

/** Batches whose records are on this device for reviewing. */
export const followed = async () => (await getMeta<string[]>("batches")) ?? [];

async function scopes(): Promise<string[]> {
  const session = await getMeta<SessionInfo>("session");
  const has = (unit: string) => session?.features.includes(unit);
  return ["notes", "conflicts:mine", ...(has("payments") && session?.can_write ? ["claims:mine"] : []),
          ...(has("documents") ? (await followed()).map((id) => `batch:${id}`) : [])];
}

/** The server came back from a backup: it forgot its newest changes, and will use their numbers again. Everything is
 *  asked for from the start. What this device alone may still have is put aside until the server has been asked. */
type Aside = { type: "note" | "paymentclaim"; data: Note | Claim };
const HOME = { note: "notes", paymentclaim: "claims:mine" };

async function startOver(device: string, epoch: string) {
  if (((await getMeta<string>("epoch")) ?? "") === epoch) return;
  await keepFor(device, [db.outbox, db.entities, db.captures, db.lists], async () => {
    const waiting = new Set((await db.outbox.toArray()).map((i) => i.entity_id));
    const rows = (await db.entities.toArray()).filter((r) => !waiting.has(r.id));
    // Every claim here is this person's own. Notes are everyone's: only what was written on this device.
    const own = rows.filter((r) => r.type === "paymentclaim" || (r.type === "note" && r.synced_at));
    await setMeta("aside", [...((await getMeta<Aside[]>("aside")) ?? []), ...own.map(({ type, data }) => ({ type, data }))]);
    await db.entities.bulkDelete(rows.map((r) => [r.type, r.id] as [EntityType, string]));
    await db.captures.toCollection().modify({ uploaded: false, sent: 0 }); // it may not have these any more
    await db.lists.clear();
    await db.meta.where("key").startsWith("since:").delete();
    await setMeta("epoch", epoch);
  });
}

/** Once the server has said everything it has, what it lost is sent again as new. The pictures are not here any more. */
async function sendLost(device: string, pulled: string[]) {
  if (!(await getMeta("aside"))) return;
  await keepFor(device, [db.outbox, db.entities], async () => {
    const aside = (await getMeta<Aside[]>("aside")) ?? [];
    const ready = aside.filter((a) => pulled.includes(HOME[a.type]));
    for (const { type, data } of ready) {
      if (await db.entities.get([type, data.id])) continue;
      if (type === "note") {
        await db.entities.put({ type, id: data.id, data: { ...(data as Note), version: 0 } });
        await enqueue("note.create", data.id, { body: (data as Note).body });
      } else {
        const c = data as Claim;
        await db.entities.put({ type, id: c.id, data: { ...c, number: 0, status: "submitted", reason: "", file_id: null, version: 0 } });
        await enqueue("claim.create", c.id, { payer_id: c.payer_id, payer_name: c.payer_name, account_id: c.account_id,
          reference: c.reference, amount: c.amount, currency: c.currency, paid_on: c.paid_on, purpose: c.purpose, capture_id: null });
      }
    }
    const left = aside.filter((a) => !ready.includes(a));
    await (left.length ? setMeta("aside", left) : db.meta.delete("aside"));
  });
}

async function refreshSession(): Promise<string> {
  const known = await getMeta<SessionInfo>("session");
  const now = await api<{ signed_in: boolean; wipe?: boolean } & SessionInfo>(`/session${known ? `?device=${known.device_id}` : ""}`);
  if (now.wipe && known) { // an admin said this device is lost
    if ((await deviceNow()) === known.device_id) await wipe();
    throw new SignedOut();
  }
  // Another account may have signed in elsewhere in this browser: never send one user's work as another's.
  if (!now.signed_in || !known || now.user.id !== known.user.id || now.tenant.id !== known.tenant.id)
    throw new ApiError(401, "session_ended", "");
  await keepFor(known.device_id, [], () => setMeta("session", now));
  await startOver(now.device_id, now.epoch ?? "");
  return now.device_id;
}

async function syncOnce() {
  if (!(await getMeta("session"))) return;
  try {
    const device = await refreshSession();
    set({ connection: "online" });
    await push(device);
    const pulled: string[] = [];
    for (const scope of await scopes()) {
      try {
        await pull(scope, device);
        pulled.push(scope);
      } catch (why) {
        // A unit or a role that changed: the rest still syncs.
        if (!(why instanceof ApiError && why.status === 403)) throw why;
      }
    }
    await sendLost(device, pulled);
    await push(device);
    await keepFor(device, [], () => setMeta("last_sync", Date.now()));
  } catch (error) {
    if (error instanceof SignedOut) return; // someone signed out meanwhile: nothing of this sync is kept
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

/** Drops a change the server refused. Something that never reached the server goes with it. */
export async function discardRejected(item: OutboxItem): Promise<void> {
  await db.transaction("rw", db.outbox, db.entities, db.captures, async () => {
    await db.outbox.delete(item.order);
    const needed = new Set((await db.outbox.toArray()).flatMap(capturesOf)); // a corrected copy may use its picture
    await db.captures.bulkDelete(capturesOf(item).filter((id) => !needed.has(id)));
    if (item.type.endsWith(".create")) {
      const key: [EntityType, string] = [entityOf(item.type), item.entity_id];
      if (!versionOf((await db.entities.get(key))?.data)) await db.entities.delete(key);
    }
  });
}

/** Sends a refused change again as a new one, after the reason has been dealt with. `change` is what the person
 *  chose to fix: another batch for the pages, or no picture. */
export async function tryAgain(item: OutboxItem, change: { batch_id?: string; capture_id?: null } = {}): Promise<void> {
  await db.transaction("rw", db.outbox, db.entities, db.captures, async () => {
    const payload = { ...item.payload, ...change };
    const kept = capturesOf({ ...item, payload });
    await db.outbox.update(item.order, { state: "waiting", op_id: uuid7(), reason: undefined, payload });
    await db.captures.bulkDelete(capturesOf(item).filter((id) => !kept.includes(id)));
    const row = change.batch_id && (await db.entities.get(["document", item.entity_id]));
    if (row) await db.entities.put({ ...row, data: { ...(row.data as Doc), batch_id: change.batch_id! } });
  });
  requestSync();
}

export type NewClaim = Pick<Claim, "payer_id" | "payer_name" | "account_id" | "reference" | "amount" | "currency" | "paid_on" | "purpose">;
export async function createClaim(data: NewClaim, capture_id: string | null): Promise<string> {
  const id = uuid7();
  const now = new Date().toISOString();
  await db.transaction("rw", db.outbox, db.entities, async () => {
    await db.entities.put({ type: "paymentclaim", id, data: {
      ...data, id, number: 0, external_id: "", file_id: null, source: "staff", status: "submitted", reason: "", note: "",
      version: 0, created_at: now, updated_at: now } });
    await enqueue("claim.create", id, { ...data, capture_id });
  });
  requestSync();
  return id;
}

/** `camera`: these are the pages of the batch's unfinished document. It ends in the same step, so closing the app
 *  now can neither lose it nor make it twice. */
export async function createDocument(batch_id: string, captures: string[], { split = false, camera = false } = {}): Promise<void> {
  const id = uuid7();
  await db.transaction("rw", db.outbox, db.entities, db.meta, async () => {
    if (camera) {
      const { [batch_id]: _, ...others } = (await getMeta<Record<string, string[]>>("drafts")) ?? {};
      await setMeta("drafts", others);
    }
    await db.entities.put({ type: "document", id, data: {
      id, batch_id, number: 0, status: "local", external_ref: "", record: null,
      pages: captures.map((_, i) => ({ number: i + 1, file_id: null, problem: "" })) } });
    await enqueue("document.create", id, { batch_id, captures, split });
  });
  requestSync();
}

/** What the reviewer typed in a field, and what stood there when they did. */
export type Typed = Record<string, { from: string; to: string }>;

/** What they were looking at goes along, so nothing unseen is approved. */
export async function reviewDocument(doc: Doc, typed: Typed, decision: "" | "approved" | "rejected", note: string): Promise<void> {
  const seen = doc.record!.fields;
  const fields_seen = Object.fromEntries(
    seen.filter((f) => decision === "approved" || (typed[f.key] && typed[f.key]!.to !== f.value))
      .map((f) => [f.key, typed[f.key] ?? { from: f.value, to: f.value }]));
  await db.transaction("rw", db.outbox, db.entities, db.meta, async () => {
    const { [doc.id]: _, ...others } = (await getMeta<Record<string, unknown>>("typing")) ?? {};
    await setMeta("typing", others);
    // This one takes the place of a review that was refused.
    await db.outbox.where("entity_id").equals(doc.id).filter((i) => i.type === "document.review" && i.state === "rejected").delete();
    await db.entities.put({ type: "document", id: doc.id, data: {
      ...doc, status: decision || doc.status,
      record: { ...doc.record!, note, fields: seen.map((f) => ({ ...f, value: typed[f.key]?.to ?? f.value })) } } });
    await enqueue("document.review", doc.id, { fields_seen, decision, note });
  });
  requestSync();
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
  void tidyCaptures().catch(() => {});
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
