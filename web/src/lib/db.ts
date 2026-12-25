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
export interface EntityData {
  note: Note;
  syncconflict: Conflict;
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
  type: "note.create" | "note.update" | "conflict.resolve";
  entity_id: string;
  payload: Record<string, unknown>;
  created_at_device: string;
  state: "waiting" | "sending" | "rejected";
  reason?: string;
}
export interface SessionInfo {
  user: { id: string; name: string };
  tenant: { id: string; name: string };
  device_id: string;
  role: string;
  can_write: boolean;
  features: string[];
  csrf_token: string;
}

/** What is on this device (ARCHITECTURE 4.3). `captures` joins with the camera screens. */
class LocalDb extends Dexie {
  outbox!: EntityTable<OutboxItem, "order">;
  entities!: Table<EntityRow, [EntityType, string]>;
  meta!: Table<{ key: string; value: unknown }, string>;

  constructor() {
    super("archivah");
    this.version(1).stores({ outbox: "++order, op_id, entity_id", entities: "[type+id], type", meta: "key" });
  }
}
export const db = new LocalDb();

export async function getMeta<T>(key: string): Promise<T | undefined> {
  return (await db.meta.get(key))?.value as T | undefined;
}
export const setMeta = (key: string, value: unknown) => db.meta.put({ key, value });

export const pendingItems = () => db.outbox.orderBy("order").filter((i) => i.state !== "rejected").toArray();

/** Signing out leaves nothing of the organisation on the device. */
export const wipe = () =>
  db.transaction("rw", db.outbox, db.entities, db.meta, async () => {
    await Promise.all([db.outbox.clear(), db.entities.clear(), db.meta.clear()]);
  });
