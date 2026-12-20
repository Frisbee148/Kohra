import json
import logging

import pytest

from kohra_agent.agent import KohraAgentOrchestrator
from kohra_agent.booking_client import InMemoryBookingClient
from kohra_agent.observability import JsonFormatter, configure_logging, correlation_id, log_event


def test_pipeline_logs_ids_but_no_guest_details(sample_snapshot, capsys):
    configure_logging()
    KohraAgentOrchestrator(InMemoryBookingClient(sample_snapshot)).handle_disruption_message(
        "Rajesh Sharma's family missed the Bhopal Shatabdi and is arriving at 13:00, call +91 98765 43210",
        event_id="EVT-LOG",
    )
    out = capsys.readouterr().out
    saved = next(e for e in map(json.loads, out.splitlines()) if e["event"] == "PROPOSAL_SAVED")
    assert saved["eventId"] == "EVT-LOG"
    assert saved["proposalId"].startswith("PROP-")
    assert saved["stateVersion"] == 1
    assert "Rajesh" not in out and "Sharma" not in out and "98765" not in out


def test_unapproved_fields_cannot_be_logged():
    with pytest.raises(ValueError, match="guestName"):
        log_event("X", guestName="Rajesh Sharma")


def test_library_messages_are_masked_and_correlated():
    record = logging.LogRecord("lib", logging.INFO, "", 0, "mail a.b@x.com or +91 98765 43210, EVT-12345678", None, None)
    token = correlation_id.set("corr-1")
    entry = json.loads(JsonFormatter().format(record))
    correlation_id.reset(token)
    assert entry["event"] == "mail [email] or [phone], EVT-12345678"
    assert entry["correlationId"] == "corr-1"
