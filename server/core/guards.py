"""SQL for the rules the database keeps by itself. Every app's migration uses these for its tables.

I4: a row cannot point at another tenant's row, and cannot move to another tenant.
"""


def tenant_guards(
    tables: list[str],
    links: list[tuple[str, str, str]],
    *,
    append_only: tuple[str, ...] = (),
    known: tuple[str, ...] = (),
) -> tuple[list[str], list[str]]:
    """`links` are (table, column, target). `known` targets already have the (tenant_id, id) key."""
    targets = sorted({t for _, _, t in links} - set(known))
    forward = [
        *[
            f"create trigger append_only before update or delete on {t} for each row "
            f"execute function archivah_append_only()"
            for t in append_only
        ],
        *[
            f"create trigger fixed_tenant before update of tenant_id on {t} for each row "
            f"when (old.tenant_id is distinct from new.tenant_id) execute function archivah_fixed_tenant()"
            for t in tables
            if t not in append_only
        ],
        *[f"alter table {t} add constraint {t}_tenant_id_uniq unique (tenant_id, id)" for t in targets],
        *[
            f"alter table {t} add constraint {t}_{c}_same_tenant foreign key (tenant_id, {c}) "
            f"references {target} (tenant_id, id) deferrable initially deferred"
            for t, c, target in links
        ],
    ]
    reverse = [
        *[f"alter table {t} drop constraint {t}_{c}_same_tenant" for t, c, _ in links],
        *[f"alter table {t} drop constraint {t}_tenant_id_uniq" for t in targets],
        *[f"drop trigger fixed_tenant on {t}" for t in tables if t not in append_only],
        *[f"drop trigger append_only on {t}" for t in append_only],
    ]
    return forward, reverse
