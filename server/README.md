# الخادم

Django و PostgreSQL. فيه المؤسسات والدخول والأجهزة والتدقيق والملفات والمزامنة.

## التشغيل

```bash
../tools/dev/db.sh start           # قاعدة خاصة بالمشروع على المنفذ 54330، بياناتها في .local/
uv sync
uv run python manage.py migrate
uv run pytest
```

إضافة مستخدم، وتُنشأ المؤسسة إن لم توجد. الأمر يسأل عن كلمة المرور:

```bash
uv run python manage.py add_member --tenant "اسم المؤسسة" --login name@example.com --name "الاسم" --role admin
```

الأدوار: `admin` و `finance` و `entry` و `reviewer`. المراجع يقرأ ولا يكتب.

## قواعد الكود

- كل قراءة أو كتابة داخل `tenant_context(tenant_id)`. خارجه يرفض النموذج الاستعلام.
- كل تغيير في سجل يمر بـ `core/journal.py`: يكتب التدقيق ورقم التسلسل للمزامنة في المعاملة نفسها.
- كل عملية من جهاز تحمل `op_id`، وتُنفَّذ مرة واحدة مهما تكرر إرسالها.
- لا بيانات في السجلات: `config/logs.py`.

## النشر

`ARCHIVAH_ENV=production` يجعل الإعدادات التالية إلزامية: `ARCHIVAH_SECRET_KEY` و `ARCHIVAH_HOSTS` و `ARCHIVAH_ORIGINS` و `ARCHIVAH_DB_*` و `ARCHIVAH_MEDIA`. مع أكثر من عملية خادم يلزم `ARCHIVAH_REDIS_URL` ليصح حد محاولات الدخول. العنوان الواحد للتطبيق والخادم في `deploy/Caddyfile`.
