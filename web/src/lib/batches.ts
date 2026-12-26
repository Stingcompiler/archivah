import { api, Unreachable } from "./api";
import { capturesOf, keepCapture } from "./captures";
import { db, deviceNow, type Doc, type DocField, getMeta, keepFor, type SessionInfo, setMeta } from "./db";
import type { TemplateField } from "./fields";
import { createDocument, followed, runSync, type Typed } from "./sync";

export interface Batch {
  id: string; name: string; mode: "extract" | "convert" | "mixed"; status: "open" | "completed"; created_at: string;
  template: { id: string; name: string } | null;
  documents_total: number; reading: number; to_review: number; approved: number; rejected: number;
}
export interface Template {
  id: string; name: string; ready: string; version: number; active: boolean; sample_id: string | null; fields: TemplateField[];
}
/** A ready type. `used`: the organisation has its own copy, or closed it. */
export interface ReadyType { key: string; name: string; fields: TemplateField[]; used: boolean }
export const typeOf = (b: Batch) =>
  b.template?.name ?? (b.mode === "mixed" ? "أنواع مختلفة" : "تحويل إلى نص");
export const templateOf = (doc: Doc, batch: Batch | undefined) => (doc.template === undefined ? batch?.template : doc.template);

/** The batch for papers nobody sorted. Without a network, the one this device used last. */
export async function inbox(): Promise<string> {
  const device = await deviceNow();
  try {
    const batch = await api<Batch>("/inbox", { method: "POST" });
    await keepFor(device, [db.lists, db.meta], async () => {
      await db.lists.put({ path: `/batches/${batch.id}`, data: { batch }, at: Date.now() });
      await setMeta("inbox", batch.id);
    });
    return batch.id;
  } catch (why) {
    const last = why instanceof Unreachable ? await getMeta<string>("inbox") : undefined;
    if (last) return last;
    throw why;
  }
}

/** Every file is a document, or with `split` every page of it. */
export async function addFiles(batch: string, files: File[], split: boolean): Promise<void> {
  for (const file of files) await createDocument(batch, [await keepCapture(file, "document")], { split });
}

export const isItems = (f: { type: DocField["type"] }) => f.type === "items";

/** How many batches keep their records on the device. */
const KEPT = 5;

async function waitingFor(): Promise<Set<string>> {
  return new Set((await db.outbox.toArray()).map((i) => i.entity_id));
}

/** Brings this batch's records to the device and keeps them current. The oldest opened batch makes room. */
export async function followBatch(id: string): Promise<void> {
  const now = await followed();
  if (now[0] === id) return void runSync();
  const next = [id, ...now.filter((b) => b !== id)];
  const waiting = await waitingFor();
  const session = await getMeta<SessionInfo>("session");
  for (const old of next.slice(KEPT)) {
    const docs = (await db.entities.where("type").equals("document").toArray()).filter((r) => (r.data as Doc).batch_id === old);
    // Unsent work keeps its batch, and so do records taken for reviewing without a network.
    if (docs.some((d) => waiting.has(d.id) || (session && heldHere(d.data as Doc, session)))) continue;
    await db.transaction("rw", db.entities, db.pictures, db.meta, async () => {
      await db.entities.bulkDelete(docs.map((d) => ["document", d.id] as [("document"), string]));
      await db.pictures.where("batch_id").equals(old).delete();
      await db.meta.delete(`since:batch:${old}`);
    });
    next.splice(next.indexOf(old), 1);
  }
  await setMeta("batches", next);
  void runSync();
}

/** A record the server just described, unless this device has a newer change of its own on the way. */
export async function putDoc(doc: Doc, device: string | undefined): Promise<void> {
  await keepFor(device, [db.outbox, db.entities], async () => {
    if (!(await db.outbox.where("entity_id").equals(doc.id).filter((i) => i.state !== "rejected").count()))
      await db.entities.put({ type: "document", id: doc.id, data: doc });
  });
}

async function keep(path: string, device: string | undefined): Promise<void> {
  const data = await api(path);
  await keepFor(device, [db.lists], () => db.lists.put({ path, data, at: Date.now() }));
}
export const templatePath = (id: string, version: number | null) => `/templates/${id}?version=${version ?? ""}`;

async function keepPicture(batch_id: string, file_id: string, device: string | undefined): Promise<void> {
  if (await db.pictures.get(file_id)) return;
  const { url } = await api<{ url: string }>(`/files/${file_id}/link`);
  const answer = await fetch(url).catch((cause) => { throw new Unreachable("no answer", { cause }); });
  if (!answer.ok) throw new Unreachable("no picture");
  const data = await answer.arrayBuffer();
  await keepFor(device, [db.pictures], () => db.pictures.put({ id: file_id, batch_id, data }));
}

/** Holds records for this device and brings all that reviewing them needs: values, rules and pictures (A6). */
export async function takeForOffline(batch: Batch, count: number, onDone: (done: number, all: number) => void): Promise<number> {
  const device = await deviceNow();
  const { documents } = await api<{ documents: Doc[] }>(`/batches/${batch.id}/lease`, { method: "POST", body: { count } });
  for (const doc of documents) await putDoc(doc, device);
  await keep(`/batches/${batch.id}`, device);
  const rules = documents.map((d) => ({ of: templateOf(d, batch), version: d.record!.template_version }));
  for (const path of new Set(rules.flatMap(({ of, version }) => (of && version ? [templatePath(of.id, version)] : []))))
    await keep(path, device);
  const pictures = documents.flatMap((d) => d.pages.map((p) => p.file_id)).filter((f) => f !== null);
  let done = 0;
  onDone(0, pictures.length);
  for (const file of pictures) {
    await keepPicture(batch.id, file, device);
    onDone(++done, pictures.length);
  }
  return documents.length;
}

/** Pictures of records that were decided have no more use here. */
export async function tidyPictures(): Promise<void> {
  const open = new Set((await db.entities.where("type").equals("document").toArray())
    .map((r) => r.data as Doc).filter((d) => d.status === "needs_review").flatMap((d) => d.pages.map((p) => p.file_id)));
  await db.pictures.filter((p) => !open.has(p.id)).delete();
}

export const heldHere = (doc: Doc, session: SessionInfo) =>
  Boolean(doc.record?.lease && doc.record.lease.device_id === session.device_id && new Date(doc.record.lease.expires_at) > new Date());
export const heldElsewhere = (doc: Doc, session: SessionInfo) =>
  Boolean(doc.record?.lease && doc.record.lease.device_id !== session.device_id && new Date(doc.record.lease.expires_at) > new Date());

/** The next one to look at: flagged ones first, and never one that someone else holds. */
export function nextToReview(docs: Doc[], session: SessionInfo, after: string, onlyHeld: boolean): Doc | undefined {
  const flagged = (d: Doc) => d.record!.fields.filter((f) => f.flag).length;
  return docs.filter((d) => d.id !== after && d.status === "needs_review" && d.record && !heldElsewhere(d, session)
    && (!onlyHeld || heldHere(d, session))).sort((a, b) => flagged(b) - flagged(a) || a.number - b.number)[0];
}

/** Pages accepted by the camera for a document that is not finished. They survive closing the app. */
export async function draftOf(batch: string): Promise<string[]> {
  return (await getMeta<Record<string, string[]>>("drafts"))?.[batch] ?? [];
}
export const setDraft = (batch: string, captures: string[]) =>
  db.transaction("rw", db.meta, async () => {
    const all = (await getMeta<Record<string, string[]>>("drafts")) ?? {};
    if (captures.length) all[batch] = captures; else delete all[batch];
    await setMeta("drafts", all);
  });

/** What was typed in a record and not saved: the last visit's, or what the server refused. */
export interface Unsaved { id: string; typed: Typed; note: string }
export async function unsavedOf(id: string): Promise<Unsaved> {
  const left = (await getMeta<Record<string, Omit<Unsaved, "id">>>("typing"))?.[id];
  if (left) return { id, ...left };
  const refused = await db.outbox.where("entity_id").equals(id)
    .filter((i) => i.type === "document.review" && i.state === "rejected").last();
  const { fields_seen = {}, note = "" } = (refused?.payload ?? {}) as { fields_seen?: Typed; note?: string };
  return { id, note, typed: Object.fromEntries(Object.entries(fields_seen).filter(([, v]) => v.from !== v.to)) };
}
export const keepUnsaved = ({ id, typed, note }: Unsaved) =>
  db.transaction("rw", db.meta, async () => {
    const all = (await getMeta<Record<string, unknown>>("typing")) ?? {};
    delete all[id];
    // The newest fifty. The rest were left long ago.
    await setMeta("typing", Object.fromEntries([...Object.entries(all).slice(-49), [id, { typed, note }]]));
  });

/** The pictures this device still has for a document that has not left it. */
export async function localPages(doc_id: string): Promise<ArrayBuffer[]> {
  const item = await db.outbox.where("entity_id").equals(doc_id).filter((i) => i.type === "document.create").first();
  const found = item ? await db.captures.bulkGet(capturesOf(item)) : [];
  return found.filter((c) => c?.type.startsWith("image/")).map((c) => c!.data);
}
