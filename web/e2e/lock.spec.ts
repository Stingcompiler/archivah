import { expect, type Page, test } from "@playwright/test";
import { bar, closeAll, desktop, look, notes, open, toNotes, write } from "./helpers";

test.afterEach(({ browser }) => closeAll(browser));

const locked = (page: Page) => page.getByRole("dialog", { name: "التطبيق مقفل" });
const code = (page: Page) => page.getByLabel("رمز القفل");
/** As if nobody touched the phone for an hour. */
const leave = (page: Page) => page.evaluate(() => {
  localStorage.setItem("active_at", String(Date.now() - 3_600_000));
  dispatchEvent(new Event("pageshow"));
});
async function start(page: Page, value = "2580") {
  await page.goto("/more/");
  await page.getByRole("button", { name: "اختر رمزاً" }).click();
  await page.getByLabel("الرمز", { exact: true }).fill(value);
  await page.getByLabel("الرمز مرة أخرى").fill(value);
  await page.getByRole("button", { name: "تشغيل القفل" }).click();
  await expect(page.getByRole("button", { name: "اقفل الآن" })).toBeVisible();
}
async function enter(page: Page, value: string) {
  await code(page).fill(value);
  await locked(page).getByRole("button", { name: "فتح" }).click();
}

test("القفل يغطي الشاشة بلا اتصال، ولا يضيع تحته ما كُتب", async ({ browser, contextOptions }) => {
  const [phone, context] = await open(browser, "sara", contextOptions);
  await start(phone);
  await toNotes(phone);
  await context.setOffline(true);
  await phone.getByRole("button", { name: "ملاحظة جديدة" }).click(); // an open dialog is under the lock
  await phone.getByLabel("النص").fill("لم تكتمل بعد");
  await leave(phone);
  await expect(locked(phone)).toBeVisible();
  await expect(code(phone)).toBeFocused();
  await expect(phone.getByLabel("النص")).toBeHidden();
  await expect(phone.getByRole("navigation")).toBeHidden();
  await phone.keyboard.press("Escape"); // a browser closes a dialog the second time, whatever the page says
  await phone.keyboard.press("Escape");
  await phone.keyboard.press("Escape");
  await expect(locked(phone)).toBeVisible();
  await enter(phone, "1470");
  await expect(locked(phone).getByRole("alert")).toHaveText("الرمز غير صحيح.");
  await enter(phone, "٢٥٨٠");
  await expect(locked(phone)).toHaveCount(0);
  await expect(phone.getByLabel("النص")).toHaveValue("لم تكتمل بعد");
  await expect(phone.getByLabel("النص")).toBeFocused();
  await phone.getByRole("button", { name: "حفظ" }).click();
  await expect(notes(phone, "لم تكتمل بعد")).toHaveCount(1);

  // A dialog that opens by itself under the lock does not take the keyboard from it.
  await phone.getByRole("button", { name: "ملاحظة جديدة" }).click();
  await leave(phone);
  await expect(locked(phone)).toBeVisible();
  await phone.evaluate(() => { // as if it opened now
    const under = document.querySelector<HTMLDialogElement>(".veiled dialog")!;
    under.close();
  });
  await expect.poll(() => phone.evaluate(() => document.querySelector<HTMLDialogElement>(".veiled dialog")!.open)).toBe(true);
  await expect(phone.getByLabel("النص")).toBeHidden();
  await enter(phone, "2580");
  await expect(locked(phone)).toHaveCount(0);
  // Escape twice: the browser closes the dialog the second time, and what was written must not go with it.
  await phone.getByLabel("النص").fill("لا تذهب");
  for (let i = 0; i < 3; i++) await phone.keyboard.press("Escape");
  await expect(phone.getByRole("dialog").getByRole("alert")).toBeVisible();
  await expect(phone.getByLabel("النص")).toHaveValue("لا تذهب");
  await phone.getByRole("button", { name: "تجاهل" }).click();
  await expect(phone.getByRole("dialog")).toHaveCount(0);

  // Closed while locked, and opened again with no network.
  await leave(phone);
  await expect(locked(phone)).toBeVisible();
  await phone.close();
  const again = await context.newPage();
  await again.goto("/notes/");
  await expect(locked(again)).toBeVisible();
  await expect(notes(again, "لم تكتمل بعد")).toHaveCount(0); // not even drawn
  // What was waiting is sent behind the lock.
  await context.setOffline(false);
  const [desk] = await open(browser, "omar", desktop, "كلية الاختبار", "/notes/");
  await expect(async () => {
    await desk.reload();
    await expect(notes(desk, "لم تكتمل بعد")).toHaveCount(1, { timeout: 1500 });
  }).toPass();
  await expect(locked(again)).toBeVisible();
  await enter(again, "2580");
  await expect(notes(again, "لم تكتمل بعد")).toHaveCount(1);
});

test("خمسة رموز خاطئة توقف المحاولة، وكلمة المرور تفتح دون ضياع", async ({ browser, contextOptions }) => {
  const [phone, context] = await open(browser, "sara", contextOptions);
  await start(phone);
  await toNotes(phone);
  await context.setOffline(true);
  await write(phone, "قبل نسيان الرمز");
  await leave(phone);
  for (let i = 0; i < 5; i++) {
    await enter(phone, `147${i}`);
    await expect(locked(phone).getByRole("alert")).toBeVisible();
    await expect(code(phone)).toHaveValue("");
  }
  await expect(phone.getByText("محاولات كثيرة خاطئة.")).toBeVisible();
  await expect(phone.getByText(/يمكنك المحاولة بعد 0:[0-3]\d/)).toBeVisible();
  await expect(locked(phone).getByRole("button", { name: "فتح" })).toBeDisabled();
  await look(phone, "lock-wait");
  await phone.getByRole("link", { name: "سجّل الدخول بكلمة المرور" }).click();
  await context.setOffline(false);
  await phone.getByLabel("البريد الإلكتروني أو رقم الهاتف").fill("sara@example.test");
  await phone.getByLabel("كلمة المرور").fill("browser tests only");
  await phone.getByRole("button", { name: "تسجيل الدخول" }).click();
  await expect(bar(phone)).toHaveText("متصل");
  await phone.goto("/notes/");
  await expect(notes(phone, "قبل نسيان الرمز")).toHaveCount(1);
  await phone.goto("/more/");
  await expect(phone.getByRole("button", { name: "اختر رمزاً" })).toBeVisible(); // the forgotten one is gone
});

test("القفل يُضبط ويُوقف بالرمز، ويزول مع الخروج", async ({ browser, contextOptions }) => {
  const [phone] = await open(browser, "sara", contextOptions, undefined, "/more/");
  await phone.getByRole("button", { name: "اختر رمزاً" }).click();
  await phone.getByLabel("الرمز", { exact: true }).fill("1234");
  await phone.getByRole("button", { name: "تشغيل القفل" }).click();
  await expect(phone.getByText("هذا الرمز سهل التخمين. اختر غيره.")).toBeVisible();
  await phone.getByLabel("الرمز", { exact: true }).fill("2580");
  await phone.getByLabel("الرمز مرة أخرى").fill("2581");
  await phone.getByRole("button", { name: "تشغيل القفل" }).click();
  await expect(phone.getByText("الرمزان مختلفان.")).toBeVisible();
  await phone.getByRole("button", { name: "رجوع" }).click();

  await start(phone);
  await phone.getByRole("button", { name: "اقفل الآن" }).click();
  await expect(locked(phone)).toBeVisible();
  await enter(phone, "2580");
  await phone.getByRole("button", { name: "إيقاف القفل" }).click();
  const asking = phone.getByRole("dialog", { name: "إيقاف القفل" });
  await asking.getByLabel("رمز القفل").fill("1470");
  await asking.getByRole("button", { name: "إيقاف القفل" }).click();
  await expect(asking.getByText("الرمز غير صحيح.")).toBeVisible();
  await asking.getByLabel("رمز القفل").fill("2580");
  await asking.getByRole("button", { name: "إيقاف القفل" }).click();
  await expect(phone.getByRole("button", { name: "اختر رمزاً" })).toBeVisible();

  await start(phone);
  await phone.getByRole("button", { name: "تسجيل الخروج" }).click();
  await expect(phone).toHaveURL(/login/);
  const [other] = [phone];
  await other.getByLabel("البريد الإلكتروني أو رقم الهاتف").fill("huda@example.test");
  await other.getByLabel("كلمة المرور").fill("browser tests only");
  await other.getByRole("button", { name: "تسجيل الدخول" }).click();
  await expect(bar(other)).toHaveText("متصل");
  await other.goto("/more/");
  await expect(other.getByRole("button", { name: "اختر رمزاً" })).toBeVisible();
});

for (const [size, options] of [["360", {}], ["1280", desktop]] as const)
  for (const colorScheme of ["light", "dark"] as const)
    test(`شاشة القفل ${size} ${colorScheme}`, async ({ browser, contextOptions }) => {
      const [page] = await open(browser, "huda", { ...contextOptions, ...options, colorScheme }, undefined, "/more/");
      await page.getByRole("button", { name: "اختر رمزاً" }).click();
      await look(page, `lock-new-${size}-${colorScheme}`);
      await page.getByRole("button", { name: "رجوع" }).click();
      await start(page);
      await look(page, `lock-settings-${size}-${colorScheme}`);
      await page.getByRole("button", { name: "اقفل الآن" }).click();
      await expect(locked(page)).toBeVisible();
      await look(page, `lock-${size}-${colorScheme}`);
    });
