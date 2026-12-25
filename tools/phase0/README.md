# أدوات المرحلة 0

سكربتات تحليل وقياس، وليست كود منتج. كل شيء يعمل محلياً، ولا يُرسل أي ملف إلى خارج الجهاز.

| السكربت | المهمة |
|---|---|
| `analyze_statements.py` | T0.2 تحليل كشوف PDF في `samples/private/statements/` |
| `match_receipts.py` | T0.3 مطابقة الإشعارات بالكشوف |
| `read_receipts.py` | T0.4 قراءة صور الإشعارات ومقارنتها بـ `truth.csv` |
| `make_synthetic.py` | كشوف وإشعارات مصطنعة في `samples/synthetic/` |
| `make_random.py` | كشف عشوائي وإشعاراته في `samples/random/`. ومع `--check 300` يقرأ 300 شكل ويعدّ ما قُرئ وما رُفض |
| `sample_public.py` | T0.5 تنزيل العيّنة العامة ببذرة ثابتة |
| `run_ocr.py` | T0.6 قراءة العيّنة بمحرك واحد. الأوامر في أول الملف |
| `score_ocr.py` | T0.6 حساب الدقة والزمن والذاكرة |
| `make_review.py` | T0.6 صفحة محلية لفحص عشر صفحات بالعين |

## عيّنة المدفوعات

1. ضع كشف الحساب PDF في `samples/private/statements/` وصور الإشعارات في `samples/private/receipts/`.
2. `uv run python analyze_statements.py`
3. `uv run python match_receipts.py --init` ثم املأ `samples/private/receipts/truth.csv`. عمود رقم العملية يُنسَّق كنص، لأن Excel يغيّر الأرقام الطويلة.
4. `uv run python match_receipts.py`
5. `uv run python read_receipts.py read nuqta-0.8b` ثم `uv run python read_receipts.py score`

ما يُطبع في الطرفية أعداد ونسب فقط. التفاصيل بالبيانات الحقيقية في `samples/private/out/`، وهو خارج git.

## اختبار المحركات

1. `uv run python sample_public.py`
2. `uv run python run_ocr.py nuqta-0.8b`، ومحرك واحد في كل مرة. أوامر بقية المحركات في أول الملف.
3. `uv run python score_ocr.py`
4. `uv run python make_review.py` ثم افتح `samples/public/review.html`

يلزم `llama-server` من llama.cpp، والأوزان في `samples/models/` (نحو 10GB).

## حدود قارئ الكشوف

- PDF بطبقة نصية فقط. الممسوح والمحمي بكلمة سر يُرفضان برسالة.
- رأس الجدول يجب أن يكون في سطر واحد إن كان الجدول بلا خطوط.
- اختُبر بكشوف مصطنعة فقط. صيغ البنوك الحقيقية قد تحتاج تعديلاً.
