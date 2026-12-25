import { mkdirSync } from "node:fs";
import { expect, type Page, test } from "@playwright/test";
import { closeAll, desktop, notes, open, rewrite, write } from "./helpers";

test.afterEach(({ browser }) => closeAll(browser));

// SHOTS=folder keeps pictures for a person to look at.
const shots = process.env.SHOTS;
if (shots) mkdirSync(shots, { recursive: true });

async function check(page: Page, name: string) {
  await page.evaluate(() => document.fonts.ready);
  const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(wide, `${name}: sideways scrolling`).toBeLessThanOrEqual(0);
  const small = await page.locator("button:visible, nav a:visible, input:not([type=radio]):visible").evaluateAll((all) =>
    all.filter((e) => e.getBoundingClientRect().height < 43.5).map((e) => e.textContent));
  expect(small, `${name}: touch targets under 44`).toEqual([]);
  if (shots) await page.screenshot({ path: `${shots}/${name}.png`, fullPage: true });
}

for (const [size, options] of [["360", {}], ["1280", desktop]] as const)
  for (const colorScheme of ["light", "dark"] as const)
    test(`الشاشات ${size} ${colorScheme}`, async ({ browser, contextOptions }) => {
      const tag = `${size}-${colorScheme}`;
      const context = { ...contextOptions, ...options, colorScheme };
      const guest = await (await browser.newContext(context)).newPage();
      await guest.goto("/login/");
      await expect(guest.getByLabel("كلمة المرور")).toBeVisible();
      await check(guest, `login-${tag}`);
      await guest.goto("/preview/");
      await check(guest, `preview-${tag}`);

      const [page, own] = await open(browser, "sara", context);
      const problems: string[] = [];
      let airplane = false; // each engine words a failed request its own way; only expected ones are skipped
      const setOffline = async (on: boolean) => { if (on) airplane = true; await own.setOffline(on); if (!on) airplane = false; };
      page.on("console", (m) => {
        if (m.type() !== "error" || (airplane && m.location().url.includes("/api/v1/"))) return;
        problems.push(`${m.text()} ${m.location().url}`);
      });
      page.on("pageerror", (e) => problems.push(e.message));
      const place = `الرف الأول ${tag}`;
      await write(page, place);
      await expect(notes(page, place)).toContainText("تمت المزامنة");
      const [other] = await open(browser, "mona", { ...context });
      await setOffline(true);
      await rewrite(page, place, `الرف الثالث ${tag}`);
      await rewrite(other, place, `الرف الرابع ${tag}`);
      await expect(notes(other, `الرف الرابع ${tag}`)).toContainText("تمت المزامنة");
      await setOffline(false);
      await expect(notes(page, `الرف الرابع ${tag}`)).toContainText("تعارض");
      await setOffline(true);
      await write(page, `ملاحظة طويلة من المخزن الثاني فيها رقم 0912345678 وكلمة إنجليزية Transaction ${tag} لنرى أين ينكسر السطر`);
      await check(page, `notes-${tag}`);
      await page.getByRole("button", { name: "ملاحظة جديدة" }).click();
      await check(page, `editor-${tag}`);
      await page.keyboard.press("Escape");
      await expect(page.getByRole("dialog")).toHaveCount(0);
      await page.getByRole("link", { name: /المنتظر/ }).click();
      await expect(page.getByRole("heading", { name: "التعارضات" })).toBeVisible();
      await check(page, `pending-${tag}`);
      await other.getByRole("link", { name: "المزيد" }).click();
      await expect(other.getByText("هذا الجهاز", { exact: true })).toBeVisible();
      await check(other, `more-${tag}`);
      expect(problems).toEqual([]);
    });
