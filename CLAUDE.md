# أرشيفه (Archivah)

منتج متعدد المؤسسات يطابق المدفوعات مع كشوف الحساب ويعالج المستندات. المالك: مصعب علي (Sting Systems).

**المرحلة الحالية: المراحل 1 إلى 6 مبنية ومختبرة ببيانات مصطنعة.** أذن المالك في 25 ديسمبر 2026 بتنفيذها كلها ومراجعتها (النص في `docs/PROGRESS.md`). دليل البوابات G1 إلى G3 المقيس على بيانات حقيقية لم يأتِ بعد: لا يُكتب أن بوابة اجتيزت، ويبقى الاعتماد التلقائي والتسجيل الذاتي مغلقين حتى يفتحهما المالك.

## المراجع بترتيب القراءة

1. `docs/WORK_ORDER.md` — أمر العمل 1.1، والمرجع عند أي تعارض
2. `docs/ARCHITECTURE.md`
3. `docs/DESIGN_SYSTEM.md` و `design/tokens.css`
4. `docs/BRAND.md`

ثم `docs/PROGRESS.md` لمعرفة أين توقف العمل، و `docs/QUESTIONS.md` للأسئلة المفتوحة.

## الثوابت والقواعد

تُقرأ من ملفاتها قبل أي عمل يمسّها، ولا تُعاد صياغتها هنا.

| الأرقام | المكان |
|---|---|
| I1 I2 I3 I4 I5 I6 I7 I8 I9 I10 I11 I12 | `docs/WORK_ORDER.md` القسم 10 |
| R1 R2 R3 R4 R5 R6 R7 R8 R9 R10 R11 R12 R13 R14 R15 R16 R17 R18 R19 | `docs/WORK_ORDER.md` القسم 11 |
| B1 B2 B3 B4 B5 B6 B7 B8 B9 | `docs/BRAND.md` القسم 7 |

## حدود لا استثناء فيها

- `samples/private/` لا يدخل git ولا السجلات ولا أي خدمة خارجية، ولا يُطبع محتواه في الطرفية.
- الملفات المسلَّمة في `docs/` و `brand/` لا تُعدَّل. السؤال أو الاقتراح يُكتب في `docs/QUESTIONS.md`.
- يُكتب في `docs/` فقط: `QUESTIONS.md` و `PROGRESS.md` و `PHASE0_REPORT.md`.
- ما يُكتب للمالك بالعربية. الكود والمعرّفات بالإنجليزية.
- المستودع عام: لا يُكتب فيه ما لا يصلح للنشر.

## المجلدات

- `server/` الخادم والقاعدة والمزامنة. كل استعلام داخل `tenant_context`، وكل كتابة تمر بـ `core/journal.py`.
- `web/` التطبيق. الألوان والمقاسات من `design/tokens.css` وحده، و `web/src/generated` و `web/public` يولّدهما البناء.
- `web/src/pay/` صفحة الدافع: ملف واحد مستقل عن التطبيق، وحدّها 70 كيلوبايت بكل ما فيها.
- `tools/phase0/` سكربتات المرحلة 0، و `tools/backup/` النسخ الاحتياطي والاستعادة، و `deploy/` النشر على الخادم.

## الأوامر

```bash
tools/dev/run.sh                                    # المنصة كلها على http://localhost:8080 بعد بناء web
cd server && uv run pytest && uv run python manage.py check_invariants   # بعد tools/dev/db.sh start
cd web && npm run build && npm test && npm run e2e  # في Chrome، و npm run e2e:safari في WebKit. لكل E2E_SLOT قاعدة ومنافذ
```

من داخل `tools/phase0/`:

```bash
uv sync && uv run pytest              # التجهيز والاختبارات
uv run python analyze_statements.py   # T0.2 على samples/private/statements
uv run python match_receipts.py --init   # إنشاء truth.csv ليملأه المالك
uv run python match_receipts.py       # T0.3
uv run python read_receipts.py score  # T0.4
uv run python score_ocr.py            # T0.6
```
بقية الأوامر في `tools/phase0/README.md`.
