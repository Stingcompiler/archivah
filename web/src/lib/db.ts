import Dexie, { type EntityTable, type Table } from "dexie";

export interface Note {
  id: string;
  body: string;
  version: number; // 0 until the server has it
  author: string;
  created_at_device: string;
  updated_at: string;
}
export interface Conflict {
  id: string;
  entity_type: string;
  entity_id: string;
  field: string;
  mine: string;
  server: string;
  status: "open" | "kept_mine" | "took_server" | "superseded";
  version: number;
  created_at: string;
}
export interface Claim {
  id: string;
  number: number; // 0 until the server gives one
  payer_id: string;
  payer_name: string;
  account_id: string | null;
  reference: string;
  amount: number; // smallest unit (I7)
  currency: string;
  paid_on: string;
  purpose: string;
  external_id: string;
  file_id: string | null;
  source: string;
  status: "submitted" | "awaiting_statement" | "matched" | "needs_review" | "confirmed" | "rejected" | "reversed";
  reason: string;
  note: string;
  version: number;
  created_at: string;
  updated_at: string;
}
export interface DocField {
  key: string;
  label: string;
  type: "text" | "number" | "date" | "choice" | "items";
  value: string;
  read_value: string;
  second_value: string;
  flag: "" | "not_read" | "rule" | "engines_differ" | "low_score" | "sum" | "mixed" | "guess";
  page: number | null;
  box: [number, number, number, number] | null; // shares of the page: left, top, width, height
}
export interface Doc {
  id: string;
  batch_id: string;
  number: number; // 0 until the server gives one
  status: "local" | "reading" | "needs_review" | "approved" | "rejected";
  /** Its type. null: its text is what is reviewed. Missing in a copy kept before each document had its own. */
  template?: { id: string; name: string } | null;
  external_ref: string;
  pages: { number: number; file_id: string | null; problem: string }[];
  record: {
    id: string;
    version: number;
    template_version: number | null;
    note: string;
    lease: { device_id: string; user: string; expires_at: string } | null;
    fields: DocField[];
  } | null;
}
export interface EntityData {
  note: Note;
  syncconflict: Conflict;
  paymentclaim: Claim;
  document: Doc;
}
export type EntityType = keyof EntityData;
export interface EntityRow<T extends EntityType = EntityType> {
  type: T;
  id: string;
  data: EntityData[T];
  synced_at?: number; // when the server confirmed this device's own change
}
export interface OutboxItem {
  order: number;
  op_id: string;
  type: "note.create" | "note.update" | "conflict.resolve" | "claim.create" | "document.create" | "document.review";
  entity_id: string;
  payload: Record<string, unknown>;
  created_at_device: string;
  state: "waiting" | "sending" | "rejected";
  reason?: string;
}
export interface SessionInfo {
  user: { id: string; name: string };
  tenant: { id: string; name: string; kind: "organisation" | "individual" };
  device_id: string;
  role: string;
  can_write: boolean;
  halted: boolean;
  epoch: string; // changes when the server came back from a backup
  features: string[];
  csrf_token: string;
}

/** A picture or file taken here. It stays until the change that uses it has reached the server. */
export interface Capture {
  id: string; // also the upload's idempotency key: a repeated upload is the same upload
  purpose: "" | "document";
  data: ArrayBuffer; // not a Blob: WebKit refuses to keep those in a private window
  type: string;
  created_at: number;
  uploaded: boolean;
  sent: number; // bytes the server has
}

/** What is on this device (ARCHITECTURE 4.3). */
class LocalDb extends Dexie {
  outbox!: EntityTable<OutboxItem, "order">;
  entities!: Table<EntityRow, [EntityType, string]>;
  captures!: EntityTable<Capture, "id">;
  /** Page pictures brought here for reviewing without a network. */
  pictures!: Table<{ id: string; batch_id: string; data: ArrayBuffer }, string>;
  /** The last answer of each work list, for looking without a network. Never bank rows (R13). */
  lists!: Table<{ path: string; data: unknown; at: number }, string>;
  meta!: Table<{ key: string; value: unknown }, string>;

  constructor() {
    super("archivah");
    this.version(1).stores({ outbox: "++order, op_id, entity_id", entities: "[type+id], type", meta: "key" });
    this.version(2).stores({ captures: "id", pictures: "id, batch_id", lists: "path" });
  }
}
export const db = new LocalDb();

export async function getMeta<T>(key: string): Promise<T | undefined> {
  return (await db.meta.get(key))?.value as T | undefined;
}
export const setMeta = (key: string, value: unknown) => db.meta.put({ key, value });

export const pendingItems = () => db.outbox.orderBy("order").filter((i) => i.state !== "rejected").toArray();

/** An answer that was on its way when someone signed out. The next person must not find it here. */
export class SignedOut extends Error {}
export const deviceNow = async () => (await getMeta<SessionInfo>("session"))?.device_id;
/** Writes what the server said, only while the sign-in that asked for it is still the one on this device. */
export function keepFor<T>(device: string | undefined, tables: Table[], write: () => Promise<T>): Promise<T> {
  return db.transaction("rw", [...tables, db.meta], async () => {
    if (!device || (await deviceNow()) !== device) throw new SignedOut();
    return write();
  });
}

/** Work here that the server does not have: waiting changes, documents photographed and not finished, and what a
 *  restored server may have lost. */
export const unsent = async () =>
  (await db.outbox.count()) + ((await getMeta<unknown[]>("aside"))?.length ?? 0) + Object.keys((await getMeta<Record<string, string[]>>("drafts")) ?? {}).length;

/** Signing out leaves nothing of the organisation on the device. */
export const wipe = () =>
  db.transaction("rw", db.tables, async () => { await Promise.all(db.tables.map((t) => t.clear())); });
