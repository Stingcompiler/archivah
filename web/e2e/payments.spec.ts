import { expect, type Page, test } from "@playwright/test";
import { bar, bringFile, closeAll, desktop, look, open, receipt, statement, today } from "./helpers";

test.afterEach(({ browser }) => closeAll(browser));

const claims = (page: Page, text: string) =>
  page.getByRole("list", { name: "المطالبات" }).or(page.getByRole("table", { name: "المطالبات" })).getByRole("link").filter({ hasText: text });
const tab = (page: Page, name: string) => page.getByRole("group", { name: "القائمة" }).getByRole("button", { name: new RegExp(`^${name}`) });

async function enter(page: Page, payer: string, reference: string, amount: string, name?: string) {
  await page.goto("/claims/new/");
  await page.getByLabel("رقم الدافع").fill(payer);
  if (name) await page.getByLabel("اسم الدافع").fill(name);
  await page.getByLabel("رقم العملية").fill(reference);
  await page.getByLabel(/^المبلغ/).fill(amount);
  await page.getByRole("button", { name: "حفظ", exact: true }).click();
  await expect(page).toHaveURL(/\/claims\/$/);
}
async function bring(page: Page, rows: [string, string, string, number][]) {
  await page.goto("/statements/");
  await bringFile(page, statement(rows));
}
let serial = 40_010_000 + Math.floor(Math.random() * 1e6) * 10;
const next = () => String(++serial);

test("القبول: مطالبة تُدخل بلا اتصال وتُعتمد بعد الاتصال دون تكرار", async ({ browser, contextOptions }) => {
  const [phone, context] = await open(browser, "khalid", contextOptions);
  const reference = next();
  await phone.goto("/claims/new/"); // while there is a network, so the payer's name is found
  await context.setOffline(true);
  await phone.getByLabel("اختر من الصور").setInputFiles({ name: "r.jpg", mimeType: "image/jpeg", buffer: await receipt(browser) });
  await expect(phone.getByAltText("الإشعار الملتقط")).toBeVisible();
  await phone.getByLabel("رقم الدافع").fill("1001");
  await phone.getByLabel("اسم الدافع").fill("أحمد عثمان");
  await phone.getByLabel("رقم العملية").fill(reference);
  await phone.getByLabel(/^المبلغ/).fill("٧٧٬٠٠٠٫٥٠");
  await phone.getByRole("button", { name: "حفظ", exact: true }).click();
  await expect(phone.getByTestId("mine")).toContainText("على الجهاز");
  await expect(bar(phone)).toHaveText("بلا اتصال · عنصر واحد بانتظار الرفع");

  // The app is closed and opened again with no network, and then the network returns.
  await phone.close();
  const again = await context.newPage();
  await again.goto("/claims/");
  await expect(again.getByTestId("mine")).toContainText(reference);
  await context.setOffline(false);
  await expect(bar(again)).toHaveText("متصل");
  await expect(again.getByTestId("mine").getByRole("listitem").filter({ hasText: reference })).toContainText("بانتظار الكشف");
  await again.goto("/pending/");
  await expect(again.getByText("لا شيء بانتظار الرفع.")).toBeVisible();

  const [desk] = await open(browser, "fatima", desktop);
  await bring(desk, [[today(), "تحويل وارد", reference, 77000.5], [today(), "تحويل آخر", next(), 100]]);
  await expect(desk.getByText("مقبول").first()).toBeVisible();
  await expect(desk.getByText("مطالبات طابقت حركات").locator("..")).toContainText("1");
  await desk.goto("/claims/");
  await tab(desk, "مطابق").click();
  await expect(claims(desk, "أحمد عثمان").first()).toBeVisible();
  await desk.getByLabel(/^بحث/).fill(reference);
  await expect(desk.getByRole("table").getByRole("row")).toHaveCount(2); // one heading, one claim
  await desk.getByRole("button", { name: "اعتماد المعروض (1)" }).click();
  await desk.getByRole("dialog").getByRole("button", { name: "اعتماد 1" }).click();
  await expect(desk.getByText("لا نتيجة لهذا البحث")).toBeVisible();
  await tab(desk, "معتمد").click();
  await desk.getByRole("table").getByRole("link").click();
  await expect(desk.getByText("اعتُمدت")).toBeVisible();
  await expect(desk.getByAltText("صورة إشعار السداد")).toBeVisible();
  await expect(desk.getByText("إثبات السداد هو الحركة في كشف الحساب")).toBeVisible();

  await again.goto("/claims/");
  await expect(again.getByTestId("mine").getByRole("listitem").filter({ hasText: reference })).toHaveCount(1);
  await expect(again.getByTestId("mine").getByRole("listitem").filter({ hasText: reference })).toContainText("معتمد");
});

test("الصورة تملأ الحقول، والموظف يراجعها", async ({ browser, contextOptions }) => {
  const [phone] = await open(browser, "khalid", contextOptions, undefined, "/claims/new/");
  await phone.getByLabel("رقم الدافع").fill("1002");
  await expect(phone.getByLabel("اسم الدافع")).toHaveValue("سلمى إدريس");
  await phone.getByLabel("اختر من الصور").setInputFiles({ name: "r.jpg", mimeType: "image/jpeg", buffer: await receipt(browser) });
  await expect(phone.getByText("مُلئت الحقول من الصورة. راجعها قبل الحفظ.")).toBeVisible({ timeout: 20_000 });
  await expect(phone.getByLabel("رقم العملية")).toHaveValue("90010012345");
  await expect(phone.getByLabel(/^المبلغ/)).toHaveValue("77,000.50");
  await expect(phone.getByLabel("تاريخ السداد")).toHaveValue("2026-12-20");
});

test("المبلغ المختلف يُعتمد بسبب، ويُلغى، والمرفوض يحتاج سبباً", async ({ browser }) => {
  const [desk] = await open(browser, "fatima", desktop);
  const [one, two] = [next(), next()];
  await enter(desk, "1002", one, "500");
  await enter(desk, "1003", two, "900");
  await expect(bar(desk)).toHaveText("متصل");
  await bring(desk, [[today(), "إيداع", one, 450], [today(), "إيداع", next(), 75]]);
  await expect(desk.getByText("مقبول").first()).toBeVisible();

  await desk.goto("/claims/");
  await desk.getByLabel(/^بحث/).fill(one);
  await claims(desk, "سلمى إدريس").first().click();
  await expect(desk.getByText("رقم العملية موجود في الكشف بمبلغ مختلف.")).toBeVisible();
  const accept = desk.getByRole("button", { name: "اعتماد", exact: true });
  await expect(accept).toBeDisabled();
  await desk.getByRole("checkbox", { name: /رقم العملية نفسه/ }).check();
  await expect(desk.getByText("الفرق", { exact: true }).locator("..")).toContainText("-50.00");
  await desk.getByLabel("سبب القرار").fill("باقي الرسوم الشهر القادم");
  await expect(accept).toBeDisabled(); // the difference is accepted on purpose or not at all
  await desk.getByRole("checkbox", { name: /أعتمد 450.00 فقط/ }).check();
  await accept.click();
  await expect(desk.getByText("الحركات المخصصة")).toBeVisible();
  await desk.getByRole("button", { name: "إلغاء الاعتماد" }).click();
  await desk.getByLabel("سبب الإلغاء").fill("خطأ في الدافع");
  await desk.getByRole("dialog").getByRole("button", { name: "إلغاء الاعتماد" }).click();
  await expect(desk.getByText("أُلغي تخصيصها")).toBeVisible();
  await expect(desk.getByText("أُلغي اعتمادها")).toBeVisible();

  await desk.goto("/claims/");
  await desk.getByLabel(/^بحث/).fill(two);
  await claims(desk, "ياسر الطيب").first().click();
  await expect(desk.getByRole("button", { name: "رفض" })).toBeDisabled();
  await desk.getByLabel("سبب القرار").fill("لا أثر له في الكشف");
  await desk.getByRole("button", { name: "رفض" }).click();
  await desk.getByRole("dialog").getByRole("button", { name: "رفض" }).click();
  await expect(desk.getByText("رُفضت")).toBeVisible();

  // The period's report, on screen and as a file.
  await desk.goto("/report/");
  await expect(desk.getByText("سجل مُعدّ من إشعارات رفعها المستخدم، وليس كشف حساب بنكي.")).toBeVisible();
  const file = desk.waitForEvent("download");
  await desk.getByRole("button", { name: "تنزيل Excel" }).click();
  expect((await file).suggestedFilename()).toMatch(/^archivah-.*\.xlsx$/);
});

test("كشف بلا عناوين معروفة تُحدد أعمدته، وكشف مكسور يُرفض بصفه", async ({ browser }) => {
  const [desk] = await open(browser, "fatima", desktop, undefined, "/statements/");
  const csv = (rows: string[]) => ({ name: "كشف.csv", mimeType: "text/csv", buffer: Buffer.from(rows.join("\n"), "utf8") });
  const day = today();
  await bringFile(desk, csv(["س1,س2,س3,س4,س5", `${day},وارد,0,300.00,1300.00`, `${day},وارد,0,20.00,1320.00`]));
  await expect(desk.getByText("لم نتعرف على أعمدة هذا الملف")).toBeVisible();
  for (const [i, role] of ["date", "description", "debit", "credit", "balance"].entries())
    await desk.getByLabel(new RegExp(`^العمود ${i + 1}`)).selectOption(role);
  await desk.getByRole("button", { name: "متابعة" }).click();
  await expect(desk.getByText("مقبول").first()).toBeVisible();
  await bringFile(desk, csv(
    ["التاريخ,البيان,مدين,دائن,الرصيد", `${day},وارد,0,300.00,1300.00`, `${day},وارد,0,20.00,1999.00`]));
  await expect(desk.getByText("لا يطابق ما قبله").first()).toBeVisible();
});

test("القبول: مؤسسة جديدة تُعِدّ نفسها دون مساعدة", async ({ browser, contextOptions }) => {
  const [admin] = await open(browser, "nada", contextOptions);
  await admin.getByRole("link", { name: "أكمل الإعداد" }).click();
  await admin.getByLabel("اسم المؤسسة").fill("معهد النيل");
  const forward = admin.getByRole("button", { name: /^(التالي|لاحقاً، وأكمل|إنهاء الإعداد)$/ });
  await forward.click();
  await admin.getByLabel("البنك").fill("بنك الاختبار");
  await admin.getByLabel("رقم الحساب").fill("٥٥٦٦٧٧");
  await admin.getByRole("button", { name: "إضافة الحساب" }).click();
  await expect(admin.getByRole("listitem").filter({ hasText: "556677" })).toBeVisible();
  await forward.click();
  await admin.getByLabel("رفع القائمة").setInputFiles({ name: "قائمة.csv", mimeType: "text/csv",
    buffer: Buffer.from("الرقم,الاسم,الهاتف\n2001,هالة محمد,0912000001\n2002,عادل آدم,\n", "utf8") });
  await expect(admin.getByText("أُضيف 2 وحُدّث 0.")).toBeVisible();
  await forward.click();
  await bringFile(admin, statement([[today(), "وارد", "77012345", 250], [today(), "وارد", "77012346", 30]]));
  await expect(admin.getByText("مقبول")).toBeVisible();
  await forward.click();
  const address = `nile-${Date.now()}`;
  await admin.getByLabel("عنوان الصفحة").fill(address);
  await admin.getByLabel("الصفحة مفتوحة للدافعين").check();
  await admin.getByRole("button", { name: "حفظ", exact: true }).click();
  await expect(admin.getByLabel("رابط الصفحة")).toHaveValue(new RegExp(`/pay/${address}$`));
  await forward.click();
  await admin.getByLabel("الاسم").fill("بدر");
  await admin.getByLabel("البريد الإلكتروني أو رقم الهاتف").fill(`badr${Date.now()}@example.test`);
  await admin.getByRole("button", { name: "إنشاء رابط الدعوة" }).click();
  const link = await admin.getByLabel("رابط دعوة بدر").inputValue();
  await forward.click();
  await expect(admin).toHaveURL(/\/claims\/$/);
  await expect(admin.getByRole("link", { name: "أكمل الإعداد" })).toHaveCount(0);

  // Whoever was invited joins with the link alone.
  const guest = await (await browser.newContext(contextOptions)).newPage();
  await guest.goto(link);
  await expect(guest.getByText("دعوة للعمل في معهد النيل")).toBeVisible();
  await guest.getByLabel("كلمة المرور").fill("browser tests only");
  await guest.getByRole("button", { name: "انضمام" }).click();
  await expect(guest.getByRole("heading", { name: "المطالبات" })).toBeVisible();

  // And a payer uses the page: first online, then with the network gone in the middle.
  const payerContext = await browser.newContext(contextOptions);
  const payer = await payerContext.newPage();
  await payer.goto(`/pay/${address}`);
  await expect(payer.getByRole("heading", { name: "معهد النيل" })).toBeVisible();
  await payer.getByLabel("رقمك لدى المؤسسة").fill("9999");
  await payer.getByLabel("رقم العملية").fill("77012345");
  await payer.getByLabel("المبلغ").fill("250");
  await payer.getByRole("button", { name: "إرسال" }).click();
  await expect(payer.getByText("هذا الرقم غير مسجل لدى المؤسسة")).toBeVisible();
  await payer.getByLabel("رقمك لدى المؤسسة").fill("2001");
  await payer.getByRole("button", { name: "إرسال" }).click();
  await expect(payer.getByText("الرقم المرجعي:")).toHaveText(/\d+/);

  await payer.waitForFunction(() => navigator.serviceWorker.controller !== null);
  await payer.getByRole("button", { name: "إدخال سداد آخر" }).click();
  await payerContext.setOffline(true);
  await payer.getByLabel("رقمك لدى المؤسسة").fill("2002");
  await payer.getByLabel("رقم العملية").fill("77012346");
  await payer.getByLabel("المبلغ").fill("30");
  await payer.getByLabel("أرفق صورة").setInputFiles({ name: "r.jpg", mimeType: "image/jpeg", buffer: await receipt(browser) });
  await payer.getByRole("button", { name: "إرسال" }).click();
  await expect(payer.getByText("محفوظ على جهازك، ولم يصل بعد")).toBeVisible();
  await payer.reload(); // the phone reopens the page with no network
  await expect(payer.getByText("محفوظ على جهازك، ولم يصل بعد")).toBeVisible();
  await payerContext.setOffline(false);
  await expect(payer.getByText("الرقم المرجعي:")).toHaveText(/\d+/, { timeout: 20_000 });
  await payer.reload();
  await expect(payer.getByLabel("رقم العملية")).toHaveValue(""); // nothing of theirs is left on the phone

  await admin.goto("/claims/");
  await tab(admin, "مطابق").click();
  await expect(claims(admin, "هالة محمد")).toHaveCount(1);
  await expect(claims(admin, "عادل آدم")).toHaveCount(1);
});

test("المراجع يرى ولا يقرر، وموظف الإدخال لا يصل إلى الكشف", async ({ browser, contextOptions }) => {
  const [reviewer] = await open(browser, "rania", desktop);
  await expect(reviewer.getByRole("link", { name: "كشوف الحساب" })).toBeVisible();
  await expect(reviewer.getByRole("link", { name: "مطالبة جديدة" })).toHaveCount(0);
  await reviewer.goto("/statements/");
  await expect(reviewer.getByText("الكشوف السابقة")).toBeVisible();
  await expect(reviewer.getByLabel("رفع كشف حساب")).toHaveCount(0);
  const [clerk] = await open(browser, "khalid", contextOptions);
  await clerk.goto("/more/");
  await expect(clerk.getByRole("link", { name: "كشوف الحساب" })).toHaveCount(0);
  await clerk.goto("/transfers/");
  await expect(clerk.getByText("لا تسمح صلاحيتك")).toBeVisible();
});

test("تاريخ يُقرأ على وجهين يُسأل عنه مرة واحدة", async ({ browser }) => {
  const [desk] = await open(browser, "fatima", desktop, undefined, "/statements/");
  await bringFile(desk, statement([["02/03/2026", "وارد", next(), 5], ["04/03/2026", "وارد", next(), 6]]));
  const question = desk.getByText(/ما معنى التاريخ/);
  await expect(question).toContainText("02/03/2026");
  await look(desk, "date-question");
  await question.locator("..").getByRole("button").first().click(); // the day first
  await expect(desk.getByText("مقبول").first()).toBeVisible();
  await expect(question).toHaveCount(0);
  await desk.reload();
  await bringFile(desk, statement([["05/03/2026", "وارد", next(), 7], ["06/03/2026", "وارد", next(), 8]]));
  await expect(desk.getByText("مطالبات طابقت حركات").first()).toBeVisible();
  await expect(question).toHaveCount(0);
});

test("ما كُتب في المطالبة يبقى إن أُغلق التطبيق، والمرفوضة تُصحَّح", async ({ browser, contextOptions }) => {
  const [phone, context] = await open(browser, "khalid", contextOptions);
  const reference = next();
  await phone.goto("/claims/new/");
  await phone.getByLabel("اختر من الصور").setInputFiles({ name: "r.jpg", mimeType: "image/jpeg", buffer: await receipt(browser) });
  await expect(phone.getByAltText("الإشعار الملتقط")).toBeVisible();
  await phone.getByLabel("اسم الدافع").fill("سعاد");
  await phone.close();
  const again = await context.newPage();
  await again.goto("/claims/new/");
  await expect(again.getByText("هذا ما كتبته ولم تحفظه.")).toBeVisible();
  await expect(again.getByLabel("اسم الدافع")).toHaveValue("سعاد");
  await expect(again.getByAltText("الإشعار الملتقط")).toBeVisible();
  await again.getByLabel("رقم العملية").fill("");
  await again.getByRole("button", { name: "حفظ", exact: true }).click();
  await expect(again.getByLabel("رقم العملية")).toBeFocused(); // the first thing that is wrong
  await again.getByLabel("رقم العملية").fill(reference);
  await again.getByLabel(/^المبلغ/).fill("50");
  // The server refuses what the form lets through: a date from another age.
  await again.getByLabel("تاريخ السداد").fill("2001-01-01");
  await again.getByRole("button", { name: "حفظ", exact: true }).click();
  await expect(again).toHaveURL(/\/claims\/$/);
  await again.goto("/pending/");
  await expect(again.getByRole("button", { name: "أرسل بلا صورة" })).toBeVisible();
  await look(again, "refused-claim");
  await again.getByRole("link", { name: "صحّح البيانات" }).click();
  await expect(again.getByLabel("رقم العملية")).toHaveValue(reference);
  await again.getByLabel("تاريخ السداد").fill(today());
  await again.getByRole("button", { name: "حفظ", exact: true }).click();
  await expect(again.getByTestId("mine").getByRole("listitem").filter({ hasText: reference })).toHaveCount(1);
  await again.goto("/pending/");
  await expect(again.getByText("لا شيء بانتظار الرفع.")).toBeVisible();
});

test("كشف رُفع خطأً يُبطل بسبب، ولا يُبطل وعليه مطالبة معتمدة", async ({ browser }) => {
  const [desk] = await open(browser, "fatima", desktop);
  const reference = next();
  await enter(desk, "1002", reference, "31000");
  await bring(desk, [[today(), "تحويل وارد", reference, 31000], [today(), "تحويل آخر", next(), 100]]);
  await expect(desk.getByText("مقبول").first()).toBeVisible();
  await desk.goto("/claims/");
  await tab(desk, "مطابق").click();
  await desk.getByLabel(/^بحث/).fill(reference);
  await expect(desk.getByRole("table").getByRole("row")).toHaveCount(2);
  await desk.getByRole("button", { name: "اعتماد المعروض (1)" }).click();
  await desk.getByRole("dialog").getByRole("button", { name: "اعتماد 1" }).click();
  await expect(desk.getByText("لا نتيجة لهذا البحث")).toBeVisible();

  const first = desk.getByRole("table", { name: "كشوف الحساب" }).getByRole("link").first();
  const asking = desk.getByRole("dialog", { name: "إبطال الكشف" });
  await desk.goto("/statements/");
  await first.click();
  await desk.getByRole("button", { name: "إبطال الكشف" }).click();
  await asking.getByLabel("السبب").fill("رُفع بالخطأ");
  await look(desk, "statement-void");
  await asking.getByRole("button", { name: "إبطال الكشف" }).click();
  await expect(asking.getByRole("alert")).toContainText("ألغِ اعتمادها أولاً");

  const mistaken = next();
  await bring(desk, [[today(), "تحويل من حساب آخر", mistaken, 555], [today(), "تحويل آخر", next(), 100]]);
  await expect(desk.getByText("مقبول").first()).toBeVisible();
  await desk.goto("/statements/");
  await first.click();
  await desk.getByRole("button", { name: "إبطال الكشف" }).click();
  await asking.getByRole("button", { name: "إبطال الكشف" }).click();
  await expect(asking.getByRole("alert")).toHaveText("اكتب سبب القرار.");
  await asking.getByLabel("السبب").fill("رُفع بالخطأ");
  await asking.getByRole("button", { name: "إبطال الكشف" }).click();
  await expect(desk.getByText(/أُبطل في .* بقرار من فاطمة\. السبب: رُفع بالخطأ/)).toBeVisible();
  await expect(desk.getByRole("button", { name: "إبطال الكشف" })).toHaveCount(0);
  await look(desk, "statement-voided");
  await desk.goto("/transfers/");
  await tab(desk, "الكل").click();
  await desk.getByLabel(/^بحث/).fill(reference);
  await desk.getByLabel(/^بحث/).press("Enter");
  await expect(desk.getByRole("table").getByRole("row")).toHaveCount(2); // the statement that still stands
  await desk.getByLabel(/^بحث/).fill(mistaken);
  await desk.getByLabel(/^بحث/).press("Enter");
  await expect(desk.getByText("لا نتيجة لهذا البحث")).toBeVisible();
});
