from core.invariants import count

VERSIONED = {"payments_paymentclaim": "paymentclaim"}


def i1_no_row_is_given_away_twice() -> int:
    return count(
        "select count(*) from payments_banktransaction t where t.credit < (select coalesce(sum(a.amount), 0) "
        "from payments_allocation a where a.transaction_id = t.id and a.reversed_at is null)"
    )


def i2_confirmed_means_proven() -> int:
    """Something is given to it, and every row it leans on is in a statement that still stands."""
    return count(
        "select count(*) from payments_paymentclaim c where c.status = 'confirmed' and (not exists "
        "(select 1 from payments_allocation a where a.claim_id = c.id and a.reversed_at is null) or exists "
        "(select 1 from payments_allocation a where a.claim_id = c.id and a.reversed_at is null and not exists "
        "(select 1 from payments_statementline l join payments_statementimport s on s.id = l.statement_id "
        "where l.transaction_id = a.transaction_id and s.status = 'imported')))"
    )


def i3_bank_rows_are_locked() -> int:
    """Two triggers keep these tables as they were written. This finds one that was removed or switched off."""
    return 2 - count(
        "select count(*) from pg_trigger where tgname = 'append_only' and tgenabled = 'O' and tgrelid in "
        "('payments_banktransaction'::regclass, 'payments_statementline'::regclass)"
    )


def i5_balances_follow() -> int:
    """Each statement's rows, in their order, still add up from its opening to its closing balance."""
    return count(
        """select count(*) from (
             select t.balance, t.credit, t.debit, s.closing_balance,
                    lag(t.balance, 1, s.opening_balance) over w as before,
                    row_number() over w = count(*) over (partition by s.id) as last
             from payments_statementline l
             join payments_statementimport s on s.id = l.statement_id
             join payments_banktransaction t on t.id = l.transaction_id
             window w as (partition by s.id order by l.position)
           ) x where balance <> before + credit - debit or (last and balance <> closing_balance)"""
    )


def i7_money_is_whole() -> int:
    """Every money column is a BIGINT, and so are any added later under these names."""
    return count(
        "select count(*) from information_schema.columns where table_schema = 'public' and data_type <> 'bigint' "
        "and column_name in ('amount', 'credit', 'debit', 'balance', 'opening_balance', 'closing_balance', 'units')"
    )


CHECKS = {
    "I1": i1_no_row_is_given_away_twice,
    "I2": i2_confirmed_means_proven,
    "I3": i3_bank_rows_are_locked,
    "I5": i5_balances_follow,
    "I7": i7_money_is_whole,
}
