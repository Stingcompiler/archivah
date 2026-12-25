"""The money rules, kept by the database itself whatever the code does.

I1: what is given from a bank row never exceeds the row, even with two people confirming at once.
I2: a confirmed claim always has something given to it.
I3: bank rows, and their place in their statement, never change and are never deleted.
"""

from django.db import migrations

from core.guards import tenant_guards

GUARDS, UNGUARD = tenant_guards(
    [
        "payments_bankaccount",
        "payments_statementimport",
        "payments_banktransaction",
        "payments_statementline",
        "payments_payer",
        "payments_claimreading",
        "payments_paymentclaim",
        "payments_allocation",
    ],
    [
        ("payments_statementimport", "account_id", "payments_bankaccount"),
        ("payments_statementimport", "file_id", "core_fileobject"),
        ("payments_banktransaction", "account_id", "payments_bankaccount"),
        ("payments_statementline", "statement_id", "payments_statementimport"),
        ("payments_statementline", "transaction_id", "payments_banktransaction"),
        ("payments_claimreading", "file_id", "core_fileobject"),
        ("payments_paymentclaim", "payer_id", "payments_payer"),
        ("payments_paymentclaim", "account_id", "payments_bankaccount"),
        ("payments_paymentclaim", "file_id", "core_fileobject"),
        ("payments_paymentclaim", "candidate_id", "payments_banktransaction"),
        ("payments_allocation", "transaction_id", "payments_banktransaction"),
        ("payments_allocation", "claim_id", "payments_paymentclaim"),
    ],
    append_only=("payments_banktransaction", "payments_statementline"),
    known=("core_fileobject",),
)

FORWARD = [
    *GUARDS,
    # Locking the bank row makes two allocations of it wait for each other, so the sum is always current.
    """create function payments_allocation_check() returns trigger language plpgsql as $$
    declare available bigint; given bigint;
    begin
      if tg_op = 'DELETE' then
        raise exception 'allocations are reversed, not deleted' using errcode = 'restrict_violation';
      end if;
      if tg_op = 'UPDATE' then
        if old.reversed_at is not null or new.reversed_at is null
           or (new.transaction_id, new.claim_id, new.amount, new.created_by_id, new.created_at)
              is distinct from (old.transaction_id, old.claim_id, old.amount, old.created_by_id, old.created_at) then
          raise exception 'an allocation can only be reversed, once' using errcode = 'restrict_violation';
        end if;
        return new;
      end if;
      select credit into available from payments_banktransaction where id = new.transaction_id for update;
      select coalesce(sum(amount), 0) into given from payments_allocation
        where transaction_id = new.transaction_id and reversed_at is null;
      if given + new.amount > available then
        raise exception 'more than the bank row holds' using errcode = 'check_violation',
          constraint = 'allocation_within_row';
      end if;
      return new;
    end $$""",
    """create trigger allocation_check before insert or update or delete on payments_allocation
    for each row execute function payments_allocation_check()""",
    """create function payments_confirmed_check() returns trigger language plpgsql as $$
    declare broken boolean;
    begin
      if tg_table_name = 'payments_paymentclaim' then
        select c.status = 'confirmed' and not exists (select 1 from payments_allocation a
          where a.claim_id = c.id and a.reversed_at is null) into broken
          from payments_paymentclaim c where c.id = new.id;
      else
        select c.status = 'confirmed' and not exists (select 1 from payments_allocation a
          where a.claim_id = c.id and a.reversed_at is null) into broken
          from payments_paymentclaim c where c.id = new.claim_id;
      end if;
      if broken then
        raise exception 'a confirmed claim needs a bank row' using errcode = 'check_violation',
          constraint = 'confirmed_has_allocation';
      end if;
      return null;
    end $$""",
    """create constraint trigger confirmed_check after insert or update on payments_paymentclaim
    deferrable initially deferred for each row execute function payments_confirmed_check()""",
    """create constraint trigger confirmed_check after update on payments_allocation
    deferrable initially deferred for each row execute function payments_confirmed_check()""",
]
REVERSE = [
    "drop trigger confirmed_check on payments_allocation",
    "drop trigger confirmed_check on payments_paymentclaim",
    "drop function payments_confirmed_check()",
    "drop trigger allocation_check on payments_allocation",
    "drop function payments_allocation_check()",
    *UNGUARD,
]


class Migration(migrations.Migration):
    dependencies = [("payments", "0001_phase2"), ("core", "0004_guards")]
    operations = [migrations.RunSQL(FORWARD, REVERSE)]
