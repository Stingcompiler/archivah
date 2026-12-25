import { mkdirSync } from "node:fs";
import { type Browser, type BrowserContext, expect, type Page, test } from "@playwright/test";

export const desktop = { viewport: { width: 1280, height: 800 }, isMobile: false, hasTouch: false };
export const bar = (page: Page) => page.getByTestId("sync-bar");
export const notes = (page: Page, text: string) => page.getByTestId("notes").getByRole("listitem").filter({ hasText: text });

export async function signIn(page: Page, name: string, tenant?: string) {
  await page.goto("/login/");
  await page.getByLabel("البريد الإلكتروني أو رقم الهاتف").fill(`${name}@example.test`);
  await page.getByLabel("كلمة المرور").fill("browser tests only");
  // Every test signs in from one address, and the server hears only so many in a minute. It says how long to wait.
  for (;;) {
    const asked = page.waitForResponse((r) => r.url().endsWith("/api/v1/session") && r.request().method() === "POST");
    await page.getByRole("button", { name: tenant && await page.getByText("اختر المؤسسة").isVisible() ? tenant : "تسجيل الدخول" }).click();
    const answer = await asked;
    if (answer.ok()) break;
    if (tenant && answer.status() !== 429) { await expect(page.getByText("اختر المؤسسة")).toBeVisible(); continue; }
    expect(answer.status()).toBe(429);
    const seconds = Number(answer.headers()["retry-after"] ?? 60) + 1;
    test.setTimeout(test.info().timeout + seconds * 1000);
    await page.waitForTimeout(seconds * 1000);
  }
  await expect(bar(page)).toHaveText("متصل");
}

export async function open(browser: Browser, name: string, options = {}, tenant?: string, at?: string): Promise<[Page, BrowserContext]> {
  const context = await browser.newContext(options);
  const page = await context.newPage();
  await signIn(page, name, tenant);
  if (at) { await page.goto(at); await expect(bar(page)).toHaveText("متصل"); }
  // From here the app can open without a network.
  if ((options as { serviceWorkers?: string }).serviceWorkers !== "block")
    await page.waitForFunction(() => navigator.serviceWorker.controller !== null);
  return [page, context];
}

/** Pages left open would keep syncing during the next test. */
export const closeAll = async (browser: Browser) => { for (const context of browser.contexts()) await context.close(); };

export async function write(page: Page, text: string) {
  await page.getByRole("button", { name: "ملاحظة جديدة" }).click();
  await page.getByLabel("النص").fill(text);
  await page.getByRole("button", { name: "حفظ" }).click();
  await expect(notes(page, text)).toHaveCount(1);
}

export async function rewrite(page: Page, from: string, to: string) {
  await notes(page, from).getByRole("button").click();
  await page.getByLabel("النص").fill(to);
  await page.getByRole("button", { name: "حفظ" }).click();
}

/** Every test of notes starts on their own screen. */
export const toNotes = async (page: Page) => { await page.goto("/notes/"); await expect(bar(page)).toHaveText("متصل"); };

/** A real picture of some lines. Tall ones are receipts to the stand-in reader, others are forms. */
export async function picture(browser: Browser, lines: string[], size = { width: 700, height: 900 }): Promise<Buffer> {
  const page = await browser.newPage({ viewport: size });
  await page.setContent(`<body dir="rtl" style="font: 28px sans-serif; padding: 40px">${lines.map((l) => `<p>${l}</p>`).join("")}`);
  const made = await page.screenshot({ type: "jpeg", quality: 80 });
  await page.close();
  return made;
}
export const receipt = (browser: Browser) =>
  picture(browser, ["تم التحويل بنجاح", "رقم العملية: 90010012345", "المبلغ: 77,000.50", "20/12/2026"], { width: 420, height: 900 });
export const form = (browser: Browser, name: string) => picture(browser, ["استمارة تسجيل", `الاسم: ${name}`, "البرنامج: المحاسبة"]);

/** A bank statement whose balances are right: [date, description, reference, credit]. */
export function statement(rows: [string, string, string, number][]) {
  let balance = 1000 + Math.floor(Math.random() * 1e6); // an account does not come back to the same balance twice a day
  const lines = rows.map(([date, about, reference, credit]) => `${date},${about},${reference},0.00,${credit.toFixed(2)},${(balance += credit).toFixed(2)}`);
  return { name: "كشف.csv", mimeType: "text/csv",
           buffer: Buffer.from(["التاريخ,البيان,رقم العملية,مدين,دائن,الرصيد", ...lines].join("\n"), "utf8") };
}
export const today = () => new Date().toLocaleDateString("en-CA");

// SHOTS=folder keeps pictures for a person to look at.
const shots = process.env.SHOTS;
if (shots) mkdirSync(shots, { recursive: true });

export async function look(page: Page, name: string) {
  await page.evaluate(() => document.fonts.ready);
  const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(wide, `${name}: sideways scrolling`).toBeLessThanOrEqual(0);
  const small = await page.locator("button:visible, nav a:visible, input:visible").evaluateAll((all) =>
    // A small box inside its label is pressed by the whole label.
    all.filter((e) => ((e as HTMLInputElement).labels?.[0]?.contains(e) ? (e as HTMLInputElement).labels![0]! : e).getBoundingClientRect().height < 43.5).map((e) => e.textContent));
  expect(small, `${name}: touch targets under 44`).toEqual([]);
  if (shots) await page.screenshot({ path: `${shots}/${name}.png`, fullPage: true });
}


/** The button works once the account is known. The hidden input would take a file before that, and a person cannot. */
export async function bringFile(page: Page, file: ReturnType<typeof statement>) {
  const input = page.getByLabel("رفع كشف حساب");
  await expect(input).toBeEnabled();
  await input.setInputFiles(file);
}
