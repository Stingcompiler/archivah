import { expect, type Page, test } from "@playwright/test";
import { bar, closeAll, desktop, form, look, open, receipt, statement, today } from "./helpers";

test.afterEach(({ browser }) => closeAll(browser));

// Every screen of payments, documents and settings with something in it: no sideways scrolling, nothing too small
// to press, no error in the console. SHOTS=folder keeps the pictures.
for (const [size, options] of [["360", {}], ["1280", desktop]] as const)
  for (const colorScheme of ["light", "dark"] as const)
    test(`جولة ${size} ${colorScheme}`, async ({ browser, contextOptions }) => {
      const tag = `${size}-${colorScheme}`;
      const [page] = await open(browser, "amal", { ...contextOptions, ...options, colorScheme });
      const problems: string[] = [];
      page.on("console", (m) => { if (m.type() === "error") problems.push(`${m.text()} ${m.location().url}`); });
      page.on("pageerror", (e) => problems.push(e.message));
      const show = async (path: string, name: string, ready: (p: Page) => ReturnType<Page["getByText"]>) => {
        await page.goto(path);
        await expect(ready(page).first()).toBeVisible();
        await expect(page.getByLabel("جارٍ التحميل")).toHaveCount(0);
        await look(page, `${name}-${tag}`);
      };
      const heading = (text: string | RegExp) => (p: Page) => p.getByRole("heading", { name: text });

      // Something to look at: three claims, a statement that fits two of them, and a batch with two forms.
      const start = 50_000_000 + Math.floor(Math.random() * 1e7);
      for (const [i, amount] of ["77000", "1500.5", "320"].entries()) {
        await page.goto("/claims/new/");
        if (i === 0) await look(page, `claim-new-${tag}`);
        await page.getByLabel("رقم الدافع").fill(String(1001 + i));
        await expect(page.getByLabel("اسم الدافع")).not.toHaveValue("");
        await page.getByLabel("رقم العملية").fill(String(start + i));
        await page.getByLabel(/^المبلغ/).fill(amount);
        await page.getByRole("button", { name: "حفظ", exact: true }).click();
        await expect(page).toHaveURL(/\/claims\/$/);
      }
      await expect(bar(page)).toHaveText("متصل");
      await page.goto("/statements/");
      await page.getByLabel("رفع كشف حساب").setInputFiles(statement([
        [today(), "تحويل وارد", String(start), 77000], [today(), "تحويل من فرع بعيد باسم طويل", String(start + 1), 1400], [today(), "إيداع", String(start + 9), 60]]));
      await expect(page.getByText("مطالبات طابقت حركات")).toBeVisible();
      await look(page, `statement-result-${tag}`);

      await show("/claims/", "claims", heading("المطالبات"));
      await page.getByLabel(/^بحث/).fill(String(start + 1));
      const found = page.getByRole("list", { name: "المطالبات" }).or(page.getByRole("table", { name: "المطالبات" })).getByRole("link");
      await expect(found).toHaveCount(1);
      await found.click();
      await expect(page.getByText("رقم العملية موجود في الكشف بمبلغ مختلف.")).toBeVisible();
      await page.getByRole("checkbox", { name: /رقم العملية نفسه/ }).check();
      await look(page, `claim-${tag}`);
      await show("/transfers/", "transfers", heading("حركات الكشف"));
      await show("/report/", "report", (p) => p.getByText("سجل مُعدّ من إشعارات"));

      await page.goto("/documents/");
      await page.getByRole("button", { name: "دفعة جديدة" }).click();
      await look(page, `batch-new-${tag}`);
      await page.getByLabel("اسم الدفعة").fill(`دفعة العرض ${tag}`);
      await page.getByRole("button", { name: "إنشاء" }).click();
      const files = [await form(browser, "أمل"), await receipt(browser)].map((buffer, i) => ({ name: `${i}.jpg`, mimeType: "image/jpeg", buffer }));
      await page.getByLabel("إضافة صور أو PDF").setInputFiles(files);
      const rows = page.getByRole("list", { name: "المستندات" }).or(page.getByRole("table", { name: "المستندات" })).getByRole("link");
      await expect(page.getByRole("button", { name: "للمراجعة (2)" })).toBeVisible({ timeout: 30_000 });
      await look(page, `batch-${tag}`);
      await rows.first().click();
      await expect(page.getByRole("img", { name: "صورة الصفحة 1" })).toBeVisible();
      await look(page, `review-${tag}`);
      await page.goto("/documents/");
      await look(page, `documents-${tag}`);
      await show("/archive/", "archive", heading("أرشيف المستندات"));
      await show("/templates/", "templates", heading(/القوالب|قوالب/));
      await show("/templates/edit/?ready=invoice", "template", heading("قالب جديد"));
      await show("/settings/", "settings", heading("إعدادات المؤسسة"));
      for (const [part, title] of [["organisation", "المؤسسة والمطابقة"], ["accounts", "الحسابات البنكية"], ["payers", "الدافعون"], ["members", "الأعضاء"],
                                   ["page", "صفحة الدافع"], ["keys", "مفاتيح الربط"], ["webhooks", "الإشعارات الصادرة"]] as const)
        await show(`/settings/?part=${part}`, `settings-${part}`, heading(title));
      await show("/more/", "more-admin", (p) => p.getByText("الأجهزة المسجّلة"));
      expect(problems).toEqual([]);
    });

for (const colorScheme of ["light", "dark"] as const)
  test(`الشاشات العامة ${colorScheme}`, async ({ browser, contextOptions }) => {
    const [admin] = await open(browser, "amal", desktop, undefined, "/settings/?part=page");
    await admin.getByLabel("عنوان الصفحة").fill("show-college");
    await admin.getByLabel("الصفحة مفتوحة للدافعين").check();
    await admin.getByLabel("عنوان الصفحة").locator("xpath=ancestor::form").getByRole("button", { name: /^حفظ/ }).click();
    await expect(admin.getByLabel("رابط الصفحة")).toHaveValue(/show-college$/);
    for (const [size, options] of [["360", {}], ["1280", desktop]] as const) {
      const page = await (await browser.newContext({ ...contextOptions, ...options, colorScheme })).newPage();
      await page.goto("/pay/show-college");
      await expect(page.getByRole("heading", { name: "كلية الحسابات" })).toBeVisible();
      await page.getByRole("button", { name: "إرسال" }).click(); // empty: every field says what it needs
      await expect(page.getByText("اكتب رقم العملية كما في الإشعار.")).toBeVisible();
      await look(page, `pay-${size}-${colorScheme}`);
      await page.goto("/signup/");
      await look(page, `signup-${size}-${colorScheme}`);
      await page.goto("/verify/#none");
      await expect(page.getByText(/هذا الرمز غير موجود/)).toBeVisible();
      await look(page, `verify-${size}-${colorScheme}`);
    }
  });
