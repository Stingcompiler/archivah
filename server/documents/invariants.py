from core.invariants import count

VERSIONED = {"documents_extractionrecord": "extractionrecord"}


def i8_approved_by_a_person() -> int:
    """Nothing leaves without approval, so approval without a person, or undone work inside it, breaks this."""
    return count(
        "select count(*) from documents_extractionrecord r where r.status = 'approved' and "
        "(r.decided_by_id is null or not exists (select 1 from core_auditentry a where a.entity_id = r.id "
        "and a.action = 'record.approved' and a.actor_id is not null))"
    ) + count(
        "select count(*) from documents_verificationtoken t join documents_extractionrecord r on r.id = t.record_id "
        "where r.status <> 'approved'"
    )


def i9_what_was_read_is_kept() -> int:
    """A trigger keeps what the engine read. This finds one that was removed or switched off."""
    return 2 - count(
        "select count(*) from pg_trigger where tgenabled = 'O' and tgname in ('value_kept', 'record_locked') "
        "and tgrelid in ('documents_fieldvalue'::regclass, 'documents_extractionrecord'::regclass)"
    )


def i10_one_reviewer_at_a_time() -> int:
    return count(
        "select count(*) from (select 1 from documents_batchlease where released_at is null "
        "group by record_id having count(*) > 1) x"
    )


CHECKS = {"I8": i8_approved_by_a_person, "I9": i9_what_was_read_is_kept, "I10": i10_one_reviewer_at_a_time}
