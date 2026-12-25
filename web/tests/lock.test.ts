/** The lock of a shared phone, on its real module. The screen itself is in e2e/lock.spec.ts. */
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { db, getMeta, setMeta, wipe } from "@/lib/db";
import { digits, getLock, lockNow, passwordGiven, startLock, stopLock, unlock, watchLock, weakness } from "@/lib/lock";

const MINUTE = 60_000;
let handlers: Record<string, () => void>, store: Map<string, string>, page: { visibilityState: string }, stop: () => void;
const start = async () => { stop = watchLock(); await vi.waitFor(() => expect(getLock().ready).toBe(true)); };
const locked = (is: boolean) => vi.waitFor(() => expect(getLock().locked).toBe(is));
const kept = () => getMeta<{ locked: boolean; wrong: number; until: number }>("lock");
/** The clock alone moves: a sleeping phone runs no timers. */
let shift = 0;
const real = Date.now;

beforeEach(async () => {
  await wipe();
  handlers = {}; store = new Map(); page = { visibilityState: "visible" }; shift = 0;
  const on = (name: string, run: () => void) => { handlers[name] = run; };
  vi.stubGlobal("addEventListener", on);
  vi.stubGlobal("removeEventListener", () => {});
  vi.stubGlobal("document", Object.assign(page, { addEventListener: on, removeEventListener: () => {} }));
  vi.stubGlobal("localStorage", { getItem: (k: string) => store.get(k) ?? null, setItem: (k: string, v: string) => store.set(k, v) });
  vi.spyOn(Date, "now").mockImplementation(() => real() + shift);
  await start();
  await vi.waitFor(() => expect(getLock().on).toBe(false));
});
afterEach(() => { stop(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });

async function on(code = "2580", minutes = 5) {
  await startLock(code, minutes);
  await vi.waitFor(() => expect(getLock().on).toBe(true));
}

test("it locks after the chosen time without a touch, and the late touch does not count", async () => {
  await on();
  shift = 4 * MINUTE;
  handlers.pointerdown!();
  shift = 8 * MINUTE;
  handlers.pointerdown!();
  expect(getLock().locked).toBe(false);
  shift = 13 * MINUTE + 1;
  handlers.pointerdown!(); // whoever wakes the phone
  expect(getLock().locked).toBe(true);
  await vi.waitFor(async () => expect((await kept())!.locked).toBe(true));
});

test("closing the app does not open it, and a time that passed while it was closed counts", async () => {
  await on();
  await lockNow();
  stop();
  await start();
  await locked(true);
  expect(await unlock("2580")).toEqual({ ok: true });
  await locked(false);
  stop();
  shift = 6 * MINUTE;
  await start();
  await locked(true);
  await vi.waitFor(async () => expect((await kept())!.locked).toBe(true));
});

test("a clock that was put back, or a cleared mark of activity, opens nothing", async () => {
  await on();
  shift = -60 * MINUTE;
  handlers.pageshow!();
  await locked(true);
  await unlock("2580");
  await locked(false);
  store.clear();
  handlers.pageshow!();
  await locked(true);
});

test("it is out of sight while another app is in front", async () => {
  await on();
  page.visibilityState = "hidden";
  handlers.visibilitychange!();
  expect(getLock()).toMatchObject({ covered: true, locked: false });
  page.visibilityState = "visible";
  handlers.visibilitychange!();
  expect(getLock()).toMatchObject({ covered: false, locked: false });
});

test("wrong codes are counted across closing, and wait longer each time", async () => {
  await on();
  await lockNow();
  for (let i = 0; i < 4; i++) expect(await unlock("0000")).toEqual({ ok: false, wait: 0 });
  const fifth = await unlock("0000");
  expect(fifth.ok || fifth.wait).toBeGreaterThan(29_000);
  stop();
  await start();
  expect(await unlock("2580")).toMatchObject({ ok: false }); // the right one is not heard now either
  expect((await kept())!.wrong).toBe(5);
  shift = 31_000;
  const sixth = await unlock("0000");
  expect(sixth.ok || sixth.wait).toBeGreaterThan(59_000);
  shift = 120_000;
  expect(await unlock("٢٥٨٠")).toEqual({ ok: true }); // from an Arabic keyboard
  expect(await kept()).toMatchObject({ wrong: 0, until: 0, locked: false });
});

test("many tries at once count as many", async () => {
  await on();
  await lockNow();
  const answers = await Promise.all(Array.from({ length: 12 }, (_, i) => unlock(String(3000 + i))));
  expect(answers.some((a) => a.ok)).toBe(false);
  expect((await kept())!.wrong).toBe(5); // the rest were not heard
});

test("stopping it needs the code", async () => {
  await on();
  expect(await stopLock("1470")).toMatchObject({ ok: false });
  expect(await kept()).toBeDefined();
  expect(await stopLock("2580")).toEqual({ ok: true });
  await vi.waitFor(() => expect(getLock().on).toBe(false));
});

test("the password removes a lock that is closed, and leaves an open one", async () => {
  await on();
  await passwordGiven();
  expect(await kept()).toBeDefined();
  await setMeta("since:notes", 5);
  await lockNow();
  await passwordGiven();
  expect(await kept()).toBeUndefined();
  expect(await getMeta("since:notes")).toBe(5);
  await locked(false);
});

test("the code itself is not kept", async () => {
  await on("73918264");
  expect(JSON.stringify(await db.meta.toArray())).not.toContain("73918264");
});

test("codes anyone would try first are refused", () => {
  for (const code of ["123", "123456789", "1111", "1234", "9876"]) expect(weakness(code)).toBeTruthy();
  for (const code of ["2580", "1357", "73918264"]) expect(weakness(code)).toBeUndefined();
  expect(digits("٢ ٥-٨۰")).toBe("2580");
});
