import { writeFileSync } from "node:fs";
import { type Browser, expect, type Page, test } from "@playwright/test";
import { readFileSync } from "node:fs";
import { bar, closeAll, desktop, form, look, open } from "./helpers";

test.afterEach(({ browser }) => closeAll(browser));

const docs = (page: Page) => page.getByRole("list", { name: "المستندات" }).or(page.getByRole("table", { name: "المستندات" })).getByRole("link");
const field = (page: Page, key: string) => page.locator(`[data-field=${key}]`);
const file = async (browser: Browser, name: string) => ({ name: `${name}.jpg`, mimeType: "image/jpeg", buffer: await form(browser, name) });
const addFiles = (page: Page) => page.getByLabel("إضافة صور أو PDF");

async function newBatch(page: Page, name: string, kind?: string) {
  await page.goto("/documents/");
  await page.getByRole("button", { name: "دفعة جديدة" }).click();
  await page.getByLabel("اسم الدفعة").fill(name);
  if (kind) await page.getByLabel("نوع المستندات").selectOption({ label: kind });
  await page.getByRole("button", { name: "إنشاء" }).click();
  await expect(page.getByRole("heading", { name })).toBeVisible();
}

test("القبول: دفعة تُصوَّر وتُراجَع بلا اتصال ثم تُصدَّر", async ({ browser, contextOptions, browserName }) => {
  const [phone, context] = await open(browser, "khalid", contextOptions);
  await newBatch(phone, "استمارات الميدان");
  const batch = phone.url();
  if (browserName === "chromium") await context.grantPermissions(["camera"]);

  // Two pages with no network. Chrome has a camera here; the other engine uses the phone's own.
  await context.setOffline(true);
  await phone.getByRole("link", { name: "تصوير مستندات" }).click();
  for (let i = 0; i < 2; i++) {
    if (browserName === "chromium") {
      await phone.getByRole("button", { name: "التقط الصفحة" }).click();
      await phone.getByRole("button", { name: "اقبل اللقطة" }).click();
    } else {
      await phone.getByLabel("صوّر صفحة").setInputFiles(await file(browser, `ورقة ${i}`));
    }
    await expect(phone.getByText(`المستندات: ${i + 1}`)).toBeVisible();
  }
  await phone.close();
  const again = await context.newPage();
  await again.goto(batch);
  await expect(docs(again)).toHaveCount(2);
  await expect(docs(again).first()).toContainText("على الجهاز");
  await expect(bar(again)).toHaveText("بلا اتصال · عنصران بانتظار الرفع");
  await context.setOffline(false);
  await expect(docs(again).first()).toContainText("يحتاج نظرك", { timeout: 30_000 });
  await expect(docs(again)).toHaveCount(2);

  // Taken for reviewing, and then the network goes again.
  await again.getByRole("button", { name: "تنزيل للمراجعة" }).click();
  await expect(again.getByText("على هذا الجهاز 2 سجل محجوز لك")).toBeVisible();
  await context.setOffline(true);
  await again.reload();
  await again.getByRole("link", { name: "ابدأ المراجعة" }).click();
  for (const [i, name] of ["أمل حسن الطيب إبراهيم", "أمل الثانية"].entries()) {
    await expect(again.getByRole("img", { name: "صورة الصفحة 1" })).toBeVisible();
    await expect(field(again, "name").getByLabel("1. الاسم")).toHaveValue("أمل حسن الطيب");
    await field(again, "name").getByLabel("1. الاسم").fill(name);
    await expect(field(again, "name")).toContainText("المقروء أصلاً: أمل حسن الطيب");
    await again.getByRole("button", { name: "اعتماد", exact: true }).click();
    if (!i) await expect(again.getByRole("button", { name: "اعتماد", exact: true })).toBeVisible();
  }
  await expect(again.getByText("أُنجز 2 من 2، والباقي 0")).toBeVisible();
  await expect(bar(again)).toHaveText("بلا اتصال · عنصران بانتظار الرفع");
  await context.setOffline(false);
  await expect(bar(again)).toHaveText("متصل");
  await expect(again.getByText("يخرج من المنصة المعتمد فقط: 2 سجل.")).toBeVisible();

  const download = again.waitForEvent("download");
  await again.getByRole("button", { name: "تنزيل JSON" }).click();
  const { records } = JSON.parse(readFileSync(await (await download).path(), "utf8")) as { records: { values: Record<string, string> }[] };
  expect(records.map((r) => r.values.name).sort()).toEqual(["أمل الثانية", "أمل حسن الطيب إبراهيم"].sort());
  expect(records[0]!.values.birth_date).toBe("2004-03-04");
  await again.getByRole("button", { name: "إنهاء الدفعة" }).click();
  await again.getByRole("dialog").getByRole("button", { name: "إنهاء الدفعة" }).click();
  await expect(again.getByText("مكتملة")).toBeVisible();
});

test("مستند بأكثر من صفحة، ولا يضيع ما قُبل إن أُغلق التطبيق", async ({ browser, contextOptions }) => {
  const [phone, context] = await open(browser, "khalid", { ...contextOptions, permissions: [] });
  await newBatch(phone, "صفحات متعددة");
  await phone.getByRole("link", { name: "تصوير مستندات" }).click();
  await phone.getByLabel("كل لقطة مستند مستقل").uncheck();
  const camera = phone.getByLabel("صوّر صفحة");
  const shoot = async (page: Page, name: string) => {
    if (await camera.isVisible().catch(() => false) || !(await page.getByRole("button", { name: "التقط الصفحة" }).isVisible()))
      await page.getByLabel("صوّر صفحة").setInputFiles(await file(browser, name));
    else {
      await page.getByRole("button", { name: "التقط الصفحة" }).click();
      await page.getByRole("button", { name: "اقبل اللقطة" }).click();
    }
  };
  await expect(phone.getByText("جارٍ فتح الكاميرا")).toHaveCount(0);
  await shoot(phone, "أ");
  await expect(phone.getByText("صفحات هذا المستند: 1")).toBeVisible();
  const at = phone.url();
  await phone.close();
  const again = await context.newPage();
  await again.goto(at);
  await expect(again.getByText("صفحات هذا المستند: 1")).toBeVisible();
  await expect(again.getByText("جارٍ فتح الكاميرا")).toHaveCount(0);
  await shoot(again, "ب");
  await expect(again.getByText("صفحات هذا المستند: 2")).toBeVisible();
  await again.getByRole("button", { name: "إنهاء المستند" }).click();
  await again.getByRole("link", { name: "إغلاق الكاميرا" }).click();
  await expect(docs(again)).toHaveCount(1);
  await expect(docs(again).first()).toContainText("يحتاج نظرك", { timeout: 30_000 });
  await docs(again).first().click();
  await again.getByRole("button", { name: "التالية" }).click();
  await expect(again.getByText("صفحة 2 من 2")).toBeVisible();
  await expect(again.getByRole("img", { name: "صورة الصفحة 2" })).toBeVisible();
});

test("تصحيح متأخر من جهاز آخر يصير تعارضاً في حقله، ولا يُعتمد بصمت", async ({ browser, contextOptions }) => {
  const [phone, context] = await open(browser, "khalid", contextOptions);
  await newBatch(phone, "تعارض");
  await addFiles(phone).setInputFiles(await file(browser, "ورقة"));
  await expect(docs(phone).first()).toContainText("يحتاج نظرك", { timeout: 30_000 });
  await phone.getByRole("button", { name: "تنزيل للمراجعة" }).click();
  await expect(phone.getByText("على هذا الجهاز 1 سجل محجوز لك")).toBeVisible();
  const batch = phone.url();
  await docs(phone).first().click();
  await expect(phone).toHaveURL(/\/documents\/review\//);
  const review = phone.url();
  await expect(field(phone, "program").getByLabel(/البرنامج/)).toHaveValue("المحاسبة");

  // Someone else sees who holds it, and gets it once it is given back.
  const [desk] = await open(browser, "fatima", desktop, undefined, new URL(review).pathname + new URL(review).search);
  await expect(desk.getByText("هذا السجل محجوز الآن لدى خالد.")).toBeVisible();
  await expect(desk.getByRole("button", { name: "اعتماد", exact: true })).toHaveCount(0);
  await phone.goto(batch);
  await phone.getByRole("button", { name: "أعد ما حجزته" }).click();
  await expect(phone.getByText("نزّل جزءاً من الدفعة")).toBeVisible();
  await phone.goto(review);
  await expect(field(phone, "program").getByLabel(/البرنامج/)).toBeVisible();
  await phone.goto(batch);
  await phone.getByRole("button", { name: "أعد ما حجزته" }).click();
  await expect(phone.getByText("نزّل جزءاً من الدفعة")).toBeVisible();
  await context.setOffline(true);
  await phone.goto(review);
  await field(phone, "program").getByLabel(/البرنامج/).fill("إدارة أعمال");

  await desk.reload();
  await field(desk, "program").getByLabel(/البرنامج/).fill("اقتصاد");
  await desk.getByRole("button", { name: "حفظ فقط" }).click();
  await expect(bar(desk)).toHaveText("متصل");
  await expect(docs(desk).first()).toBeVisible();

  await phone.getByRole("button", { name: "اعتماد", exact: true }).click();
  await context.setOffline(false);
  await phone.getByRole("link", { name: /المنتظر/ }).click();
  await expect(phone.getByText("تغيّر الحقل «البرنامج»")).toBeVisible();
  await expect(phone.getByText("إدارة أعمال")).toBeVisible();
  await expect(phone.getByText("اقتصاد")).toBeVisible();
  await phone.getByRole("button", { name: "أبقِ قيمتي" }).click();
  await expect(phone.getByText("لا شيء بانتظار الرفع.")).toBeVisible();
  await phone.goto(batch);
  await expect(docs(phone).first()).not.toContainText("معتمد");
  await docs(phone).first().click();
  await expect(field(phone, "program").getByLabel(/البرنامج/)).toHaveValue("إدارة أعمال");
});

test("قالب من الصفر، والأرشيف، ورمز تحقق يتوقف عند إلغائه", async ({ browser }) => {
  const [admin] = await open(browser, "amal", { ...desktop, serviceWorkers: "block" }, undefined, "/templates/");
  await admin.getByRole("link", { name: "قالب جديد" }).click();
  await admin.getByLabel("صورة النموذج").setInputFiles(await file(browser, "نموذج"));
  await expect(admin.getByAltText("نموذج المستند")).toBeVisible();
  await admin.getByLabel("اسم القالب").fill("بطاقة طالب");
  const words = [["الاسم", "text"], ["البرنامج", "choice"]] as const;
  for (const [i, [label, type]] of words.entries()) {
    await admin.getByRole("button", { name: "أضف حقلاً" }).click();
    await admin.getByLabel("اسم الحقل").nth(i).fill(label);
    await admin.getByLabel("نوعه").nth(i).selectOption(type);
  }
  await admin.getByLabel("القيم المسموحة").fill("المحاسبة، الاقتصاد");
  await admin.getByLabel("لا يكون فارغاً").first().check();
  await admin.getByRole("button", { name: "حفظ القالب" }).click();
  await expect(admin.getByRole("link", { name: /بطاقة طالب/ })).toBeVisible();

  await newBatch(admin, "بطاقات", "بطاقة طالب");
  await addFiles(admin).setInputFiles(await file(browser, "بطاقة"));
  await expect(docs(admin).first()).toBeVisible();
  await expect(admin.getByRole("table", { name: "المستندات" })).toContainText("للمراجعة", { timeout: 30_000 });
  await docs(admin).first().click();
  const name = `هبة ${Date.now()}`;
  await field(admin, "field_1").getByLabel(/الاسم/).fill("");
  await admin.getByRole("button", { name: "اعتماد", exact: true }).click();
  await expect(admin.getByText("في السجل حقول تخالف قواعدها")).toBeVisible();
  await field(admin, "field_1").getByLabel(/الاسم/).fill(name);
  await expect(field(admin, "field_2").getByLabel(/البرنامج/)).toHaveValue("المحاسبة");
  // The approval is held on its way, so the search comes first and finds nothing yet.
  let release = () => {};
  const held = new Promise<void>((ok) => { release = ok; });
  await admin.route("**/sync/push", async (route) => { await held; await route.continue(); });
  await admin.getByRole("button", { name: "اعتماد", exact: true }).click();

  await admin.getByRole("link", { name: "الأرشيف" }).click();
  await admin.getByRole("button", { name: "كل السجلات" }).click();
  await admin.getByLabel("بحث بأي كلمة أو رقم في السجل").fill(name);
  await admin.getByRole("button", { name: "بحث" }).click();
  await expect(admin.getByText("لا سجل معتمد بهذا البحث.")).toBeVisible();
  release();
  await admin.getByRole("table", { name: "السجلات" }).getByRole("link").click();
  await admin.getByRole("group", { name: "ما يظهر في الصفحة" }).getByLabel("الاسم").check();
  await admin.getByRole("button", { name: "إنشاء رمز" }).click();
  const link = await admin.getByLabel("رابط التحقق").inputValue();
  await expect(admin.getByRole("img", { name: "رمز QR لرابط التحقق" })).toBeVisible();
  await look(admin, "verify-code");
  const saving = admin.waitForEvent("download");
  await admin.getByRole("link", { name: "تنزيل صورة الرمز" }).click();
  const picture = await saving;
  expect(picture.suggestedFilename()).toMatch(/^verify-\d+\.png$/);
  if (process.env.SHOTS) { // to be read by another program than the one that made it
    await picture.saveAs(`${process.env.SHOTS}/qr.png`);
    writeFileSync(`${process.env.SHOTS}/qr.txt`, link);
  }

  const guest = await (await browser.newContext()).newPage();
  await guest.goto(link);
  await expect(guest.getByText(name)).toBeVisible();
  await expect(guest.getByText("المحاسبة")).toHaveCount(0); // only what was chosen
  await expect(guest.getByText("تحقق من أرشيف المؤسسة، وليس توثيقاً رسمياً")).toBeVisible();
  await admin.getByRole("button", { name: "إلغاء الرمز" }).click();
  await expect(admin.getByLabel("رابط التحقق")).toHaveCount(0);
  await guest.reload();
  await expect(guest.getByText("هذا الرمز غير موجود أو ألغته المؤسسة.")).toBeVisible();
});

test("فاتورة لا يساوي مجموعها إجماليها لا تُعتمد دون سبب", async ({ browser, contextOptions }) => {
  const [admin] = await open(browser, "amal", contextOptions, undefined, "/templates/");
  await admin.getByRole("link", { name: /فاتورة/ }).last().click();
  await admin.getByLabel("اسم القالب").fill(`فاتورة ${Date.now()}`);
  const name = await admin.getByLabel("اسم القالب").inputValue();
  await admin.getByRole("button", { name: "حفظ القالب" }).click();
  await expect(admin.getByRole("link", { name })).toBeVisible();
  await newBatch(admin, "فواتير", name);
  await addFiles(admin).setInputFiles(await file(browser, "فاتورة"));
  await expect(docs(admin).first()).toContainText("يحتاج نظرك", { timeout: 30_000 });
  await docs(admin).first().click();
  await field(admin, "supplier").getByLabel(/المورّد/).fill("مكتبة النيل");
  await field(admin, "date").getByLabel(/التاريخ/).fill("2026-12-01");
  await field(admin, "items").getByRole("button", { name: "أضف صنفاً" }).click();
  await admin.getByLabel("الصنف 1", { exact: true }).fill("دفاتر");
  await admin.getByLabel("الكمية").fill("3");
  await admin.getByLabel("السعر").fill("0.1");
  await admin.getByLabel("الجملة").fill("0.3");
  await field(admin, "total").getByLabel(/الإجمالي/).fill("0.4");
  await expect(field(admin, "total")).toContainText("لا يساوي مجموع الأصناف");
  await admin.getByRole("button", { name: "اعتماد", exact: true }).click();
  await expect(admin.getByText("في السجل حقول تخالف قواعدها")).toBeVisible();
  await field(admin, "total").getByLabel(/الإجمالي/).fill("0.3");
  await expect(field(admin, "total")).not.toContainText("لا يساوي مجموع الأصناف");
  await admin.getByRole("button", { name: "اعتماد", exact: true }).click();
  await expect(admin.getByText("يخرج من المنصة المعتمد فقط: 1 سجل.")).toBeVisible();
});

test("تحويل مستند إلى نص يُنزَّل بعد اعتماده", async ({ browser, contextOptions }) => {
  const [phone] = await open(browser, "khalid", contextOptions);
  await newBatch(phone, "نصوص", "تحويل إلى نص، بلا قالب");
  await addFiles(phone).setInputFiles(await file(browser, "صفحة"));
  await expect(docs(phone).first()).toContainText("للمراجعة", { timeout: 30_000 });
  await docs(phone).first().click();
  await phone.getByLabel(/صفحة 1/).last().fill("نص صُحح بيد المراجع");
  await phone.getByRole("button", { name: "اعتماد", exact: true }).click();
  await expect(bar(phone)).toHaveText("متصل");
  await docs(phone).first().click();
  const download = phone.waitForEvent("download");
  await phone.getByRole("button", { name: "Markdown" }).click();
  expect(readFileSync(await (await download).path(), "utf8")).toContain("نص صُحح بيد المراجع");
});

test("الفرد: رصيده يُخصم، ومستنده يُحذف نهائياً متى أراد", async ({ browser, contextOptions }) => {
  const [me] = await open(browser, "ziad", contextOptions);
  await expect(me).toHaveURL(/\/documents\/$/);
  await newBatch(me, "أوراقي", "تحويل إلى نص، بلا قالب");
  await addFiles(me).setInputFiles(await file(browser, "ورقة"));
  await expect(docs(me).first()).toContainText("للمراجعة", { timeout: 30_000 });
  await me.goto("/credit/");
  await expect(me.getByText("4 صفحة")).toBeVisible();
  await me.goto("/documents/");
  await me.getByRole("link", { name: /أوراقي/ }).click();
  await docs(me).first().click();
  await me.getByRole("button", { name: "احذف المستند نهائياً" }).click();
  await me.getByRole("dialog").getByRole("button", { name: "احذف نهائياً" }).click();
  await expect(me.getByText("لا مستندات بعد. صوّر أو أضف ملفاً.")).toBeVisible();
  await me.goto("/signup/");
  await me.getByLabel("الاسم").fill("فرد جديد");
  await me.getByLabel("رقم الهاتف").fill("0912345678");
  await me.getByLabel("كلمة المرور").fill("browser tests only");
  await me.getByRole("button", { name: "إنشاء الحساب" }).click();
  await expect(me.getByText("التسجيل الذاتي غير متاح الآن.")).toBeVisible(); // closed until the owner opens it (G3)
});

test("ما كُتب في السجل يبقى، واللمسة الثانية لا تعتمد السجل التالي", async ({ browser, contextOptions }) => {
  const [phone] = await open(browser, "khalid", { ...contextOptions, permissions: [] });
  await newBatch(phone, "لمستان");
  await addFiles(phone).setInputFiles([await file(browser, "أول"), await file(browser, "ثان")]);
  await expect(docs(phone)).toHaveCount(2);
  await expect(docs(phone).filter({ hasText: "يحتاج نظرك" })).toHaveCount(2, { timeout: 30_000 });
  await docs(phone).first().click();
  const box = phone.locator("[data-field] input").first();
  await box.fill("قيمة لم تُحفظ");
  await phone.reload();
  await expect(box).toHaveValue("قيمة لم تُحفظ");
  const approve = phone.getByRole("button", { name: "اعتماد", exact: true });
  await expect(approve).toBeEnabled();
  const before = phone.url();
  const reason = phone.getByLabel("سبب الاعتماد كما هي");
  await approve.dblclick();
  if (await reason.isVisible()) { // a field that breaks its rule asks why first
    await reason.fill("تجربة");
    await approve.dblclick();
  }
  await expect(phone).not.toHaveURL(before);
  await expect(phone).toHaveURL(/review/); // the next one waits, and nobody approved it
  await expect(approve).toBeEnabled();
  await phone.getByRole("link", { name: "الدفعة" }).click();
  await expect(docs(phone).filter({ hasText: "يحتاج نظرك" })).toHaveCount(1);
});
