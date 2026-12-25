/** What the review of phases 2 to 6 found, on the real modules with a server made here. */
import { beforeEach, expect, test, vi } from "vitest";
import { followBatch, keepUnsaved, setDraft, unsavedOf } from "@/lib/batches";
import { type Claim, db, type Doc, getMeta, setMeta, wipe } from "@/lib/db";
import { OtherAccountsWork, signIn, signOut, unsentAfterTrying } from "@/lib/session";
import { createClaim, createDocument, discardRejected, followed, type NewClaim, reviewDocument, runSync, tryAgain } from "@/lib/sync";
import { FakeServer } from "./server";

let server: FakeServer;
const outbox = () => db.outbox.orderBy("order").toArray();
const CLAIM: NewClaim = { payer_id: "1", payer_name: "أ", account_id: null, reference: "12345678", amount: 100, currency: "SDG",
                          paid_on: "2026-12-01", purpose: "" };
const capture = (id: string, purpose: "" | "document" = "document") =>
  db.captures.add({ id, purpose, data: new ArrayBuffer(4), type: "image/jpeg", created_at: Date.now(), uploaded: false, sent: 0 });
const doc = (value = "1", more: Partial<Doc> = {}): Doc => ({
  id: "d", batch_id: "b", number: 1, status: "needs_review", external_ref: "", pages: [],
  record: { id: "r", version: 1, template_version: null, note: "", lease: null, fields: ["x", "y"].map((key) =>
    ({ key, label: key, type: "text", page: 1, box: null, read_value: value, second_value: "", value, flag: "" })) as never },
  ...more });

beforeEach(async () => {
  vi.unstubAllGlobals();
  await runSync().catch(() => {});
  await wipe();
  server = new FakeServer();
  vi.stubGlobal("fetch", server.fetch);
  await setMeta("session", server.session());
});

test("an answer that arrives after signing out is not kept for the next person", async () => {
  server.edit = server.edit.bind(server);
  server.notes.set("n", { id: "n", body: "سر المؤسسة أ", version: 1, author: "", created_at_device: "", updated_at: "" });
  server.log.push({ scope: "notes", type: "note", id: "n" });
  let asked = () => {}, go = () => {};
  const pulling = new Promise<void>((done) => { asked = done; }), slow = new Promise<void>((done) => { go = done; });
  vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
    if (url.includes("scope=notes")) { asked(); await slow; }
    return server.fetch(url, init);
  });
  const sync = runSync();
  await pulling;
  await signOut();
  go();
  await sync;
  expect(await db.entities.count()).toBe(0);
  expect(await getMeta("since:notes")).toBeUndefined();
  expect(await getMeta("session")).toBeUndefined();
});

test("whatever is left without a session is wiped at sign-in", async () => {
  await db.meta.delete("session");
  await setMeta("since:notes", 900);
  await signIn("b", "x");
  expect(await getMeta("since:notes")).toBeUndefined();
  expect(await getMeta("client_id")).toBeTypeOf("string");
});

test("pages of an unfinished document count as unsent work", async () => {
  await capture("p1");
  await setDraft("b", ["p1"]);
  expect(await unsentAfterTrying()).toBe(1);
  server.user = { id: "u2", name: "آخر" };
  await expect(signIn("b", "x")).rejects.toBeInstanceOf(OtherAccountsWork);
  expect(await db.captures.count()).toBe(1);
});

test("a finished document takes its pages out of the draft in one step", async () => {
  await setDraft("b", ["p1", "p2"]);
  await setDraft("other", ["p3"]);
  await createDocument("b", ["p1", "p2"], { camera: true });
  expect(await getMeta("drafts")).toEqual({ other: ["p3"] });
  await createDocument("other", ["pdf"]); // a file sent to the same batch is not the camera's document
  expect(await getMeta("drafts")).toEqual({ other: ["p3"] });
});

test("only the pages wait for Wi-Fi", async () => {
  vi.stubGlobal("navigator", { connection: { type: "cellular" } });
  for (let i = 0; i < 11; i++) await capture(`p${i}`);
  await createDocument("b", Array.from({ length: 11 }, (_, i) => `p${i}`));
  await createClaim(CLAIM, null);
  await runSync();
  await runSync();
  expect(server.received.flat().map((o) => o.type)).toContain("claim.create");
  expect((await outbox()).map((i) => [i.type, i.state])).toContainEqual(["document.create", "waiting"]);
});

test("refused pages go to another batch, and a refused claim goes without its picture", async () => {
  server.fail = "down";
  await capture("p1");
  await capture("c1", "");
  await createDocument("b", ["p1"]);
  await createClaim(CLAIM, "c1");
  await runSync();
  await db.outbox.toCollection().modify({ state: "rejected", reason: "x" });
  const [pages, claim] = await outbox();
  await tryAgain(pages!, { batch_id: "b2" });
  await tryAgain(claim!, { capture_id: null });
  const [now, then] = await outbox();
  expect(now).toMatchObject({ state: "waiting", payload: { batch_id: "b2", captures: ["p1"] } });
  expect(now!.op_id).not.toBe(pages!.op_id);
  expect(((await db.entities.get(["document", pages!.entity_id]))!.data as Doc).batch_id).toBe("b2");
  expect(then).toMatchObject({ payload: { capture_id: null, reference: "12345678" } });
  expect(await db.captures.toCollection().primaryKeys()).toEqual(["p1"]);
});

test("a corrected claim keeps the picture of the refused one", async () => {
  server.fail = "down";
  await capture("c1", "");
  const first = await createClaim(CLAIM, "c1");
  await db.outbox.toCollection().modify({ state: "rejected" });
  const [refused] = await outbox();
  await createClaim({ ...CLAIM, reference: "99995678" }, "c1");
  await discardRejected(refused!);
  expect(await db.captures.count()).toBe(1);
  expect(await db.entities.get(["paymentclaim", first])).toBeUndefined();
  expect((await db.entities.toArray()).map((r) => (r.data as Claim).reference)).toEqual(["99995678"]);
});

test("a review says what the person saw when they typed, not what came later", async () => {
  server.fail = "down";
  await db.entities.put({ type: "document", id: "d", data: doc("newer") });
  await reviewDocument(doc("newer"), { x: { from: "older", to: "mine" } }, "approved", "");
  expect((await outbox())[0]!.payload.fields_seen).toEqual({ x: { from: "older", to: "mine" }, y: { from: "newer", to: "newer" } });
});

test("typing survives leaving, and a refused review comes back with its values", async () => {
  server.fail = "down";
  await keepUnsaved({ id: "d", typed: { x: { from: "1", to: "2" } }, note: "سبب" });
  expect(await unsavedOf("d")).toEqual({ id: "d", typed: { x: { from: "1", to: "2" } }, note: "سبب" });
  await reviewDocument(doc(), { x: { from: "1", to: "2" } }, "approved", "");
  expect((await unsavedOf("d")).typed).toEqual({}); // sent: nothing is left to restore
  await db.outbox.toCollection().modify({ state: "rejected" });
  expect((await unsavedOf("d")).typed).toEqual({ x: { from: "1", to: "2" } });
  await reviewDocument(doc(), { x: { from: "1", to: "3" } }, "", "");
  expect(await outbox()).toHaveLength(1); // the new one took its place
});

test("records held for this device are not dropped to make room", async () => {
  const lease = { device_id: "d1", user: "سارة", expires_at: new Date(Date.now() + 3_600_000).toISOString() };
  const held = doc("1", { batch_id: "held" });
  await db.entities.put({ type: "document", id: "d", data: { ...held, record: { ...held.record!, lease } } });
  for (const id of ["held", "1", "2", "3", "4", "5", "6"]) await followBatch(id);
  expect(await followed()).toContain("held");
  expect(await db.entities.count()).toBe(1);
  expect(await followed()).toHaveLength(6);
});
