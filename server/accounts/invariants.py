from core.invariants import count


def i12_credit_is_never_below_zero() -> int:
    """Each balance is the sum up to it, and none is below zero."""
    return count(
        "select count(*) from (select balance, sum(units) over (partition by tenant_id order by position) as real "
        "from accounts_creditledger) x where balance <> real or balance < 0"
    )


CHECKS = {"I12": i12_credit_is_never_below_zero}
