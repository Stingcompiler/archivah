"""I12, kept by the database: it works out each balance itself, one row at a time for each person."""

from django.db import migrations

from core.guards import tenant_guards

GUARDS, UNGUARD = tenant_guards(
    ["accounts_creditledger", "accounts_topup"], [], append_only=("accounts_creditledger",)
)
FORWARD = [
    *GUARDS,
    """create function accounts_ledger_balance() returns trigger language plpgsql as $$
    declare last record;
    begin
      perform pg_advisory_xact_lock(hashtextextended('credit:' || new.tenant_id, 0));
      select position, balance into last from accounts_creditledger
        where tenant_id = new.tenant_id order by position desc limit 1;
      new.position := coalesce(last.position, 0) + 1;
      new.balance := coalesce(last.balance, 0) + new.units;
      return new;
    end $$""",
    """create trigger ledger_balance before insert on accounts_creditledger
    for each row execute function accounts_ledger_balance()""",
]
REVERSE = [
    "drop trigger ledger_balance on accounts_creditledger",
    "drop function accounts_ledger_balance()",
    *UNGUARD,
]


class Migration(migrations.Migration):
    dependencies = [("accounts", "0001_phase2"), ("core", "0004_guards")]
    operations = [migrations.RunSQL(FORWARD, REVERSE)]
