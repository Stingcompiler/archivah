"""Fresh data for the browser tests. Refuses any database but the test one."""

import django
from django.conf import settings

django.setup()

from django.core.management import call_command  # noqa: E402
from django.utils import timezone  # noqa: E402

from accounts import credit  # noqa: E402
from core.auth import Actor  # noqa: E402
from core.models import FeatureGrant, Membership, Role, Tenant, TenantSettings, User  # noqa: E402
from core.tenancy import tenant_context  # noqa: E402
from documents.ready import READY  # noqa: E402
from documents.work import save_template  # noqa: E402
from payments.models import BankAccount, Payer  # noqa: E402

assert settings.DEBUG and settings.DATABASES["default"]["NAME"].startswith("archivah_e2e")
call_command("flush", interactive=False, verbosity=0)
PASSWORD = "browser tests only"


def person(login, name):
    login = f"{login}@example.test"
    return User.objects.filter(login=login).first() or User.objects.create_user(login, PASSWORD, name)


def organisation(tenant, people, features=("payments", "documents", "invoices"), ready=True, **more):
    home = Tenant.objects.create(name=tenant, **more)
    with tenant_context(home.id):
        for key in features:
            FeatureGrant(key=key).save()
        if ready:
            TenantSettings(setup_done_at=timezone.now()).save()
        for login, name, role in people:
            Membership(user=person(login, name), role=role).save()
    return home


organisation(
    "كلية الاختبار",
    [
        ("sara", "سارة", Role.ENTRY),
        ("omar", "عمر", Role.ADMIN),
        ("mona", "منى", Role.ADMIN),
        ("huda", "هدى", Role.REVIEWER),
    ],
)
# Its papers are filed by person, so nothing else is approved here.
organisation("كلية الأرشيف", [("layla", "ليلى", Role.ADMIN)])
organisation("مؤسسة أخرى", [("omar", "عمر", Role.ADMIN), ("ali", "علي", Role.ADMIN)])

# Payments and documents are tested here, so that their rows do not mix with the notes above.
desk = organisation(
    "كلية الحسابات",
    [("amal", "أمل", Role.ADMIN), ("fatima", "فاطمة", Role.FINANCE), ("khalid", "خالد", Role.ENTRY),
     ("rania", "رانيا", Role.REVIEWER)],
)  # fmt: skip
with tenant_context(desk.id):
    BankAccount(bank="بنك الاختبار", number="0011223344", holder="كلية الحسابات").save()
    for number, name in (("1001", "أحمد عثمان"), ("1002", "سلمى إدريس"), ("1003", "ياسر الطيب")):
        Payer(external_id=number, name=name).save()
    form = READY["registration"]
    owner = Membership.objects.get(role=Role.ADMIN)
    actor = Actor(user=owner.user, tenant=desk, role=Role.ADMIN, device=None)
    save_template(actor, form["name"], [dict(f) for f in form["fields"]], ready="registration")

# Nothing is set up here: the admin does it alone (ARCHITECTURE 12, phase 4).
organisation("اسم مؤقت", [("nada", "ندى", Role.ADMIN)], ready=False)

alone = organisation("زياد", [("ziad", "زياد", Role.ADMIN)], ("documents",), kind=Tenant.Kind.INDIVIDUAL)
with tenant_context(alone.id):
    credit.add("free", 5)
