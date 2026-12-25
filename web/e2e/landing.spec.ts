import { expect, test } from "@playwright/test";
import { bar, closeAll, desktop, look, open, signIn } from "./helpers";

test.afterEach(({ browser }) => closeAll(browser));

const title = "مدفوعات يثبتها كشف الحساب، ومستندات تجدها بالبحث";

for (const [size, options] of [["360", {}], ["1280", desktop]] as const)
  for (const colorScheme of ["light", "dark"] as const)
    test(`الصفحة العامة ${size} ${colorScheme}`, async ({ browser, contextOptions }) => {
      const guest = await (await browser.newContext({ ...contextOptions, ...options, colorScheme })).newPage();
      const problems: string[] = [];
      guest.on("console", (m) => { if (m.type() === "error") problems.push(m.text()); });
      guest.on("pageerror", (e) => problems.push(e.message));
      await guest.goto("/");
      await expect(guest.getByRole("heading", { level: 1, name: title })).toBeVisible();
      // Pictures wait until they are near. Every one of them must arrive.
      for (const picture of await guest.locator("img").all()) {
        await picture.scrollIntoViewIfNeeded();
        await expect.poll(() => picture.evaluate((i: HTMLImageElement) => i.complete && i.naturalWidth > 0)).toBe(true);
      }
      // Nothing in the tables runs out of its cell, on the narrowest phone too.
      expect(await guest.locator("td > *").evaluateAll((all) => all.filter((e) => {
        const [text, cell] = [e.getBoundingClientRect(), e.parentElement!.getBoundingClientRect()];
        return text.left < cell.left - 1 || text.right > cell.right + 1 || e.scrollWidth > e.clientWidth + 1 && e.clientWidth > 0;
      }).map((e) => e.textContent))).toEqual([]);
      await guest.evaluate(() => scrollTo(0, 0));
      await look(guest, `landing-${size}-${colorScheme}`);
      expect(problems).toEqual([]);
      await guest.getByRole("banner").getByRole("link", { name: "تسجيل الدخول" }).click();
      await expect(guest.getByLabel("كلمة المرور")).toBeVisible();
    });

test("من دخل يمر إلى عمله، ومعه بلا اتصال، ومن خرج يرى الصفحة العامة", async ({ browser, contextOptions }) => {
  const [page, context] = await open(browser, "sara", contextOptions);
  await page.goto("/");
  await expect(page).toHaveURL(/\/claims\/$/);
  // From the second time on it is not drawn even for a moment, so it is hidden before any of the app's code runs.
  const second = await context.newPage();
  await second.addInitScript(() => {
    (window as never as { seen: boolean }).seen = false;
    new MutationObserver(() => {
      const h1 = document.querySelector(".landing h1");
      if (h1 && h1.getClientRects().length && document.styleSheets.length) (window as never as { seen: boolean }).seen = true;
    }).observe(document, { childList: true, subtree: true });
  });
  await second.goto("/");
  await expect(second).toHaveURL(/\/claims\/$/);
  expect(await second.evaluate(() => (window as never as { seen: boolean }).seen)).toBe(false);

  await context.setOffline(true);
  await second.goto("/");
  await expect(second).toHaveURL(/\/claims\/$/);
  await expect(bar(second)).toContainText("بلا اتصال");
  await context.setOffline(false);
  await expect(bar(second)).toHaveText("متصل");

  await second.goto("/more/");
  await second.getByRole("button", { name: "تسجيل الخروج" }).click();
  await expect(second.getByLabel("كلمة المرور")).toBeVisible();
  await second.goto("/");
  await expect(second.getByRole("heading", { level: 1, name: title })).toBeVisible();
});

test("التطبيق المثبّت يفتح على الدخول لا على الصفحة العامة", async ({ browser, contextOptions }) => {
  const context = await browser.newContext(contextOptions);
  await context.addInitScript(() => { Object.defineProperty(navigator, "standalone", { value: true }); });
  const page = await context.newPage();
  await page.goto("/");
  await expect(page).toHaveURL(/\/login\/$/);
  await signIn(page, "sara");
  await expect(page).toHaveURL(/\/claims\/$/);
});
