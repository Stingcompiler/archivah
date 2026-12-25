from celery import shared_task

from . import jobs
from .models import pulse


@shared_task
def run_job(job_id: str) -> None:
    jobs.run(job_id)


@shared_task
def sweep() -> None:
    """Finds jobs whose time came, and jobs whose worker or announcement was lost."""
    pulse("workers")
    for row in jobs.due():
        jobs.announce(row)


@shared_task
def nightly() -> None:
    from django.core.management import call_command

    call_command("nightly")
