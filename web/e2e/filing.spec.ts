import { type Browser, expect, type Page, test } from "@playwright/test";
import { bar, closeAll, desktop, form, look, open, picture, receipt } from "./helpers";

test.afterEach(({ browser }) => closeAll(browser));

const field = (page: Page, key: string) => page.locator(`[data-field=${key}]`);
const list = (page: Page, name: string) => page.getByRole("list", { name }).or(page.getByRole("table", { name }));
const image = (name: string, buffer: Buffer) => ({ name: `${name}.jpg`, mimeType: "image/jpeg", buffer });
const certificate = (browser: Browser) => picture(browser, ["شهادة", "الاسم: ليلى عمر الأمين"], { width: 1000, height: 440 });
const press = (page: Page) => page.getByRole("button", { name: "اعتماد", exact: true }).click();
/** The decision is kept on the device first, and then the screen moves on. */
async function approve(page: Page) {
  await expect(page).toHaveURL(/\/documents\/review\//);
  const at = page.url();
  await press(page);
  await expect(page).not.toHaveURL(at);
  await expect(bar(page)).toHaveText("متصل");
}
const row = (page: Page, text: string) => list(page, "المستندات").getByRole("listitem").or(list(page, "المستندات").getByRole("row")).filter({ hasText: text });

test("ملفات مختلفة تُرفع معاً، فتُعرف أنواعها وتجتمع في ملف صاحبها", async ({ browser, contextOptions }) => {
  const [phone, context] = await open(browser, "layla", contextOptions, undefined, "/archive/");
  await expect(phone.getByText("لا ملفات بعد.")).toBeVisible();
  await look(phone, "archive-empty");
  await phone.getByLabel("اختيار ملفات").setInputFiles([image("استمارة", await form(browser, "ليلى")),
    image("شهادة", await certificate(browser)), image("إشعار", await receipt(browser))]);

  // Nobody picked a batch or a type.
  await expect(phone).toHaveURL(/\/documents\/batch\//);
  await expect(phone.getByRole("heading", { name: /^وارد / })).toBeVisible();
  const batch = phone.url();
  for (const type of ["استمارة تسجيل", "شهادة", "إشعار تحويل"]) await expect(row(phone, type)).toHaveCount(1, { timeout: 30_000 });
  await look(phone, "batch-mixed");

  // The form: the name is corrected, and approving it opens a file for its owner.
  await row(phone, "استمارة تسجيل").getByRole("link").click();
  await expect(phone.getByLabel("نوع المستند").locator("option:checked")).toHaveText("استمارة تسجيل");
  await field(phone, "name").getByLabel(/الاسم/).fill("ليلى عمر الأمين الطيب");
  await look(phone, "review-mixed");
  await approve(phone);

  // The certificate has a name and no number: it waits, with the file it may belong to.
  await phone.goto(batch);
  await row(phone, "شهادة").getByRole("link").click();
  await expect(phone.getByLabel("نوع المستند").locator("option:checked")).toHaveText("شهادة");
  // Its number mixes letters and digits, so approving asks about it first.
  const certificateUrl = phone.url(), question = phone.getByRole("dialog", { name: "طابق الرقم مع الورقة" });
  await press(phone);
  await expect(question).toContainText("C-77");
  await look(phone, "review-check-number");
  await question.getByRole("button", { name: "أرجع إلى الورقة" }).click();
  await expect(question).toHaveCount(0);
  await expect(field(phone, "serial")).toBeInViewport();
  expect(phone.url()).toBe(certificateUrl);
  await expect(phone.getByText("للمراجعة", { exact: true })).toBeVisible();
  await press(phone);
  await question.getByRole("button", { name: "مطابق، اعتمد" }).click();
  await expect(phone).not.toHaveURL(certificateUrl);
  await expect(bar(phone)).toHaveText("متصل");
  await phone.goto("/archive/");
  await expect(list(phone, "الملفات")).toContainText("ليلى عمر الأمين الطيب");
  await expect(list(phone, "الملفات")).toContainText("11900423311");
  await expect(phone.getByText("عنصر واحد بانتظار المراجعة.")).toBeVisible(); // the receipt
  await look(phone, "archive-files");
  await phone.getByRole("button", { name: "بلا ملف (1)" }).click();
  await expect(phone.getByText("قد يكون لأحد هؤلاء.")).toBeVisible();
  await look(phone, "archive-waiting");
  await phone.getByRole("button", { name: "ليلى عمر الأمين الطيب، يطابق الاسم" }).click();
  await expect(phone.getByText("كل مستند معتمد في ملف صاحبه.")).toBeVisible();

  await phone.getByRole("button", { name: "ملفات الأشخاص" }).click();
  await phone.getByLabel("بحث باسم صاحب الملف أو رقمه").fill("١١٩٠٠٤٢٣٣١١");
  await phone.getByRole("button", { name: "بحث" }).click();
  await list(phone, "الملفات").getByRole("link").click();
  await expect(phone.getByRole("heading", { name: "مستنداته (2)" })).toBeVisible();
  await look(phone, "person-file");
  await phone.getByRole("button", { name: "تصحيح الاسم" }).click();
  await phone.getByLabel("اسم صاحب الملف").fill("ليلى عمر الأمين الطيب حسن");
  await phone.getByRole("button", { name: "حفظ" }).click();
  await expect(phone.getByRole("heading", { name: "ليلى عمر الأمين الطيب حسن" })).toBeVisible();

  // Moved by hand from its own screen, and then said to be about nobody.
  await list(phone, "مستندات الملف").getByRole("link").filter({ hasText: "شهادة" }).click();
  await phone.getByRole("button", { name: "انقله إلى ملف آخر" }).click();
  await phone.getByLabel("اسم صاحب المستند").fill("ليلى أخرى");
  await phone.getByRole("button", { name: "ابحث في الملفات" }).click();
  await expect(phone.getByText("لا ملف بهذا الاسم.")).toBeVisible();
  await phone.getByRole("button", { name: "افتح ملفاً جديداً بهذا الاسم" }).click();
  await expect(phone.getByRole("link", { name: "ليلى أخرى" })).toBeVisible();
  await look(phone, "whose-file");

  // Papers can be added with no network once the day's batch is known.
  await phone.goto("/archive/");
  await expect(list(phone, "الملفات").getByRole("link")).toHaveCount(2);
  await context.setOffline(true);
  await phone.getByLabel("اختيار ملفات").setInputFiles(image("ورقة", await form(browser, "بلا شبكة")));
  await expect(phone).toHaveURL(/\/documents\/batch\//);
  await expect(row(phone, "على الجهاز")).toHaveCount(1);
  await context.setOffline(false);
  await expect(row(phone, "استمارة تسجيل")).toHaveCount(2, { timeout: 30_000 });
});

test("نوع خاطئ يُصحَّح ويبقى ما كُتب، والسجل الفارغ لا يُعتمد", async ({ browser }) => {
  const [desk] = await open(browser, "layla", { ...desktop }, undefined, "/documents/");
  await desk.getByLabel("اختيار ملفات").setInputFiles(image("شهادة", await certificate(browser)));
  await expect(desk).toHaveURL(/\/documents\/batch\//);
  await expect(row(desk, "للمراجعة").filter({ hasText: "شهادة" }).or(row(desk, "يحتاج نظرك").filter({ hasText: "شهادة" })).first()).toBeVisible({ timeout: 30_000 });
  await look(desk, "batch-mixed-desktop");
  await row(desk, "شهادة").filter({ hasNotText: "معتمد" }).getByRole("link").first().click();
  // Letters and digits in one photographed number: marked until a person has looked at it.
  const serial = field(desk, "serial");
  await expect(serial.getByText("طابق ترتيبه مع الورقة")).toBeVisible();
  await serial.scrollIntoViewIfNeeded();
  await look(desk, "review-mixed-number-desktop");
  await serial.getByLabel(/رقم الشهادة/).fill("C-78");
  await expect(serial.getByText("طابق ترتيبه مع الورقة")).toHaveCount(0);
  await field(desk, "name").getByLabel(/الاسم|اسم/).fill("ليلى المصححة");
  await desk.getByLabel("نوع المستند").selectOption({ label: "كشف درجات" });
  await expect(field(desk, "student_id")).toBeVisible();
  await expect(field(desk, "name").getByLabel(/اسم/)).toHaveValue("ليلى المصححة");
  await look(desk, "review-mixed-desktop");
  await desk.getByLabel("نوع المستند").selectOption({ label: "نص، بلا حقول" });
  await expect(field(desk, "page-1")).toBeVisible();
  await field(desk, "page-1").getByLabel(/صفحة 1/).fill("");
  await press(desk);
  await expect(desk.getByText("السجل فارغ.")).toBeVisible();
  await field(desk, "page-1").getByLabel(/صفحة 1/).fill("خطاب شكر من العميد");
  await approve(desk);
  await desk.goto("/archive/?list=waiting");
  await expect(desk.getByText("خطاب شكر من العميد")).toBeVisible();
  await look(desk, "archive-waiting-desktop");
  await desk.getByRole("button", { name: "لا يخص شخصاً" }).click();
  await expect(desk.getByText("خطاب شكر من العميد")).toHaveCount(0);
  await desk.goto("/archive/");
  await expect(desk.getByLabel(/^بحث/)).toBeVisible();
  await look(desk, "archive-files-desktop");
});

test("الرقم المختلط الذي صُحِّح يُعتمد بلا سؤال", async ({ browser }) => {
  const [desk] = await open(browser, "layla", { ...desktop }, undefined, "/documents/");
  await desk.getByLabel("اختيار ملفات").setInputFiles(image("شهادة", await certificate(browser)));
  await expect(desk).toHaveURL(/\/documents\/batch\//);
  const waiting = row(desk, "شهادة").filter({ hasText: /للمراجعة|يحتاج نظرك/ });
  await expect(waiting.first()).toBeVisible({ timeout: 30_000 });
  await waiting.first().getByRole("link").first().click();
  await press(desk);
  const question = desk.getByRole("dialog", { name: "طابق الرقم مع الورقة" });
  await expect(question).toBeVisible();
  await look(desk, "review-check-number-desktop");
  await question.getByRole("button", { name: "أرجع إلى الورقة" }).click();
  await field(desk, "serial").getByLabel(/رقم الشهادة/).fill("77-C");
  await approve(desk);
  await expect(question).toHaveCount(0);
});

test("خطاب رسمي يُعرف، والمقترح من ترويسته يُميَّز عن المقروء", async ({ browser, contextOptions }) => {
  const [phone] = await open(browser, "layla", contextOptions, undefined, "/documents/");
  await phone.getByLabel("اختيار ملفات").setInputFiles(image("خطاب", await picture(browser, ["معهد الأفق للتدريب", "الموضوع: إفادة حضور"], { width: 1000, height: 700 })));
  await expect(phone).toHaveURL(/\/documents\/batch\//);
  await expect(row(phone, "خطاب رسمي")).toHaveCount(1, { timeout: 30_000 });
  await row(phone, "خطاب رسمي").getByRole("link").first().click();
  await expect(field(phone, "sender").getByLabel(/الجهة المرسلة/)).toHaveValue("معهد الأفق للتدريب");
  await expect(field(phone, "sender").getByText("مقترح، تأكد منه")).toBeVisible();
  await expect(field(phone, "subject").getByLabel(/الموضوع/)).toHaveValue("إفادة حضور");
  await expect(field(phone, "subject").getByText("مقروء", { exact: true })).toBeVisible();
  await expect(field(phone, "name").getByLabel(/الشخص المعني/)).toHaveValue("نهى سالم التجاني");
  await field(phone, "sender").scrollIntoViewIfNeeded();
  await look(phone, "review-letter");
  await approve(phone); // a suggestion does not stop the approval, and a new person gets a file
  await phone.goto("/archive/");
  await expect(list(phone, "الملفات")).toContainText("نهى سالم التجاني");

  // Found by words of its body that are in none of its four fields, spelled another way.
  await phone.getByRole("button", { name: "كل السجلات" }).click();
  const search = async (words: string) => {
    await phone.getByLabel(/^بحث بأي كلمة/).fill(words);
    await phone.getByRole("button", { name: "بحث" }).click();
  };
  await search("مقيده بالمعهد");
  await expect(list(phone, "السجلات")).toContainText("من نص المستند كما قُرئ:");
  await expect(list(phone, "السجلات").locator("b:visible")).toHaveText("مقيدة");
  await look(phone, "archive-letter-text");
  await phone.setViewportSize(desktop.viewport);
  await expect(list(phone, "السجلات").locator("b:visible")).toHaveText("مقيدة");
  await look(phone, "archive-letter-text-desktop");
  await search("إفادة"); // it is in a field, so nothing more is said
  await expect(list(phone, "السجلات")).toContainText("إفادة حضور");
  await expect(phone.getByText("من نص المستند")).toHaveCount(0);
  await search("المنطاد");
  await expect(phone.getByText("لا سجل معتمد بهذا البحث.")).toBeVisible();
});

test("مورّد مقترح من أعلى الفاتورة يُسأل عنه قبل الاعتماد، والفاتورة تُوجد بنصها", async ({ browser }) => {
  const [desk] = await open(browser, "layla", { ...desktop }, undefined, "/documents/");
  await desk.getByLabel("اختيار ملفات").setInputFiles(image("فاتورة", await picture(browser, ["مكتبة الركن", "فاتورة رقم: 3308"], { width: 1000, height: 900 })));
  await expect(desk).toHaveURL(/\/documents\/batch\//);
  await expect(row(desk, "فاتورة")).toHaveCount(1, { timeout: 30_000 });
  await row(desk, "فاتورة").getByRole("link").first().click();
  await expect(field(desk, "supplier").getByLabel(/المورّد/)).toHaveValue("مكتبة الركن");
  await expect(field(desk, "supplier").getByText("مقترح، تأكد منه")).toBeVisible();
  await press(desk);
  const question = desk.getByRole("dialog", { name: "طابق الاسم مع الورقة" });
  await expect(question).toContainText("مكتبة الركن");
  await look(desk, "review-check-supplier-desktop");
  await question.getByRole("button", { name: "أرجع إلى الورقة" }).click();
  await field(desk, "supplier").getByLabel(/المورّد/).fill("مكتبة الركن الحديثة");
  await approve(desk); // corrected by a person: nothing to ask
  await desk.goto("/archive/?list=records");
  const search = async (words: string) => {
    await desk.getByLabel(/^بحث بأي كلمة/).fill(words);
    await desk.getByRole("button", { name: "بحث" }).click();
  };
  await search("شاحنه");
  await expect(list(desk, "السجلات")).toContainText("من نص المستند كما قُرئ:");
  await expect(list(desk, "السجلات").locator("b:visible")).toHaveText("بشاحنة");
  await search("التوقيع");
  await expect(desk.getByText("لا سجل معتمد بهذا البحث.")).toBeVisible();
});

test("قوائم الأرشيف تتبدل فوراً ولو لم تصل ملفات الصفحات بعد", async ({ browser }) => {
  const [desk] = await open(browser, "layla", { ...desktop, serviceWorkers: "block" }, undefined, "/documents/");
  await desk.route(/\.txt(\?|$)/, () => {}); // a weak network: these never come
  await desk.goto("/archive/");
  await desk.getByRole("button", { name: "كل السجلات" }).click();
  await expect(desk.getByLabel(/^بحث بأي كلمة/)).toBeVisible();
  await expect(desk).toHaveURL(/\/archive\/\?list=records$/);
  await desk.reload(); // the address holds the list
  await expect(desk.getByLabel(/^بحث بأي كلمة/)).toBeVisible();
  await desk.getByRole("button", { name: "ملفات الأشخاص" }).click();
  await expect(desk.getByLabel("بحث باسم صاحب الملف أو رقمه")).toBeVisible();
});
