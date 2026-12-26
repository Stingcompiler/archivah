/** The payer's page (ARCHITECTURE 5.5): no account, one form, small enough for a weak network. No framework here.
 *  What is typed stays on this phone until the server says it has it, and only then is a number shown. */
import { latinDigits, money, parseMoney, today } from "../lib/money";
import { shrink } from "../lib/shrink";
import { uuid7 } from "../lib/uuid7";

interface Account { id: string; bank: string; number: string; holder: string; currency: string }
interface Info { name: string; note: string; accounts: Account[]; reading: boolean }
interface Reading { id: string; status: "waiting" | "done" | "failed"; reference: string; amount: number | null; paid_on: string | null; file: string }
const FIELDS = ["payer_id", "reference", "amount", "paid_on", "purpose"] as const;
type Field = (typeof FIELDS)[number];
interface Draft {
  values: Record<Field, string>;
  account_id: string;
  picture?: ArrayBuffer;
  /** The server's name for the picture, once it has it. */
  file: string;
  /** One for each thing sent: sending it again is the same claim. */
  key: string;
  waiting: boolean;
}
class Refused extends Error {
  constructor(readonly code: string, readonly text: string, readonly status: number) { super(code); }
}

const slug = location.pathname.split("/")[2] ?? "";
const el = <T extends HTMLElement = HTMLElement>(id: string) => document.getElementById(id) as T;
const input = (name: Field) => el<HTMLInputElement>(name);
const fresh = (): Draft => ({ values: { payer_id: "", reference: "", amount: "", paid_on: today(), purpose: "" }, account_id: "", file: "", key: uuid7(), waiting: false });
let draft = fresh();
let info: Info | undefined;
let ticket = "";
let picking: Promise<void> | undefined; // a chosen picture that is still being made smaller
let round = 0; // a newer picture makes an older reading useless

// ------------------------------------------------------------- on this phone

const store = new Promise<IDBDatabase>((done, fail) => {
  const open = indexedDB.open("archivah-pay", 1);
  open.onupgradeneeded = () => open.result.createObjectStore("kept");
  open.onsuccess = () => done(open.result);
  open.onerror = () => fail(open.error);
});
store.catch(() => {}); // a private window may refuse: the page still works, it only forgets
const keep = async (key: string, value: unknown) => {
  const box = (await store).transaction("kept", "readwrite").objectStore("kept");
  await new Promise((done, fail) => {
    const ask = value === undefined ? box.delete(key) : box.put(value, key);
    ask.onsuccess = done;
    ask.onerror = fail;
  });
};
const recall = async <T>(key: string): Promise<T | undefined> => {
  const ask = (await store).transaction("kept").objectStore("kept").get(key);
  return new Promise((done, fail) => { ask.onsuccess = () => done(ask.result as T); ask.onerror = fail; });
};
const save = () => keep(`draft:${slug}`, draft).then(() => true, () => false);

// ---------------------------------------------------------------- the server

async function ask<T>(path: string, body?: unknown, key?: string): Promise<T> {
  const raw = body instanceof ArrayBuffer;
  const answer = await fetch(`/api/v1/public/${slug}${path}`, {
    method: body === undefined ? "GET" : "POST", cache: "no-store", credentials: "omit", signal: AbortSignal.timeout(raw ? 120_000 : 20_000),
    headers: { ...(ticket && { "Payer-Ticket": ticket }), ...(key && { "Idempotency-Key": key }),
               ...(body !== undefined && { "Content-Type": raw ? "application/octet-stream" : "application/json" }) },
    body: raw ? body : body === undefined ? undefined : JSON.stringify(body),
  });
  const data = (await answer.json()) as T & { code?: string; message_ar?: string };
  if (!answer.ok) {
    if (!data.code) throw new Error("not our server");
    throw new Refused(data.code, data.message_ar ?? "تعذّر الإرسال. راجع البيانات ثم أعد المحاولة.", answer.status);
  }
  return data;
}
async function enter() {
  ticket = "";
  ticket = (await ask<{ ticket: string }>("/payer", { payer_id: latinDigits(draft.values.payer_id).trim() })).ticket;
}

// -------------------------------------------------------------------- screen

const say = (id: string, text = "") => { el(id).textContent = text; };
function show(part: "form" | "waiting" | "sent" | "closed") {
  for (const id of ["form", "waiting", "sent", "closed"]) el(id).hidden = id !== part;
}
function wrong(name: Field, text = "") {
  say(`${name}-error`, text);
  input(name).setAttribute("aria-invalid", String(Boolean(text)));
}
function fill() {
  for (const name of FIELDS) input(name).value = draft.values[name];
  say("picture-text", draft.picture ? "غيّر الصورة" : "أرفق صورة");
  say("picture-status", draft.picture ? "الصورة محفوظة على جهازك وتُرسل مع البيانات." : "");
  for (const choice of document.querySelectorAll<HTMLInputElement>("[name=account]")) choice.checked = choice.value === draft.account_id;
}
function present(from: Info) {
  info = from;
  document.title = `${from.name}: إدخال سداد`;
  say("name", from.name);
  say("note", from.note);
  if (!from.accounts.some((a) => a.id === draft.account_id)) draft.account_id = from.accounts.length === 1 ? from.accounts[0]!.id : "";
  el("accounts").replaceChildren(...from.accounts.map((a) => {
    const row = document.createElement("label");
    row.className = "choice";
    const choice = Object.assign(document.createElement("input"), { type: "radio", name: "account", value: a.id });
    const text = document.createElement("span");
    const number = Object.assign(document.createElement("bdi"), { textContent: a.number, dir: "ltr" });
    text.append(`${a.bank} · `, number, a.holder ? ` · ${a.holder}` : "");
    row.append(choice, text);
    return row;
  }));
}
function connection() {
  const off = !navigator.onLine;
  el("net").hidden = !off;
  if (off) say("net", "بلا اتصال. أكمل البيانات، وتُحفظ على جهازك حتى تعود الشبكة.");
}

/** Anything changed is a new thing to send. */
function changed() {
  draft.key = uuid7();
  void save();
}

// ----------------------------------------------------------- picture reading

async function sendPicture(): Promise<Reading | undefined> {
  const mine = draft, { picture } = mine;
  if (!picture || mine.file) return;
  const answer = await ask<Reading>("/pictures", picture);
  // Meanwhile another picture may have been chosen, or this one sent: the name belongs to this picture alone.
  if (draft !== mine || mine.picture !== picture) return;
  mine.file = answer.file;
  await save();
  return answer;
}

async function read(mine: number) {
  if (!info?.reading || !draft.values.payer_id.trim() || !navigator.onLine) return;
  say("picture-status", "جارٍ قراءة الصورة. يمكنك الإدخال دون انتظار.");
  try {
    await enter();
    let answer = await sendPicture();
    for (let i = 0; answer?.status === "waiting" && i < 30 && mine === round; i++) {
      await new Promise((done) => setTimeout(done, i < 10 ? 1500 : 5000));
      answer = await ask<Reading>(`/readings/${answer.id}`);
    }
    if (mine !== round || draft.waiting) return;
    const found: Partial<Record<Field, string>> = {
      ...(answer?.reference && { reference: answer.reference }), ...(answer?.amount && { amount: money(answer.amount) }),
      ...(answer?.paid_on && { paid_on: answer.paid_on }) };
    let filled = 0;
    for (const name of ["reference", "amount", "paid_on"] as const) {
      const empty = !input(name).value || (name === "paid_on" && input(name).value === today());
      if (!found[name] || !empty) continue;
      input(name).value = draft.values[name] = found[name];
      wrong(name);
      filled++;
    }
    if (filled) changed();
    say("picture-status", filled ? "مُلئت الحقول من الصورة. راجعها قبل الإرسال." : "لم تُقرأ الصورة. أدخل البيانات بيدك، والصورة مرفقة.");
  } catch (why) {
    if (mine !== round) return;
    if (why instanceof Refused && why.code === "unknown_payer") wrong("payer_id", why.text);
    say("picture-status", why instanceof Refused && why.status === 422 ? why.text : "الصورة محفوظة على جهازك وتُرسل مع البيانات.");
  }
}

// ------------------------------------------------------------------- sending

function check(): boolean {
  const { payer_id, reference, amount, paid_on } = draft.values;
  const key = latinDigits(reference).replace(/[^\p{L}\p{N}]/gu, "");
  const problems: [Field, string | false][] = [
    ["payer_id", !payer_id.trim() && "اكتب رقمك المسجل لدى المؤسسة."],
    ["reference", (key.length < 4 || !/\d/.test(key)) && "اكتب رقم العملية كما في الإشعار."],
    ["amount", parseMoney(amount) === null && "اكتب المبلغ بالأرقام، مثل 77000."],
    ["paid_on", (!paid_on || paid_on > today()) && "اختر تاريخ السداد. لا يكون في المستقبل."],
  ];
  for (const [name, text] of problems) wrong(name, text || "");
  say("problem", draft.account_id ? "" : "اختر الحساب الذي حوّلت إليه.");
  const first = problems.find(([, text]) => text)?.[0];
  if (first) input(first).focus();
  return !first && Boolean(draft.account_id);
}

let sending = false;
/** A weak network fails while the phone says it is connected, so its word is not waited for. */
let retry: ReturnType<typeof setTimeout> | undefined, delay = 0;
const resend = () => { if (info && draft.waiting && document.visibilityState !== "hidden") void send(); };
async function send() {
  if (sending) return;
  sending = true;
  el<HTMLButtonElement>("send").disabled = el<HTMLButtonElement>("again").disabled = true;
  clearTimeout(retry);
  await picking;
  draft.waiting = true;
  const kept = await save();
  let again = false;
  try {
    await enter();
    try {
      while (draft.picture && !draft.file) await sendPicture(); // again if it was changed on the way
    } catch (why) {
      if (!(why instanceof Refused) || why.status !== 422) throw why;
      draft.picture = undefined; // the server cannot read this file: the rest is what matters
    }
    const { values: v } = draft;
    const { number } = await ask<{ number: number }>("/claims", {
      account_id: draft.account_id, reference: latinDigits(v.reference).trim(), amount: parseMoney(v.amount), paid_on: v.paid_on,
      purpose: v.purpose.trim(), file: draft.file }, draft.key);
    say("number", String(number));
    draft = fresh();
    round++;
    await keep(`draft:${slug}`, undefined).catch(() => {});
    delay = 0;
    show("sent");
    scrollTo(0, 0);
  } catch (why) {
    if (why instanceof Refused && why.status < 500 && why.status !== 429) {
      draft.waiting = false;
      void save();
      show("form");
      if (why.code === "unknown_payer") { wrong("payer_id", why.text); input("payer_id").focus(); }
      else say("problem", why.text);
    } else {
      again = true;
      show("waiting");
      say("waiting-text", kept ? "نعيد الإرسال وحدنا ما دامت الصفحة مفتوحة. لا رقم مرجعياً له قبل أن يصل."
        : "متصفحك لا يسمح بالحفظ. أبقِ الصفحة مفتوحة حتى يصل.");
    }
  } finally {
    sending = false;
    if (again) {
      delay = Math.min(60_000, delay * 2 || 5_000);
      retry = setTimeout(resend, delay);
    }
    el<HTMLButtonElement>("send").disabled = el<HTMLButtonElement>("again").disabled = false;
  }
}

// --------------------------------------------------------------------- start

for (const name of FIELDS)
  input(name).addEventListener("input", () => { draft.values[name] = input(name).value; wrong(name); say("problem"); changed(); });
el("accounts").addEventListener("change", (e) => { draft.account_id = (e.target as HTMLInputElement).value; say("problem"); changed(); });
el<HTMLInputElement>("picture").addEventListener("change", async (e) => {
  const box = e.target as HTMLInputElement;
  const file = box.files?.[0];
  box.value = "";
  if (!file) return;
  const mine = ++round, of = draft;
  say("picture-status", "جارٍ تجهيز الصورة.");
  let ready = () => {};
  picking = new Promise((done) => { ready = done; });
  try {
    const picture = await (await shrink(file)).arrayBuffer();
    if (mine !== round || of !== draft) return; // a newer one was chosen
    draft.picture = picture;
    draft.file = "";
    changed();
  } catch {
    return say("picture-status", "تعذّر فتح الصورة. اختر صورة أخرى، أو أرسل بلا صورة.");
  } finally {
    ready();
  }
  say("picture-text", "غيّر الصورة");
  say("picture-status", "الصورة محفوظة على جهازك وتُرسل مع البيانات.");
  void read(mine);
});
el("form").addEventListener("submit", (e) => { e.preventDefault(); if (check()) void send(); });
el("again").addEventListener("click", () => void send());
el("edit").addEventListener("click", () => { clearTimeout(retry); draft.waiting = false; void save(); fill(); show("form"); });
el("another").addEventListener("click", () => { if (info) present(info); fill(); show("form"); });
el("reopen").addEventListener("click", () => void start());
addEventListener("online", () => { connection(); if (!info) void start(); else if (draft.waiting) void send(); });
addEventListener("offline", connection);
document.addEventListener("visibilitychange", resend);

async function start() {
  connection();
  input("paid_on").max = today();
  const before = await recall<Draft>(`draft:${slug}`).catch(() => undefined);
  if (before) draft = before;
  const known = await recall<Info>(`page:${slug}`).catch(() => undefined);
  const open = (from: Info) => { present(from); fill(); show(draft.waiting ? "waiting" : "form"); };
  if (known) open(known); // at once; what the server says now follows
  try {
    if (!slug) throw new Refused("page_closed", "الرابط ناقص. افتحه كاملاً كما وصلك من المؤسسة.", 404);
    const now = await ask<Info>("");
    void keep(`page:${slug}`, now).catch(() => {});
    if (JSON.stringify(now) !== JSON.stringify(known)) open(now);
    if (draft.waiting) void send();
  } catch (why) {
    if (why instanceof Refused || !known) {
      say("closed-text", why instanceof Refused ? why.text : "تعذّر فتح الصفحة. تحقق من الشبكة ثم أعد المحاولة.");
      show("closed");
    }
  }
}
void start();
if ("serviceWorker" in navigator) void navigator.serviceWorker.register("/pay/sw.js", { scope: "/pay/" }).catch(() => {});
