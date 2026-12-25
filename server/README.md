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

## النشر

`ARCHIVAH_ENV=production` يجعل الإعدادات التالية إلزامية: `ARCHIVAH_SECRET_KEY` و `ARCHIVAH_HOSTS` و `ARCHIVAH_ORIGINS` و `ARCHIVAH_DB_*` و `ARCHIVAH_MEDIA`. يلزم معها `ARCHIVAH_REDIS_URL` لحد المحاولات وللمهام، و `ARCHIVAH_SITE` عنواناً للروابط. العنوان الواحد للتطبيق والخادم في `deploy/Caddyfile`. النسخ الاحتياطي في `tools/backup/README.md`.
