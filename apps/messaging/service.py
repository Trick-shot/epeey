"""
Small façade so other apps never touch providers directly, and so every
message, invitation or not, is metered against its workspace.
"""

import uuid

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from apps.tenancy.models import UsageRecord

from .providers import SendResult, get_provider_for
from .text import sms_segments, to_gsm7  # noqa: F401  (sms_segments is imported from here by events and billing)


def record_usage(workspace, channel: str = "sms", n: int = 1):
    now = timezone.now()
    with transaction.atomic():
        row, _ = UsageRecord.objects.get_or_create(workspace=workspace, year=now.year, month=now.month, channel=channel)
        UsageRecord.objects.filter(pk=row.pk).update(count=F("count") + n)


def send_transactional_sms(*, workspace, to: str, body: str, reference: str | None = None, kind: str | None = None, event=None, invitation=None, recipient: str = "") -> SendResult:
    """Send one SMS. With `kind`, the accepted SMS is also written to the billing ledger."""
    # Bill exactly what is sent: a workspace name like "Mama’s Kitchen" must not fail the send.
    body = to_gsm7(body)
    provider = get_provider_for(workspace)
    result = provider.send(to=to, body=body, reference=reference or uuid.uuid4().hex)
    record_usage(workspace, "sms")
    if kind:
        from apps.billing.service import record_charge

        record_charge(workspace=workspace, body=body, kind=kind, event=event, invitation=invitation, recipient=recipient, provider_message_id=result.provider_message_id)
    return result

