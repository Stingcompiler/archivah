import { api } from "./api";
import { type Capture, db, getMeta, type OutboxItem } from "./db";
import { shrink } from "./shrink";
import { uuid7 } from "./uuid7";

export const MOST_CAPTURES = 200;
/** Pages of one photographed document. The server takes no more. */
export const MOST_PAGES = 50;

export class DeviceFull extends Error {}

/** The captures a waiting change needs on the server first. */
export function capturesOf(item: OutboxItem): string[] {
  const { capture_id, captures } = item.payload as { capture_id?: string | null; captures?: string[] };
  return captures ?? (capture_id ? [capture_id] : []);
}

export async function keepCapture(file: Blob, purpose: Capture["purpose"]): Promise<string> {
  const { usage = 0, quota = 0 } = (await navigator.storage?.estimate?.().catch(() => undefined)) ?? {};
  if ((await db.captures.count()) >= MOST_CAPTURES || (quota && usage / quota > 0.95))
    throw new DeviceFull();
  const smaller = await shrink(file);
  const id = uuid7();
  await db.captures.add({ id, purpose, data: await smaller.arrayBuffer(), type: smaller.type, created_at: Date.now(),
                          uploaded: false, sent: 0 });
  return id;
}

async function sha256(data: ArrayBuffer): Promise<string> {
  const mark = new Uint8Array(await crypto.subtle.digest("SHA-256", data));
  return Array.from(mark, (b) => b.toString(16).padStart(2, "0")).join("");
}

interface Upload { id: string; part_size: number; parts: number; received: number[]; file_id: string | null }

/** Sends the parts the server does not have yet, so a cut in the middle goes on from there. */
async function send(data: ArrayBuffer, purpose: string, key: string, onSent?: (bytes: number) => void): Promise<string> {
  const upload = await api<Upload>("/uploads", {
    method: "POST", key, body: { size: data.byteLength, sha256: await sha256(data), purpose } });
  if (upload.file_id) return upload.file_id;
  const have = new Set(upload.received);
  for (let n = 0; n < upload.parts; n++) {
    if (!have.has(n))
      await api(`/uploads/${upload.id}/parts/${n}`, {
        method: "PUT", raw: data.slice(n * upload.part_size, (n + 1) * upload.part_size) });
    onSent?.(Math.min(data.byteLength, (n + 1) * upload.part_size));
  }
  return (await api<Upload>(`/uploads/${upload.id}/complete`, { method: "POST" })).file_id!;
}

const going = new Map<string, Promise<string>>();
/** Sends a kept capture. The sync and the form that is reading it may both ask: it goes once. */
export function uploadCapture(id: string): Promise<string> {
  const now = going.get(id);
  if (now) return now;
  const work = (async () => {
    const capture = await db.captures.get(id);
    if (!capture) throw new Error("no such capture");
    const file_id = await send(capture.data, capture.purpose, id, (sent) => void db.captures.update(id, { sent }));
    await db.captures.update(id, { uploaded: true });
    return file_id;
  })().finally(() => going.delete(id));
  going.set(id, work);
  return work;
}

/** Sends a file straight away and keeps no copy: bank statements never stay on a device (R13). */
export const uploadNow = async (file: Blob, purpose: "table" | "document", onSent?: (share: number) => void) => {
  const data = await file.arrayBuffer();
  const key = uuid7();
  return { file_id: await send(data, purpose, key, (sent) => onSent?.(sent / data.byteLength)), capture_id: key };
};

/** Pictures of a form that was left without saving. Drafts and waiting changes keep theirs. */
export async function tidyCaptures(): Promise<void> {
  const needed = new Set((await db.outbox.toArray()).flatMap(capturesOf));
  for (const id of Object.values((await getMeta<Record<string, string[]>>("drafts")) ?? {}).flat()) needed.add(id);
  const form = (await getMeta<{ capture?: string }>("claim_draft"))?.capture;
  if (form) needed.add(form);
  await db.captures.filter((c) => !needed.has(c.id) && c.created_at < Date.now() - 3_600_000).delete();
}
