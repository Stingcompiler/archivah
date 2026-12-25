import getpass
import sys

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from core.journal import audit
from core.models import FeatureGrant, Membership, Role, Tenant, User
from core.tenancy import tenant_context
from core.text import login_name

from .create_tenant import FEATURES


class Command(BaseCommand):
    help = (
        "Add a member to a tenant, creating either if new. "
        "The password is asked for, or read from standard input with --password-stdin."
    )

    def add_arguments(self, parser):
        parser.add_argument("--tenant", required=True, help="tenant id, or a name for a new tenant")
        parser.add_argument("--login", required=True, help="e-mail or phone")
        parser.add_argument("--name", required=True)
        parser.add_argument("--role", choices=Role.values, default=Role.ADMIN)
        parser.add_argument("--features", nargs="*", choices=FEATURES, default=FEATURES, help="for a new tenant")
        parser.add_argument("--password-stdin", action="store_true")

    @transaction.atomic
    def handle(self, *args, tenant, login, name, role, features, password_stdin, **options):
        try:
            home = Tenant.objects.get(id=tenant)
        except Tenant.DoesNotExist, ValidationError:
            home = Tenant.objects.create(name=tenant)
            with tenant_context(home.id):
                for key in features:
                    FeatureGrant(key=key).save()
        user = User.objects.filter(login=login_name(login)).first()
        if user is None:
            password = sys.stdin.readline().rstrip("\n") if password_stdin else getpass.getpass()
            try:
                validate_password(password)
            except ValidationError as why:
                raise CommandError(" ".join(why.messages)) from why
            user = User.objects.create_user(login, password, name)
        with tenant_context(home.id):
            if Membership.objects.filter(user=user).exists():
                raise CommandError("already a member")
            member = Membership(user=user, role=role)
            member.save()
            audit("member.added", member, data={"role": role})
        self.stdout.write(f"tenant {home.id}")
