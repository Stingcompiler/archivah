import { type Browser, type BrowserContext, expect, type Page } from "@playwright/test";

export const desktop = { viewport: { width: 1280, height: 800 }, isMobile: false, hasTouch: false };
export const bar = (page: Page) => page.getByTestId("sync-bar");
export const notes = (page: Page, text: string) => page.getByTestId("notes").getByRole("listitem").filter({ hasText: text });

export async function signIn(page: Page, name: string, tenant?: string) {
  await page.goto("/login/");
  await page.getByLabel("البريد الإلكتروني أو رقم الهاتف").fill(`${name}@example.test`);
  await page.getByLabel("كلمة المرور").fill("browser tests only");
  await page.getByRole("button", { name: "تسجيل الدخول" }).click();
  if (tenant) await page.getByRole("button", { name: tenant }).click();
  await expect(bar(page)).toHaveText("متصل");
}

export async function open(browser: Browser, name: string, options = {}, tenant?: string): Promise<[Page, BrowserContext]> {
  const context = await browser.newContext(options);
  const page = await context.newPage();
  await signIn(page, name, tenant);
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
