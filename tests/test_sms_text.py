"""
Every SMS is converted to the plain SMS alphabet (GSM-7) before it is rendered, billed or sent.

Regression for Sentry INVITATIONS-BACKEND-3: Beem is sent encoding 0 and refuses anything outside
GSM-7 ("Enter a plain text message only..."). A staff invite from a workspace whose name had a
character like that failed, and a curly quote or emoji in the invitation message would have failed
the send for every guest.
"""

import json

import pytest
import responses
from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.events.models import MessageTemplate
from apps.invitations.models import Delivery
from apps.invitations.sending import queue_send
from apps.messaging.providers import BeemProvider
from apps.messaging.text import is_gsm7, sms_segments, to_gsm7
from apps.tenancy.context import workspace_context

from .conftest import make_invitation

URL = "https://beem.test/v1/send"


def beem_like(request):
    """Answers the way Beem does: a 400 for any character outside GSM-7."""
    message = json.loads(request.body)["message"]
    if not is_gsm7(message):
        return 400, {}, json.dumps({"data": {"error_code": "API_UNSUPPORTED_VALUE", "message": "Enter a plain text message only."}})
    return 200, {}, json.dumps({"successful": True, "request_id": 7, "code": 100, "message": "ok"})


@pytest.fixture
def beem(settings):
    settings.MESSAGING = {**settings.MESSAGING, "DEFAULT_PROVIDER": "beem", "BEEM_API_KEY": "k", "BEEM_SECRET_KEY": "s", "BEEM_SENDER_ID": "NYUMBAHUB", "BEEM_SEND_URL": URL}
    with responses.RequestsMock(assert_all_requests_are_fired=False) as rsps:
        rsps.add_callback(responses.POST, URL, callback=beem_like)
        yield rsps


@pytest.mark.parametrize(
    "typed, sent",
    [
        ("Mama’s Kitchen", "Mama's Kitchen"),
        ("“Karibu” – see you…", '"Karibu" - see you...'),
        ("Welcome Amina \U0001F389 trickshot.tech/i/x", "Welcome Amina trickshot.tech/i/x"),
        ("Crêpe for Renée", "Crepe for Renée"),  # é is in GSM-7 and stays; ê is not
        ("line one  \nline two", "line one\nline two"),
        ("Plain Swahili: Karibu sana, {name}!", "Plain Swahili: Karibu sana, {name}!"),
    ],
)
def test_to_gsm7(typed, sent):
    assert to_gsm7(typed) == sent
    assert is_gsm7(to_gsm7(typed))


def test_segments_count_the_text_that_is_sent():
    s = sms_segments("You’re invited " + "x" * 140)
    assert s == {"characters": 155, "segments": 1, "encoding": "GSM-7", "converted": True}
    assert sms_segments("x" * 161)["segments"] == 2
    assert sms_segments("{x}")["characters"] == 5  # braces are extension characters and cost two
    assert sms_segments("plain")["converted"] is False


@responses.activate
def test_beem_payload_is_always_plain_text():
    responses.post(URL, json={"successful": True, "request_id": 1})
    BeemProvider("k", "s", "NYUMBAHUB", send_url=URL).send(to="+255712345678", body="Karibu ’ \U0001F389", reference="d1")
    sent = json.loads(responses.calls[0].request.body)
    assert sent["encoding"] == 0 and is_gsm7(sent["message"])


def test_staff_invite_from_a_workspace_with_a_curly_apostrophe_sends(api_a, ws_a, beem, mailoutbox, django_capture_on_commit_callbacks):
    ws_a.name = "Mama’s Events \U0001F389"
    ws_a.save(update_fields=["name"])
    with django_capture_on_commit_callbacks(execute=True):
        r = api_a.post(f"/api/workspaces/{ws_a.slug}/members/", {"email": "door@x.co", "phone": "0712 345 678", "role": "door_staff"}, format="json")
    assert r.status_code == 201, r.data
    assert r.data["delivery"]["sms"] == "sent"
    assert json.loads(beem.calls[0].request.body)["message"].startswith("Mama's Events added you")


def test_invitation_message_with_emoji_and_curly_quotes_still_sends(ws_a, admin_a, event_a, beem):
    with workspace_context(ws_a):
        MessageTemplate.objects.filter(event=event_a).update(body="You’re invited, {name} \U0001F389 — card: {link}")
        inv = make_invitation(ws_a, event_a)
        [delivery_id] = queue_send(event=event_a, invitation_ids=[inv.pk], user=admin_a)
        d = Delivery.objects.get(pk=delivery_id)
    assert d.status == Delivery.Status.SENT, d.error
    assert d.body.startswith("You're invited, Amina Hassan - card: ")  # stored as sent, emoji gone
    assert is_gsm7(json.loads(beem.calls[0].request.body)["message"])


def test_message_editor_reports_conversion(api_a, ws_a, event_a):
    url = f"/api/workspaces/{ws_a.slug}/events/{event_a.pk}/message/"
    r = api_a.put(url, {"body": "Welcome {name} \U0001F389 {link}"})
    assert r.status_code == 200
    assert r.data["segments"]["converted"] is True and r.data["segments"]["encoding"] == "GSM-7"
    assert "\U0001F389" not in r.data["preview"]


def test_guest_list_runs_a_fixed_number_of_queries(api_a, ws_a, event_a, admin_a):
    """Regression for Sentry INVITATIONS-BACKEND-2 (N+1 on the guest list)."""
    url = f"/api/workspaces/{ws_a.slug}/events/{event_a.pk}/invitations/?page_size=25"

    def add_guests(n, start):
        with workspace_context(ws_a):
            for i in range(start, start + n):
                inv = make_invitation(ws_a, event_a, name=f"Guest {i}", phone=f"+2557123400{i:02d}")
                for seq in (1, 2):
                    Delivery.objects.create(workspace=ws_a, invitation=inv, sequence=seq, body="x", status=Delivery.Status.SENT)

    add_guests(2, 0)
    with CaptureQueriesContext(connection) as few:
        assert api_a.get(url).status_code == 200
    add_guests(8, 2)
    with CaptureQueriesContext(connection) as many:
        r = api_a.get(url)
    assert r.status_code == 200
    assert len(many) == len(few), f"{len(few)} queries for 2 guests, {len(many)} for 10"
    rows = r.data["results"] if isinstance(r.data, dict) else r.data
    assert all(row["last_delivery"]["sequence"] == 2 for row in rows)
