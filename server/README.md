# الخادم

Django و PostgreSQL، و Celery على Redis للمهام.

| المجلد | ما فيه |
|---|---|
| `core/` | المؤسسات والدخول والدعوات والأجهزة والتدقيق والملفات والمزامنة والمهام وفحص الثوابت |
| `payments/` | الحسابات والدافعون والكشوف والمطالبات والمطابقة والقرارات والتقارير وصفحة الدافع |
| `documents/` | القوالب والدفعات والقراءة والمراجعة والتصدير والأرشيف ورموز التحقق والفواتير |
| `links/` | مفاتيح الربط والإشعارات الصادرة الموقّعة |
| `accounts/` | حسابات الأفراد ورصيدها |
| `reading/` | محركات القراءة خلف واجهة واحدة |

## التشغيل

```bash
../tools/dev/db.sh start           # قاعدة خاصة بالمشروع على المنفذ 54330، بياناتها في .local/
uv sync
uv run python manage.py migrate
uv run pytest
```

مؤسسة جديدة، ويطبع الأمر رابط دعوة لمديرها يكمل منه الإعداد وحده:

```bash
uv run python manage.py create_tenant --name "اسم المؤسسة" --admin-login name@example.com --admin-name "الاسم" --features payments documents invoices
```

إضافة مستخدم دون دعوة، وتُنشأ المؤسسة إن لم توجد. الأمر يسأل عن كلمة المرور:

```bash
uv run python manage.py add_member --tenant "اسم المؤسسة" --login name@example.com --name "الاسم" --role admin
```

الأدوار: `admin` و `finance` و `entry` و `reviewer`. المراجع يقرأ ولا يكتب.

## قواعد الكود

- كل قراءة أو كتابة داخل `tenant_context(tenant_id)`. خارجه يرفض النموذج الاستعلام.
- كل تغيير في سجل يمر بـ `core/journal.py`: يكتب التدقيق ورقم التسلسل للمزامنة في المعاملة نفسها.
- كل عملية من جهاز تحمل `op_id`، وتُنفَّذ مرة واحدة مهما تكرر إرسالها.
- لا بيانات في السجلات: `config/logs.py`.

## المهام

كل مهمة صف في `core_job` يُكتب مع سببه في المعاملة نفسها، و Redis ينبّه العامل فقط. مهمة ضاع تنبيهها أو مات عاملها تُعاد.

```bash
uv run celery -A config worker -B -Q default,webhooks,reading   # مع Redis
uv run python manage.py run_jobs --watch                        # بلا Redis
uv run python manage.py nightly                                 # ما يُجدول كل ليلة، للتشغيل باليد
uv run python manage.py check_invariants                        # انكسار أي ثابت يوقف الاعتماد
```

## قراءة الصور

المحرك خادم `llama-server` عنوانه في `ARCHIVAH_OCR_URL`، والثاني اختياري في `ARCHIVAH_OCR_SECOND_URL`. بلا محرك يعمل كل شيء، ويُدخل الموظف القيم بيده. إن كان المحرك خارج الخادم يُضبط `ARCHIVAH_OCR_EXTERNAL=1`، فلا تصله إلا صفحات مؤسسة سمحت بذلك.

## حسابات الأفراد

مغلقة حتى تُجتاز G3. تُفتح بـ `ARCHIVAH_SELF_SIGNUP=1` مع `ARCHIVAH_PLATFORM_TENANT` (المؤسسة التي يُحوَّل إلى حسابها) و `ARCHIVAH_UNIT_PRICE_MINOR` و `ARCHIVAH_FREE_UNITS` و `ARCHIVAH_INDIVIDUAL_KEEP_DAYS`.

## المراقبة

أمر واحد يفحص الخادم ويخبر من يشغّله بما تغيّر. يُشغَّل كل خمس دقائق من خارج العمال، لأنهم مما يُراقَب. مع `deploy/` يتولى ذلك `release.sh alerts on`، ومن دونه cron:

```
*/5 * * * *  set -a; . /etc/archivah.env; cd /srv/archivah/server && uv run python manage.py watch
```

| الإعداد | المعنى |
|---|---|
| `ARCHIVAH_ALERT_EMAILS` | عناوين بريد تفصلها فواصل. معها `ARCHIVAH_SMTP_HOST` و `_PORT` و `_USER` و `_PASSWORD` و `_FROM`. المنفذ 465 يبدأ مشفّراً، وغيره يطلب STARTTLS |
| `ARCHIVAH_ALERT_URL` | عنوان يستقبل `{"text": "…"}` كما في Slack و Mattermost |
| `ARCHIVAH_HEARTBEAT_URL` | عنوان في خدمة خارجية يُستدعى بعد كل فحص، وهي تنبّهك حين ينقطع |
| `ARCHIVAH_WATCH_STATE` | ملف يحفظ ما أُبلغ عنه. الافتراضي `.local/watch.json` |

يلزم البريد أو العنوان، وأحدهما يكفي. **الخادم المطفأ لا يستطيع أن يخبر أحداً، فلا يُكتشف إلا بخدمة النبض الخارجية.**

```bash
uv run python manage.py watch --test    # رسالة تجربة على كل القنوات
uv run python manage.py watch --show    # الأرقام: الطوابير، وأقدم مهمة، ورفض المزامنة، والتعارضات المفتوحة، والقرص، وسرعة آخر القراءات
```

ينبّه عند: توقف الموقع أو القاعدة أو Redis أو العمال، ومهام تأخرت أو فشلت نهائياً، وثابت مكسور، وقرص يمتلئ، وأخطاء متكررة، وقراءة صور بطيئة، ورفض كثير في المزامنة، وفشل أعمال الليل أو النسخ الاحتياطي أو مرور 26 ساعة بلا أي منهما، ومرور 40 يوماً بلا تجربة استعادة. الحدود في أول `core/watch.py`.

القراءة البطيئة: وسيط آخر خمس صفحات تحت 7 مقاطع في الثانية، والمعتاد على خادمنا نحو 20. أول ما يُنظر فيه ذاكرة المحرك (`docker stats`): إن لم يتسع سقفها للنموذج قُرئ من القرص مع كل مقطع. وإن مر يوم بلا قراءة فلا حكم.

المشكلة تُرسل بعد رؤيتها في فحصين متتاليين، ثم مرة كل يوم ما دامت قائمة، ثم حين تنتهي. لا يحمل التنبيه أسماء ولا مبالغ ولا بيانات عملاء.

## النشر

الخطوات في `deploy/README.md`، وما يلي تفصيل إعداداتها.

`ARCHIVAH_ENV=production` يجعل الإعدادات التالية إلزامية: `ARCHIVAH_SECRET_KEY` و `ARCHIVAH_HOSTS` و `ARCHIVAH_ORIGINS` و `ARCHIVAH_DB_*` و `ARCHIVAH_MEDIA`. يلزم معها `ARCHIVAH_REDIS_URL` لحد المحاولات وللمهام، و `ARCHIVAH_SITE` عنواناً للروابط. العنوان الواحد للتطبيق والخادم في `deploy/Caddyfile`. النسخ الاحتياطي في `tools/backup/README.md`. الملفات والقاعدة غير مشفّرة من التطبيق، فتوضعان في الحاوية المشفّرة التي ينشئها `deploy/vault.sh` (س21).
