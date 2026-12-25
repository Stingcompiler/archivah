import { beforeEach, expect, test, vi } from "vitest";
import { type Conflict, db, getMeta, type Note, setMeta, wipe } from "@/lib/db";
import { OtherAccountsWork, signIn } from "@/lib/session";
import { createNote, discardRejected, getStatus, resolveConflict, runSync, seenNow, updateNote } from "@/lib/sync";
import { countItems } from "@/lib/text";
import { uuid7 } from "@/lib/uuid7";
import { FakeServer } from "./server";

let server: FakeServer;
beforeEach(async () => {
  await runSync().catch(() => {});
  await wipe();
  server = new FakeServer();
  vi.stubGlobal("fetch", server.fetch);
  await setMeta("session", server.session());
});

const note = async (id: string) => (await db.entities.get(["note", id]))?.data as Note;
const outbox = () => db.outbox.orderBy("order").toArray();
const conflicts = async () => (await db.entities.where("type").equals("syncconflict").toArray()).map((r) => r.data as Conflict);
async function edit(id: string, body: string) {
  await updateNote(id, body, await seenNow(await note(id)));
}

test("a note written offline stays on the device, then arrives once", async () => {
  server.fail = "down";
  const id = await createNote("من المخزن");
  await runSync();
  expect(getStatus().connection).toBe("offline");
  expect((await note(id)).version).toBe(0);
  expect((await outbox()).map((i) => i.state)).toEqual(["waiting"]);

  server.fail = null;
  await runSync();
  expect(await outbox()).toEqual([]);
  expect((await note(id)).version).toBe(1);
  expect(server.notes.size).toBe(1);
});

test("the confirmation survives the pull that follows it, until someone else edits", async () => {
  const id = await createNote("x");
  await runSync();
  const row = async () => (await db.entities.get(["note", id]))!;
  expect((await row()).synced_at).toBeTypeOf("number");
  server.edit(id, "theirs");
  await runSync();
  expect(await row()).toMatchObject({ data: { body: "theirs" }, synced_at: undefined });
});

test("a lost answer does not make a second note", async () => {
  server.fail = "lost";
  await createNote("مرة واحدة");
  await runSync();
  expect(server.notes.size).toBe(1);
  expect(await outbox()).toHaveLength(1); // the device cannot know yet
  server.fail = null;
  await runSync();
  expect(server.notes.size).toBe(1);
  expect(server.log).toHaveLength(1);
  expect(await outbox()).toEqual([]);
});

test("a hotel login page is not taken for the server", async () => {
  server.fail = "portal";
  await createNote("x");
  await runSync();
  expect(getStatus().connection).toBe("offline");
  expect(await outbox()).toHaveLength(1);
});

test("offline edits are sent in order and do not conflict with themselves", async () => {
  server.fail = "down";
  const id = await createNote("1");
  await edit(id, "2");
  await edit(id, "3");
  await runSync();
  server.fail = null;
  await runSync();
  expect(await note(id)).toMatchObject({ body: "3", version: 3 });
  expect(await conflicts()).toEqual([]);
});

test("more than one batch is sent completely", async () => {
  server.fail = "down";
  for (let n = 0; n < 120; n++) await createNote(String(n));
  await runSync();
  server.fail = null;
  await runSync();
  expect(server.received.map((b) => b.length)).toEqual([50, 50, 20]);
  expect(server.notes.size).toBe(120);
  expect(await outbox()).toEqual([]);
});

test("a pull does not hide a change that is still waiting", async () => {
  const id = await createNote("old");
  await runSync();
  server.edit(id, "theirs");
  const push = server.fetch;
  // The user writes while the pull is on its way.
  vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
    const answer = await push(url, init);
    if (url.includes("scope=notes") && !(await outbox()).length) {
      server.fail = "down";
      await edit(id, "mine");
    }
    return answer;
  });
  await runSync();
  expect((await note(id)).body).toBe("mine");
});

test("a conflict keeps both values until the user chooses", async () => {
  const id = await createNote("old");
  await runSync();
  const seen = await seenNow(await note(id));
  server.edit(id, "theirs");
  await runSync(); // the newer value arrives while the editor is still open on the old one
  await updateNote(id, "mine", seen);
  await runSync();
  expect((await note(id)).body).toBe("theirs");
  const [open] = await conflicts();
  expect(open).toMatchObject({ mine: "mine", server: "theirs", status: "open" });

  await resolveConflict(open!, "mine");
  await runSync();
  expect((await note(id)).body).toBe("mine");
  expect((await conflicts())[0]!.status).toBe("kept_mine");
});

test("a refused change is kept with its reason and does not stop the rest", async () => {
  server.refuse = "bad";
  server.fail = "down";
  const bad = await createNote("bad");
  await createNote("good");
  await runSync();
  server.fail = null;
  await runSync();
  const left = await outbox();
  expect(left).toMatchObject([{ state: "rejected", reason: "مرفوض", entity_id: bad }]);
  expect([...server.notes.values()].map((n) => n.body)).toEqual(["good"]);
  await discardRejected(left[0]!);
  expect(await note(bad)).toBeUndefined();
  expect(await outbox()).toEqual([]);
});

test("an ended session keeps the work on the device", async () => {
  server.signedIn = false;
  await createNote("x");
  await runSync();
  expect(getStatus().connection).toBe("signed_out");
  expect(await outbox()).toMatchObject([{ state: "waiting" }]);
  server.signedIn = true;
  await runSync();
  expect(server.notes.size).toBe(1);
});

test("work is never sent as another user", async () => {
  server.fail = "down";
  await createNote("سارة كتبتها");
  await runSync();
  server.fail = null;
  server.user = { id: "u2", name: "عمر" }; // signed in from another tab
  await runSync();
  expect(server.received).toEqual([]);

  await expect(signIn("omar", "x")).rejects.toThrow(OtherAccountsWork);
  expect(await outbox()).toHaveLength(1);
  await signIn("omar", "x", undefined, true);
  expect(await outbox()).toEqual([]);
  expect(await getMeta("session")).toMatchObject({ user: { id: "u2" } });
});

test("calls during a sync are joined into one after it", async () => {
  await Promise.all([createNote("1"), createNote("2"), createNote("3")]);
  await Promise.all([runSync(), runSync(), runSync()]);
  expect(await outbox()).toEqual([]);
  expect(server.notes.size).toBe(3);
});

test("uuid7 is valid and ordered by time", () => {
  const ids = [1_700_000_000_000, 1_700_000_000_001, 1_800_000_000_000].map((t) => uuid7(t));
  expect([...ids].sort()).toEqual(ids);
  for (const id of ids) expect(id).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
});

test("counts follow Arabic grammar", () => {
  expect([1, 2, 5, 12, 100].map(countItems)).toEqual(["عنصر واحد", "عنصران", "5 عناصر", "12 عنصراً", "100 عنصر"]);
});

test("a device that was only signed out keeps its work, and a lost one erases itself", async () => {
  server.fail = "down";
  await createNote("على هاتف ضائع");
  await runSync();
  Object.assign(server, { fail: null, signedIn: false, lost: "another" });
  await runSync();
  expect(getStatus().connection).toBe("signed_out");
  expect(await outbox()).toHaveLength(1);

  server.lost = "d1";
  await runSync();
  expect(await Promise.all(db.tables.map((t) => t.count()))).toEqual(db.tables.map(() => 0));
  expect(server.notes.size).toBe(0);
});

test("the order to erase does not reach whoever signed in meanwhile", async () => {
  Object.assign(server, { signedIn: false, lost: "d1" });
  const fetch = server.fetch;
  vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
    const answer = await fetch(url, init);
    await setMeta("session", { ...server.session(), device_id: "d2" });
    return answer;
  });
  await runSync();
  expect(await getMeta<{ device_id: string }>("session")).toMatchObject({ device_id: "d2" });
});
