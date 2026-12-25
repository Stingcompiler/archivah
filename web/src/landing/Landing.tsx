import type { StaticImageData } from "next/image";
import type { ReactNode } from "react";
import { Logo } from "@/components/Logo";
import type { Contact } from "./contact";
import archive from "./shots/archive.webp";
import archivePhone from "./shots/archive-phone.webp";
import certificate from "./shots/certificate.webp";
import claim from "./shots/claim.webp";
import claimPhone from "./shots/claim-phone.webp";
import claims from "./shots/claims.webp";
import claimsPhone from "./shots/claims-phone.webp";
import offline from "./shots/offline.webp";
import verify from "./shots/verify.webp";

const tones = { ok: "bg-ok-bg text-ok", warn: "bg-warn-bg text-warn", danger: "bg-danger-bg text-danger", neutral: "bg-neutral-bg text-neutral" };
const Tag = ({ tone, children }: { tone: keyof typeof tones; children: string }) =>
  <span className={`inline-block whitespace-nowrap rounded-sm px-2 py-1 text-small font-medium ${tones[tone]}`}>{children}</span>;

/** A value, and the number it is known by. */
const Entry = ({ value, number }: { value: string; number: string }) => (
  <>
    <span className="block font-semibold">{value}</span>
    <bdi dir="ltr" className="block whitespace-nowrap text-end text-small text-ink-muted">{number}</bdi>
  </>
);
const Nothing = ({ children }: { children: string }) => <span className="text-ink-muted">{children}</span>;

function Ledger({ title, heads, rows }: { title: string; heads: string[]; rows: ReactNode[][] }) {
  return (
    <section className="flex flex-col gap-3">
      <h2 className="landing-bright text-title font-bold">{title}</h2>
      <table className="landing-ledger">
        <thead><tr>{heads.map((h) => <th key={h} scope="col">{h}</th>)}</tr></thead>
        <tbody>{rows.map((row, i) => <tr key={i}>{row.map((cell, n) => <td key={n}>{cell}</td>)}</tr>)}</tbody>
      </table>
    </section>
  );
}

/** A real screen of the app with made-up data. A phone gets the phone's screen, and only that one is fetched. */
const Shot = ({ image, phone, alt }: { image: StaticImageData; phone?: StaticImageData; alt: string }) => (
  <picture>
    {phone && <source media="(max-width: 40rem)" srcSet={phone.src} width={phone.width} height={phone.height} />}
    <img src={image.src} width={image.width} height={image.height} alt={alt} loading="lazy" decoding="async" className="landing-shot" />
  </picture>
);

const Steps = ({ steps }: { steps: [string, string][] }) => (
  <ol className="landing-three">
    {steps.map(([title, text], i) => (
      <li key={title} className="landing-step flex flex-col gap-2 pt-4">
        <h3 className="text-title font-bold"><span className="text-link">{i + 1}.</span> {title}</h3>
        <p className="landing-text text-ink-muted">{text}</p>
      </li>
    ))}
  </ol>
);

const Fact = ({ title, children }: { title: string; children: string }) => (
  <div className="flex flex-col gap-1 border-t border-line py-4">
    <dt className="landing-text font-semibold">{title}</dt>
    <dd className="landing-text text-ink-muted">{children}</dd>
  </div>
);

const button = "inline-flex min-h-touch items-center justify-center rounded-md px-6 text-heading font-semibold";

/** What the product is, for someone who has no account (approved by the owner, 26 December 2026). */
export function Landing({ contact }: { contact: Contact }) {
  const reachable = Boolean(contact.whatsapp || contact.email);
  return (
    <div className="landing">
      <div className="on-dark bg-nav text-on-nav">
        <header className="landing-wrap flex flex-wrap items-center gap-x-6 gap-y-2 py-3">
          <Logo tone="reversed" className="landing-logo" />
          <nav aria-label="أقسام الصفحة" className="ms-auto hidden gap-6 md:flex">
            <a href="#payments" className="inline-flex min-h-touch items-center font-medium">المدفوعات</a>
            <a href="#documents" className="inline-flex min-h-touch items-center font-medium">المستندات</a>
          </nav>
          <a href="/login/" className="landing-bright ms-auto inline-flex min-h-touch items-center rounded-md border border-nav-muted px-5 font-semibold md:ms-0">تسجيل الدخول</a>
        </header>
      </div>
      <main>
        <div className="on-dark bg-nav text-on-nav">
          <div className="landing-wrap flex flex-col gap-10 pb-12 pt-8 lg:gap-12">
            <div className="flex flex-col gap-6">
              <h1>مدفوعات يثبتها كشف الحساب، ومستندات تجدها بالبحث</h1>
              <p className="landing-text landing-even lg:w-3/4">يقارن أرشيفه إشعارات التحويل بكشف حسابك حركةً بحركة. ويحوّل استماراتك وشهاداتك وفواتيرك إلى سجلات تبحث فيها، ومع كل سجل صورة أصله.</p>
              <div className="flex flex-wrap items-center gap-x-6 gap-y-3">
                {reachable && <a href="#contact" className={`${button} landing-solid`}>تواصل معنا</a>}
                <a href="#payments" className={reachable ? "landing-bright landing-link inline-flex min-h-touch items-center font-medium" : `${button} landing-solid`}>كيف يعمل</a>
              </div>
            </div>
            <div className="landing-pair">
              <Ledger title="المدفوعات" heads={["الإشعار الذي وصلك", "كشف حسابك", "النتيجة"]} rows={[
                [<Entry key="a" value="404,928.00" number="1534831320" />, <Entry key="b" value="404,928.00" number="1534831320" />, <Tag key="c" tone="ok">مطابق للكشف</Tag>],
                [<Entry key="a" value="35,768.04" number="4214425832" />, <Entry key="b" value="35,518.04" number="4214425832" />, <Tag key="c" tone="warn">المبلغ مختلف</Tag>],
                [<Entry key="a" value="689,137.00" number="3219792760" />, <Nothing key="b">سبق أن أثبتت سداداً آخر</Nothing>, <Tag key="c" tone="danger">رقم مكرر</Tag>],
                [<Entry key="a" value="689,137.01" number="3219792767" />, <Nothing key="b">لا حركة بهذا الرقم</Nothing>, <Tag key="c" tone="neutral">غير موجود</Tag>],
              ]} />
              <Ledger title="المستندات" heads={["السجل", "نوعه", "حالته"]} rows={[
                [<Entry key="a" value="أمل حسن الطيب" number="119940042331" />, "استمارة تسجيل", <Tag key="c" tone="ok">معتمد</Tag>],
                [<Entry key="a" value="أمل حسن الطيب" number="NT-2021-0417" />, "شهادة", <Tag key="c" tone="ok">معتمد</Tag>],
                [<Entry key="a" value="مكتبة الثورة" number="2231" />, "فاتورة", <Tag key="c" tone="warn">للمراجعة</Tag>],
                [<Entry key="a" value="محمد عثمان إدريس" number="20210388" />, "كشف درجات", <Tag key="c" tone="ok">معتمد</Tag>],
              ]} />
            </div>
            <p className="text-small text-nav-muted">الأسماء والمبالغ والأرقام في هذه الصفحة مصطنعة للعرض.</p>
          </div>
        </div>

        <section id="payments" className="landing-wrap landing-part flex flex-col gap-10">
          <h2 className="landing-title">المدفوعات: من الإشعار إلى الاعتماد</h2>
          <Steps steps={[
            ["سجّل الإشعار", "يدخله موظفك من الهاتف، أو يرسله الدافع بنفسه من صفحة تحمل اسم مؤسستك."],
            ["ارفع كشف الحساب", "كما نزّلته من البنك: PDF أو Excel أو CSV. رفع كشف متداخل مع سابقه لا يكرر الحركات."],
            ["اعتمد المطابق", "المطابق يُعتمد دفعة واحدة، وما عداه ينتظر نظرك. القرار لك في الحالين."],
          ]} />
          <Shot image={claims} phone={claimsPhone} alt="شاشة المطالبات: ثماني مطالبات مطابقة للكشف بمبالغها وأرقام عملياتها، وزر لاعتمادها معاً" />
        </section>

        <div className="border-y border-line bg-surface">
          <section className="landing-wrap landing-part landing-pair shows-screen">
            <div className="flex flex-col gap-5">
              <h2 className="landing-title">حين لا يتطابق، تعرف السبب قبل أن تسأل الدافع</h2>
              <p className="landing-text text-ink-muted">ترى المطالبة وصورة الإشعار وأقرب حركة في الكشف في شاشة واحدة، ومعها الفرق بينهما. تعتمد أو ترفض، ويُحفظ القرار باسمك وسببه.</p>
              <p className="landing-text font-medium">الصورة مرفق للرجوع إليه فقط. إثبات السداد هو الحركة في كشف الحساب.</p>
            </div>
            <Shot image={claim} phone={claimPhone} alt="مطالبة مبلغها 35,768.04 وأمامها حركة في الكشف بالرقم نفسه ومبلغ 35,518.04، ثم خانة القرار" />
          </section>
        </div>

        <div id="documents" className="bg-brand-tint">
          <section className="landing-wrap landing-part flex flex-col gap-10">
            <h2 className="landing-title">المستندات: من الورقة إلى الأرشيف</h2>
            <Steps steps={[
              ["صوّر أوراقك", "بكاميرا الهاتف ولو بلا اتصال، أو ارفع ما عندك من صور وملفات PDF."],
              ["أدخل حقولها بجانب صورتها", "أنت تحدد حقول كل نوع: استمارة أو شهادة أو كشف درجات أو فاتورة. وما يخالف قاعدته يُنبَّه إليه قبل الاعتماد."],
              ["اعتمد، ثم ابحث", "تجد السجل بأي كلمة أو رقم فيه، ومعه صورة أصله. وتنزّل الدفعة كلها ملف Excel."],
            ]} />
            <Shot image={archive} phone={archivePhone} alt="أرشيف المستندات: سجلات معتمدة من استمارات وشهادات، وفوقها خانة بحث بأي كلمة أو رقم" />
          </section>
        </div>

        <div className="border-b border-line bg-surface">
          <section className="landing-wrap landing-part landing-pair shows-screen">
            <div className="flex flex-col gap-5">
              <h2 className="landing-title">شهادة يتحقق منها من يستلمها</h2>
              <p className="landing-text text-ink-muted">أنشئ للشهادة المعتمدة رمز QR. من يمسحه يرى من أرشيفك الحقول التي اخترتها وحدها، دون حساب ولا تطبيق.</p>
              <p className="landing-text font-medium">الرمز بيدك: توقفه متى شئت، فلا يفتح شيئاً بعدها.</p>
            </div>
            <div className="grid grid-cols-2 items-start gap-4 lg:gap-6">
              <figure className="flex flex-col gap-2">
                <Shot image={certificate} alt="شهادة مصطنعة من كلية النيل التجريبية باسم أمل حسن الطيب" />
                <figcaption className="text-small text-ink-muted">الأصل في الأرشيف</figcaption>
              </figure>
              <figure className="flex flex-col gap-2">
                <Shot image={verify} alt="صفحة التحقق على الهاتف: اسم الكلية، ثم اسم صاحب الشهادة والبرنامج وسنة التخرج" />
                <figcaption className="text-small text-ink-muted">ما يراه من يمسح الرمز</figcaption>
              </figure>
            </div>
          </section>
        </div>

        <section className="landing-wrap landing-part landing-pair">
          <div className="flex flex-col gap-5">
            <h2 className="landing-title">انقطعت الشبكة؟ أكمل عملك</h2>
            <p className="landing-text text-ink-muted">يعمل أرشيفه من متصفح الهاتف ويُضاف إلى الشاشة الرئيسية. ما تسجله أو تصوره بلا اتصال يُحفظ على الجهاز، ويُرفع وحده مرة واحدة حين تعود الشبكة.</p>
            <dl>
              <Fact title="بلا اتصال">تسجيل الإشعارات، وتصوير المستندات، ومراجعة ما نزّلته منها.</Fact>
              <Fact title="يحتاج اتصالاً">رفع كشف الحساب، واعتماد السداد.</Fact>
            </dl>
          </div>
          <div className="landing-phone">
            <Shot image={offline} alt="شاشة المنتظر على الهاتف بلا اتصال: ثلاث مطالبات محفوظة على الجهاز تنتظر الرفع" />
          </div>
        </section>

        <section className="landing-wrap flex flex-col gap-6 pb-12">
          <h2 className="landing-title">بيانات مؤسستك لها وحدها</h2>
          <dl className="grid gap-x-12 pb-6 lg:grid-cols-2">
            <Fact title="كل مؤسسة معزولة">لا ترى مؤسسة شيئاً من بيانات غيرها.</Fact>
            <Fact title="لكل موظف صلاحيته">من يُدخل لا يرى الكشف، ومن يراجع لا يغيّر.</Fact>
            <Fact title="كل قرار له صاحب">يُحفظ من اعتمد، ومتى، ولماذا.</Fact>
            <Fact title="مخزن مشفّر">القاعدة والملفات مشفّرة على الخادم، والاتصال به مشفّر.</Fact>
          </dl>
        </section>

        <div id="contact" className="on-dark bg-nav text-on-nav">
          <section className="landing-wrap landing-part flex flex-col items-start gap-6">
            <h2 className="landing-title landing-bright">{reachable ? "جرّبه على كشفك وأوراقك" : "الدخول الآن بدعوة"}</h2>
            <p className="landing-text landing-even lg:w-3/4">
              أرشيفه للمؤسسات التعليمية، ولكل جهة تستقبل تحويلات كثيرة أو تحفظ أوراقاً كثيرة.{" "}
              {reachable ? "راسلنا، ونفتح لمؤسستك حساباً ونرسل لك دعوة الدخول." : "إن وصلتك دعوة فافتح رابطها، وإن كان لك حساب فسجّل الدخول."}
            </p>
            <div className="flex flex-wrap items-center gap-x-6 gap-y-3">
              {contact.whatsapp && <a href={`https://wa.me/${contact.whatsapp}`} rel="noreferrer" className={`${button} landing-solid`}>راسلنا على واتساب</a>}
              {contact.email && <a href={`mailto:${contact.email}`} className={contact.whatsapp ? "landing-bright landing-link inline-flex min-h-touch items-center" : `${button} landing-solid`}><bdi dir="ltr">{contact.email}</bdi></a>}
              {!reachable && <a href="/login/" className={`${button} landing-solid`}>تسجيل الدخول</a>}
            </div>
          </section>
        </div>
      </main>

      <div className="bg-nav">
        <footer className="border-t border-nav-line">
          <div className="landing-wrap flex flex-wrap items-center justify-between gap-x-6 gap-y-2 py-5 text-small text-nav-muted">
            <span>أرشيفه. مطابقة المدفوعات ومعالجة المستندات.</span>
            <span>من <bdi dir="ltr">Sting Systems</bdi></span>
          </div>
        </footer>
      </div>
    </div>
  );
}
