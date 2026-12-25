import { liveQuery } from "dexie";
import { useSyncExternalStore } from "react";
import { db, getMeta } from "./db";
import { latinDigits } from "./money";

/** The optional lock of a shared phone (ARCHITECTURE 9). It hides the screen from whoever picks the phone up, works
 *  without a network, and does not encrypt what is kept. Syncing goes on behind it. */
interface Kept {
  salt: ArrayBuffer;
  mark: string; // what the code turns into
  minutes: number;
  locked: boolean; // kept, so that closing the app does not open it
  wrong: number;
  until: number; // no try is heard before this
}
export interface LockStatus {
  ready: boolean;
  on: boolean;
  minutes: number;
  locked: boolean;
  covered: boolean; // out of sight: the list of open apps must not show what is on the screen
}

/** The last dialog to open is on top. The lock hears this and goes back over it. */
export const DIALOG_SHOWN = "dialog-shown";
export const MINUTES = [1, 5, 15, 30];
const FREE = 5, FIRST = 30_000, LONGEST = 15 * 60_000;
const ACTIVE = "active_at"; // in localStorage: read at once when the app comes back, and shared by all its tabs

let status: LockStatus = { ready: false, on: false, minutes: 0, locked: false, covered: false };
const listeners = new Set<() => void>();
function set(change: Partial<LockStatus>) {
  if (Object.entries(change).every(([k, v]) => status[k as keyof LockStatus] === v)) return;
  status = { ...status, ...change };
  listeners.forEach((l) => l());
}
export const getLock = () => status;

export const digits = (text: string) => latinDigits(text).replace(/\D/g, "");

/** What is wrong with a new code, or nothing. */
export function weakness(code: string): string | undefined {
  if (code.length < 4 || code.length > 8) return "اختر من 4 إلى 8 أرقام.";
  const steps = new Set([...code].slice(1).map((d, i) => Number(d) - Number(code[i])));
  if (steps.size === 1 && [0, 1, -1].includes([...steps][0]!)) return "هذا الرمز سهل التخمين. اختر غيره.";
}

async function turn(code: string, salt: ArrayBuffer): Promise<string> {
  const key = await crypto.subtle.importKey("raw", new TextEncoder().encode(code), "PBKDF2", false, ["deriveBits"]);
  const bits = await crypto.subtle.deriveBits({ name: "PBKDF2", hash: "SHA-256", salt, iterations: 200_000 }, key, 256);
  return [...new Uint8Array(bits)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

let last = 0; // for a browser that gives no localStorage
function active(at = Date.now()) {
  last = at;
  try { localStorage.setItem(ACTIVE, String(at)); } catch { /* this tab still knows */ }
}
function idle(minutes: number): boolean {
  let at = last;
  try { at = Number(localStorage.getItem(ACTIVE)); } catch { /* as above */ }
  const past = Date.now() - at;
  return past < 0 || past >= minutes * 60_000; // a clock that went back proves nothing
}

export async function lockNow(): Promise<void> {
  if (!status.on || status.locked) return;
  set({ locked: true }); // the screen first
  await keepLocked();
}
const keepLocked = () => db.transaction("rw", db.meta, async () => {
  const kept = await getMeta<Kept>("lock");
  if (kept && !kept.locked) await db.meta.put({ key: "lock", value: { ...kept, locked: true } });
});

/** Is it time? Asked before a touch counts as activity: a sleeping phone runs no timers. */
function check() {
  if (status.on && !status.locked && idle(status.minutes)) void lockNow();
}
function touched() {
  check();
  if (status.on && !status.locked && Math.abs(Date.now() - last) > 1000) active();
}
function seen() {
  const away = document.visibilityState === "hidden";
  if (!away) check();
  set({ covered: away && status.on });
}

export type Answer = { ok: true } | { ok: false; wait: number };
/** One try. It is counted before the code is looked at, so closing the app in the middle gains nothing. */
async function attempt(code: string, then: (kept: Kept) => Promise<unknown>): Promise<Answer> {
  const kept = await db.transaction("rw", db.meta, async () => {
    const now = await getMeta<Kept>("lock");
    if (!now || now.until > Date.now()) return now;
    const wrong = now.wrong + 1;
    const next = { ...now, wrong, until: wrong < FREE ? 0 : Date.now() + Math.min(LONGEST, FIRST * 2 ** (wrong - FREE)) };
    await db.meta.put({ key: "lock", value: next });
    return { ...next, until: 0 }; // this try is still heard
  });
  if (!kept) return { ok: true }; // signed out, or stopped in another tab
  if (kept.until) return { ok: false, wait: Math.min(LONGEST, kept.until - Date.now()) };
  if ((await turn(digits(code), kept.salt)) !== kept.mark)
    return { ok: false, wait: Math.max(0, ((await getMeta<Kept>("lock"))?.until ?? 0) - Date.now()) };
  await then({ ...kept, wrong: 0, until: 0 });
  return { ok: true };
}

export const unlock = (code: string) => attempt(code, async (kept) => {
  active();
  await db.meta.put({ key: "lock", value: { ...kept, locked: false } });
  set({ locked: false });
});
export const stopLock = (code: string) => attempt(code, () => db.meta.delete("lock"));

export async function startLock(code: string, minutes: number): Promise<void> {
  const salt = crypto.getRandomValues(new Uint8Array(16)).buffer;
  const mark = await turn(digits(code), salt);
  active();
  await db.meta.put({ key: "lock", value: { salt, mark, minutes, locked: false, wrong: 0, until: 0 } satisfies Kept });
}

/** Signing in with the password is the way in for whoever forgot the code. An open lock stays as it was. */
export async function passwordGiven(): Promise<void> {
  if ((await getMeta<Kept>("lock"))?.locked) await db.meta.delete("lock");
  active();
}

export function watchLock(): () => void {
  const kept = liveQuery(() => getMeta<Kept>("lock")).subscribe({
    next: (lock) => {
      const on = Boolean(lock);
      const locked = Boolean(lock && (lock.locked || idle(lock.minutes)));
      set({ ready: true, on, minutes: lock?.minutes ?? 0, locked, ...(!on && { covered: false }) });
      if (locked && !lock!.locked) void keepLocked(); // the app was closed when the time passed
    },
    error: (why) => console.error(why?.name),
  });
  const timer = setInterval(check, 5_000);
  const touches = ["pointerdown", "keydown", "wheel", "touchmove"];
  const passive = { passive: true, capture: true };
  touches.forEach((name) => addEventListener(name, touched, passive));
  document.addEventListener("visibilitychange", seen);
  addEventListener("pageshow", seen);
  return () => {
    kept.unsubscribe();
    clearInterval(timer);
    touches.forEach((name) => removeEventListener(name, touched, passive));
    document.removeEventListener("visibilitychange", seen);
    removeEventListener("pageshow", seen);
  };
}

const listen = (listener: () => void) => (listeners.add(listener), () => void listeners.delete(listener));
/** AppShell runs watchLock, and every screen is inside it. */
export const useLock = (): LockStatus => useSyncExternalStore(listen, getLock, getLock);
