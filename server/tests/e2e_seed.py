"""Fresh data for the browser tests. Refuses any database but the test one."""

import django
from django.conf import settings

django.setup()

from django.core.management import call_command  # noqa: E402

from core.models import Membership, Role, Tenant, User  # noqa: E402
from core.tenancy import tenant_context  # noqa: E402

assert settings.DEBUG and settings.DATABASES["default"]["NAME"].startswith("archivah_e2e")
call_command("flush", interactive=False, verbosity=0)
PASSWORD = "browser tests only"
for tenant, people in {
    "كلية الاختبار": [
        ("sara", "سارة", Role.ENTRY),
        ("omar", "عمر", Role.ADMIN),
        ("mona", "منى", Role.ADMIN),
        ("huda", "هدى", Role.REVIEWER),
    ],
    "مؤسسة أخرى": [("omar", "عمر", Role.ADMIN), ("ali", "علي", Role.ADMIN)],
}.items():
    home = Tenant.objects.create(name=tenant)
    for login, name, role in people:
        user = User.objects.filter(login=f"{login}@example.test").first() or User.objects.create_user(
            f"{login}@example.test", PASSWORD, name
        )
        with tenant_context(home.id):
            Membership(user=user, role=role).save()
