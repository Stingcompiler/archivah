/** The server comes back from a backup while devices hold what was done after it. */
import { beforeEach, expect, test, vi } from "vitest";
import { type Claim, db, getMeta, type Note, setMeta, unsent, wipe } from "@/lib/db";
import { createClaim, createNote, runSync } from "@/lib/sync";
import { FakeServer } from "./server";

let server: FakeServer;
const bodies = async () => (await db.entities.where("type").equals("note").toArray()).map((r) => (r.data as Note).body).sort();
const claim = (reference: string) => createClaim({ payer_id: "1", payer_name: "أ", account_id: null, reference, amount: 100,
  currency: "SDG", paid_on: "2026-12-01", purpose: "" }, null);
const theirs = (id: string, body: string) => {
  server.notes.set(id, { id, body, version: 1, author: "عمر", created_at_device: "", updated_at: "" });
  server.log.push({ scope: "notes", type: "note", id });
};

beforeEach(async () => {
  vi.unstubAllGlobals();
  await runSync().catch(() => {});
  await wipe();
  server = new FakeServer();
  server.features = ["payments"];
  vi.stubGlobal("fetch", server.fetch);
  await setMeta("session", server.session());
});

test("changes made after the restore are seen, though their numbers were used before", async () => {
  await createNote("old");
  await runSync();
  const restore = server.backup();
  theirs("n1", "lost");
  await runSync();
  expect(await getMeta("since:notes")).toBe(2);
  restore("e1");
  theirs("n2", "new"); // the server gives it number 2, which this device has "seen"
  await runSync();
  expect(await bodies()).toEqual(["new", "old"]); // and what others lost is not kept as if the server had it
});

test("what only this device still has goes back to the server, once", async () => {
  await claim("11115678");
  await runSync();
  const restore = server.backup();
  await claim("22225678");
  await createNote("mine");
  await runSync();
  restore("e1");
  expect(server.claims.size).toBe(1);
  await runSync();
  await runSync();
  expect([...server.claims.values()].map((c) => c.reference)).toEqual(["11115678", "22225678"]);
  expect([...server.notes.values()].map((n) => n.body)).toEqual(["mine"]);
  expect(await db.outbox.count()).toBe(0);
  expect(await getMeta("aside")).toBeUndefined();
  const shown = (await db.entities.where("type").equals("paymentclaim").toArray()).map((r) => r.data as Claim);
  expect(shown.map((c) => c.version)).toEqual([1, 1]);
});

test("a cut in the middle loses nothing, and it counts as unsent", async () => {
  const restore = server.backup();
  await claim("33335678");
  await runSync();
  restore("e1");
  vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
    if (url.includes("scope=claims")) throw new TypeError("network");
    return server.fetch(url, init);
  });
  await runSync();
  expect(server.claims.size).toBe(0);
  expect(await unsent()).toBe(1);
  vi.stubGlobal("fetch", server.fetch);
  await runSync();
  expect([...server.claims.values()].map((c) => c.reference)).toEqual(["33335678"]);
  expect(await unsent()).toBe(0);
});

test("a change waiting on the device is still sent, and its picture is uploaded again", async () => {
  const restore = server.backup();
  await db.captures.add({ id: "p", purpose: "document", data: new ArrayBuffer(4), type: "image/jpeg", created_at: Date.now(), uploaded: true, sent: 4 });
  server.fail = "down";
  await createNote("waiting");
  await runSync();
  server.fail = null;
  restore("e1");
  await runSync();
  expect([...server.notes.values()].map((n) => n.body)).toEqual(["waiting"]);
  expect(await db.captures.get("p")).toMatchObject({ uploaded: false, sent: 0 });
});

test("a server that was never restored starts nothing over", async () => {
  await createNote("x");
  await runSync();
  const received = server.received.length;
  await runSync();
  expect(server.received).toHaveLength(received);
  expect(await getMeta("since:notes")).toBe(1);
});
