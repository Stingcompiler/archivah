import { expect, test } from "@playwright/test";
import { appendFileSync, readFileSync, writeFileSync } from "node:fs";
import { bar, closeAll, desktop, look, notes, open, rewrite, signIn, toNotes, write } from "./helpers";

const main = "كلية الاختبار";
test.afterEach(({ browser }) => closeAll(browser));

test("القبول: ملاحظة في وضع الطيران تظهر على الحاسوب مرة واحدة", async ({ browser, contextOptions }) => {
  const [phone, phoneContext] = await open(browser, "sara", contextOptions, undefined, "/notes/");
  const [desk] = await open(browser, "omar", desktop, main, "/notes/");

  await phoneContext.setOffline(true);
  await write(phone, "جرد المخزن الثاني");
  await expect(notes(phone, "جرد")).toContainText("على الجهاز");
  await expect(bar(phone)).toHaveText("بلا اتصال · عنصر واحد بانتظار الرفع");

  // The app is closed and opened again, still with no network.
  await phone.close();
  const again = await phoneContext.newPage();
  await again.goto("/notes/");
  await expect(notes(again, "جرد")).toHaveCount(1);
  await again.getByRole("link", { name: /المنتظر/ }).click();
  await expect(again.getByRole("heading", { name: "بانتظار الرفع" })).toBeVisible();
  await expect(notes(desk, "جرد")).toHaveCount(0);

  await phoneContext.setOffline(false);
  await expect(bar(again)).toHaveText("متصل");
  await expect(again.getByText("لا شيء بانتظار الرفع.")).toBeVisible();
  await desk.reload();
  await expect(notes(desk, "جرد")).toHaveCount(1);
  await expect(notes(desk, "جرد")).toContainText("سارة");

  // Nothing repeats it: not reopening, not another sync.
  await again.getByRole("button", { name: "مزامنة الآن" }).click();
  await again.goto("/notes/");
  await expect(bar(again)).toHaveText("متصل");
  await desk.reload();
  await expect(bar(desk)).toHaveText("متصل");
  await expect(notes(desk, "جرد")).toHaveCount(1);
});

test("انقطاع بعد وصول الملاحظة وقبل وصول الرد لا يكررها", async ({ browser, contextOptions }) => {
  // Without the worker: WebKit does not let a test catch the requests of a page that has one.
  const [phone] = await open(browser, "sara", { ...contextOptions, serviceWorkers: "block" }, undefined, "/notes/");
  let lost = 0;
  await phone.route("**/api/v1/sync/push", async (route) => {
    if (lost++) return route.continue();
    await route.fetch(); // the server does the work
    await route.abort("connectionreset"); // and the phone never hears of it
  });
  await write(phone, "رد ضائع");
  await expect(bar(phone)).toContainText("بلا اتصال");
  await phone.getByRole("link", { name: /المنتظر/ }).click();
  await phone.getByRole("button", { name: "مزامنة الآن" }).click();
  await expect(phone.getByText("لا شيء بانتظار الرفع.")).toBeVisible();
  const [desk] = await open(browser, "omar", desktop, main, "/notes/");
  await expect(notes(desk, "رد ضائع")).toHaveCount(1);
});

test("التعارض يعرض القيمتين ويختار المستخدم، ولو بلا اتصال", async ({ browser, contextOptions }) => {
  const [phone, phoneContext] = await open(browser, "sara", contextOptions, undefined, "/notes/");
  await write(phone, "الرف الأول");
  await expect(bar(phone)).toHaveText("متصل");
  const [desk] = await open(browser, "omar", desktop, main, "/notes/");

  await phoneContext.setOffline(true);
  await rewrite(phone, "الرف الأول", "الرف الثالث");
  await rewrite(desk, "الرف الأول", "الرف الرابع");
  await expect(notes(desk, "الرف الرابع")).toContainText("تمت المزامنة");
  await phoneContext.setOffline(false);
  await expect(notes(phone, "الرف الرابع")).toContainText("تعارض");

  await phoneContext.setOffline(true);
  await phone.getByRole("link", { name: /المنتظر/ }).click();
  await expect(phone.getByText("الرف الثالث")).toBeVisible();
  await phone.getByRole("button", { name: "أبقِ قيمتي" }).click();
  await expect(phone.getByRole("heading", { name: "التعارضات" })).toHaveCount(0);
  await phoneContext.setOffline(false);
  await expect(phone.getByText("لا شيء بانتظار الرفع.")).toBeVisible();
  await desk.reload();
  await expect(notes(desk, "الرف الثالث")).toHaveCount(1);
  await expect(notes(desk, "الرف الرابع")).toHaveCount(0);
});

test("المزامنة في الخلفية ترفع المنتظر والتطبيق مغلق", async ({ browser, browserName, contextOptions, baseURL }) => {
  test.skip(browserName !== "chromium", "iPhone has no background sync (ARCHITECTURE 4.8)");
  const [phone, phoneContext] = await open(browser, "sara", contextOptions, undefined, "/notes/");
  await phoneContext.setOffline(true);
  await write(phone, "رفع في الخلفية");
  const cdp = await phoneContext.newCDPSession(phone);
  let registrationId = "";
  cdp.on("ServiceWorker.workerRegistrationUpdated", (e) => { registrationId ||= e.registrations[0]?.registrationId ?? ""; });
  await cdp.send("ServiceWorker.enable");
  await expect.poll(() => registrationId).not.toBe("");
  // Leave the app, so that only the service worker can send.
  await phone.goto("about:blank");
  await phoneContext.setOffline(false);
  await cdp.send("ServiceWorker.dispatchSyncEvent", {
    origin: baseURL!, registrationId, tag: "outbox", lastChance: false });
  const [desk] = await open(browser, "omar", desktop, main, "/notes/");
  await expect(async () => {
    await desk.reload();
    await expect(notes(desk, "رفع في الخلفية")).toHaveCount(1, { timeout: 1500 });
  }).toPass();
});

test("الخروج لا يضيّع غير المرفوع دون تحذير، ولا يترك شيئاً على الجهاز", async ({ browser, contextOptions }) => {
  const [phone, phoneContext] = await open(browser, "sara", contextOptions, undefined, "/notes/");
  await phoneContext.setOffline(true);
  await write(phone, "لم تُرفع");
  await phone.getByRole("link", { name: "المزيد" }).click();
  await phone.getByRole("button", { name: "تسجيل الخروج" }).click();
  await expect(phone.getByText("على هذا الجهاز عنصر واحد")).toBeVisible();
  await phone.getByRole("button", { name: "ابقَ لرفعها" }).click();
  await phoneContext.setOffline(false);
  await expect(bar(phone)).toHaveText("متصل");
  await phone.getByRole("button", { name: "تسجيل الخروج" }).click();
  await expect(phone).toHaveURL(/login/);
  const left = await phone.evaluate(async () => {
    const db = await new Promise<IDBDatabase>((ok) => { const r = indexedDB.open("archivah"); r.onsuccess = () => ok(r.result); });
    const count = (s: string) => new Promise<number>((ok) => {
      const r = db.transaction(s).objectStore(s).count(); r.onsuccess = () => ok(r.result); });
    return Promise.all(["entities", "outbox", "meta"].map(count));
  });
  expect(left).toEqual([0, 0, 0]);
});

test("إلغاء جهاز يوقفه، وتبقى ملاحظاته عليه حتى يعود صاحبها", async ({ browser, contextOptions }) => {
  const [phone] = await open(browser, "sara", contextOptions, undefined, "/notes/");
  const [desk] = await open(browser, "omar", desktop, main, "/notes/");
  await desk.getByRole("link", { name: "المزيد" }).click();
  await expect(desk.getByRole("heading", { name: "الأجهزة المسجّلة" })).toBeVisible(); // the notes are off the screen
  const rows = desk.getByRole("listitem").filter({ hasText: "سارة" });
  while (await rows.first().waitFor({ timeout: 3000 }).then(() => true, () => false)) {
    const before = await rows.count();
    await rows.first().getByRole("button", { name: "إلغاء" }).click();
    await desk.getByRole("dialog").getByRole("button", { name: "إلغاء الجهاز" }).click();
    await expect(rows).toHaveCount(before - 1);
  }
  await write(phone, "بعد الإلغاء");
  await expect(bar(phone)).toHaveText("انتهت الجلسة · عنصر واحد بانتظار الرفع");
  await signIn(phone, "sara");
  await toNotes(phone);
  await expect(notes(phone, "بعد الإلغاء")).toHaveCount(1);
  await expect(bar(phone)).toHaveText("متصل");
});

test("مؤسسة أخرى لا ترى شيئاً، والمراجع يقرأ ولا يكتب", async ({ browser, contextOptions }) => {
  const [other] = await open(browser, "ali", contextOptions, undefined, "/notes/");
  await expect(other.getByText("لا ملاحظات بعد")).toBeVisible();
  const [reviewer] = await open(browser, "huda", contextOptions, undefined, "/notes/");
  await expect(reviewer.getByTestId("notes")).toBeVisible();
  await expect(reviewer.getByRole("button", { name: "ملاحظة جديدة" })).toHaveCount(0);
});

test("نسخة جديدة تُعرض ولا تُفرض، ولا تمس المنتظر", async ({ browser, contextOptions }) => {
  const [phone, phoneContext] = await open(browser, "sara", contextOptions, undefined, "/notes/");
  await phone.reload(); // from here the service worker serves the page
  const worker = readFileSync("out/sw.js", "utf8");
  try {
    appendFileSync("out/sw.js", "\n// next version");
    await phone.reload();
    await expect(phone.getByText("تتوفر نسخة أحدث")).toBeVisible();
    // The new version is already on the device: it must open with no network.
    await phoneContext.setOffline(true);
    await write(phone, "قبل التحديث");
    await Promise.all([phone.waitForEvent("load"), phone.getByRole("button", { name: "حدّث الآن" }).click()]);
    await expect(notes(phone, "قبل التحديث")).toContainText("على الجهاز");
    await expect(phone.getByText("تتوفر نسخة أحدث")).toHaveCount(0);
  } finally {
    writeFileSync("out/sw.js", worker);
  }
});

test("هاتف ضائع يُمسح ما عليه حين يتصل", async ({ browser, contextOptions }) => {
  const [phone, context] = await open(browser, "mona", contextOptions, undefined, "/notes/");
  await context.setOffline(true);
  await write(phone, "على هاتف ضائع");
  const [desk] = await open(browser, "omar", desktop, main, "/more/");
  const row = desk.getByRole("listitem").filter({ hasText: "منى" }).first();
  await row.getByRole("button", { name: "إلغاء" }).click();
  await desk.getByLabel("الجهاز ضائع أو مسروق: امسح ما عليه").check();
  await look(desk, "device-lost");
  await desk.getByRole("dialog").getByRole("button", { name: "إلغاء الجهاز" }).click();
  await expect(row).toContainText("ملغى، ويُمسح حين يتصل");
  await expect(notes(phone, "على هاتف ضائع")).toHaveCount(1); // nothing can reach it yet
  await context.setOffline(false);
  await expect(phone).toHaveURL(/login/);
  const left = await phone.evaluate(async () => {
    const db = await new Promise<IDBDatabase>((ok) => { const r = indexedDB.open("archivah"); r.onsuccess = () => ok(r.result); });
    const count = (s: string) => new Promise<number>((ok) => {
      const r = db.transaction(s).objectStore(s).count(); r.onsuccess = () => ok(r.result); });
    return Promise.all([...db.objectStoreNames].map(count));
  });
  expect(left.every((n) => n === 0)).toBe(true);
  await desk.reload();
  await expect(desk.getByRole("listitem").filter({ hasText: "منى" }).filter({ hasText: "وصله أمر المسح" }).first()).toBeVisible();
});
