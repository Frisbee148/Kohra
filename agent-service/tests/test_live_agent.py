"""Drives the real strands Agent and BedrockModel; only the Bedrock HTTP client is scripted."""

from types import SimpleNamespace

import pytest
from strands.models import BedrockModel

from kohra_agent.agent import KohraAgentOrchestrator
from kohra_agent.authz import LocalCedarAuthorizer
from kohra_agent.booking_client import InMemoryBookingClient
from kohra_agent.live_agent import LiveAgentRunner

FOG = "Bhopal Shatabdi Express (TR-12002) is delayed by 2 hours 30 minutes"


class ScriptedBedrock:
    """Each step is final text, or a function of the latest tool result returning (tool, input)."""

    meta = SimpleNamespace(region_name="us-east-1")

    def __init__(self, steps):
        self.steps = list(steps)
        self.requests = []

    def converse(self, **request):
        self.requests.append(request)
        step = self.steps.pop(0) if len(self.steps) > 1 else self.steps[0]
        if isinstance(step, Exception):
            raise step
        if isinstance(step, str):
            content, stop = [{"text": step}], "end_turn"
        else:
            name, args = step(self.proposal_id())
            content = [{"toolUse": {"toolUseId": f"t{len(self.requests)}", "name": name, "input": args}}]
            stop = "tool_use"
        return {
            "output": {"message": {"role": "assistant", "content": content}},
            "stopReason": stop,
            "usage": {"inputTokens": 1, "outputTokens": 1, "totalTokens": 2},
            "metrics": {"latencyMs": 1},
        }

    def proposal_id(self):
        import re

        ids = re.findall(r"PROP-[0-9A-F]{8}", str(self.requests[-1]["messages"]))
        return ids[-1] if ids else None


def call(tool, **args):
    return lambda _: (tool, args)


def with_proposal(tool, **args):
    return lambda proposal_id: (tool, {"proposal_id": proposal_id, **args})


HAPPY_PATH = [
    call("get_train_details", train_id="TR-12002"),
    call("get_affected_guests", train_id="TR-12002"),
    call("get_current_allocations", guest_ids=["G-01"]),
    call("optimize_cab_assignments", train_id="TR-12002"),
    with_proposal("validate_proposal"),
    with_proposal("request_host_approval"),
    "Plan sent to the host.",
]


@pytest.fixture
def run_live(sample_snapshot, monkeypatch):
    def run(steps, message=FOG, max_turns=8, max_tool_calls=12):
        bedrock = ScriptedBedrock(steps)

        def factory():
            model = BedrockModel(model_id="amazon.nova-micro-v1:0", region_name="us-east-1", streaming=False)
            model.client = bedrock
            return model

        client = InMemoryBookingClient(sample_snapshot)
        runner = LiveAgentRunner(factory, LocalCedarAuthorizer(), max_turns, max_tool_calls)
        result = KohraAgentOrchestrator(client, live_agent=runner).handle_disruption_message(message)
        return result, client, bedrock

    return run


def test_model_drives_all_tools_and_every_call_is_audited(run_live):
    result, client, _ = run_live(HAPPY_PATH)

    assert result["status"] == "AWAITING_APPROVAL"
    assert result["agentRun"]["mode"] == "live"
    assert result["agentRun"]["summary"] == "Plan sent to the host."
    expected = [
        "get_train_details", "get_affected_guests", "get_current_allocations",
        "optimize_cab_assignments", "validate_proposal", "request_host_approval",
    ]
    assert [c["tool"] for c in result["agentRun"]["toolCalls"]] == expected
    audited = [e["details"]["tool"] for e in client.list_audit() if e["eventType"] == "AGENT_TOOL_CALL"]
    assert audited == expected
    assert client.get_state().stateVersion == 1


def test_guest_names_are_not_sent_to_the_model(run_live):
    _, _, bedrock = run_live(HAPPY_PATH)
    sent = str([r["messages"] for r in bedrock.requests])
    assert "G-01" in sent
    assert "Rajesh" not in sent and "Sharma" not in sent.replace("GRP-SHARMA", "")


def test_endless_tool_calling_is_cut_off_and_falls_back(run_live):
    result, _, bedrock = run_live([call("get_train_details", train_id="TR-12002")], max_turns=4)
    assert len(bedrock.requests) == 4
    assert result["agentRun"]["stopReason"] == "limit_turns"
    assert result["agentRun"]["mode"] == "deterministic-fallback"
    assert result["status"] == "AWAITING_APPROVAL"


def test_tool_call_limit_blocks_further_execution(run_live):
    result, _, _ = run_live([call("get_train_details", train_id="TR-12002")], max_turns=5, max_tool_calls=2)
    outcomes = [c["outcome"] for c in result["agentRun"]["toolCalls"]]
    assert outcomes[:2] == ["SUCCESS", "SUCCESS"]
    assert set(outcomes[2:]) == {"ERROR"}


def test_agent_cannot_commit_or_skip_validation(run_live):
    result, client, bedrock = run_live(
        [
            call("optimize_cab_assignments", train_id="TR-12002"),
            with_proposal("request_host_approval"),
            with_proposal("commit_approved_plan", expected_version=1),
            "Done, everything is committed!",
        ]
    )
    assert [c["outcome"] for c in result["agentRun"]["toolCalls"]] == ["SUCCESS", "ERROR", "ERROR"]
    assert "may not commit" in str(bedrock.requests[-1]["messages"])
    assert result["agentRun"]["mode"] == "deterministic-fallback"
    assert result["agentRun"]["summary"] == ""  # A false claim from a discarded run is not shown
    assert client.get_state().stateVersion == 1
    assert client.get_proposal(result["proposal"]["proposalId"])["status"] == "AWAITING_APPROVAL"


def test_model_cannot_redirect_the_plan_to_another_train(run_live):
    result, _, _ = run_live([call("optimize_cab_assignments", train_id="TR-12302"), "ok"])
    assert result["agentRun"]["toolCalls"][0]["outcome"] == "ERROR"
    assert result["proposal"]["trainId"] == "TR-12002"


def test_bedrock_outage_falls_back_to_the_deterministic_pipeline(run_live):
    result, _, _ = run_live([ConnectionError("no route to bedrock")])
    assert result["status"] == "AWAITING_APPROVAL"
    assert result["agentRun"]["mode"] == "deterministic-fallback"
    assert result["agentRun"]["errorType"]


def test_infeasible_plan_reported_by_the_agent_is_kept_as_failed(run_live):
    result, _, _ = run_live(
        [call("optimize_cab_assignments", train_id="TR-12002"), "No cab is available at that time."],
        message="Bhopal Shatabdi Express (TR-12002) is now arriving at 22:00",
    )
    assert result["agentRun"]["mode"] == "live"
    assert result["status"] == "FAILED"


def test_throttled_model_falls_back_quickly(run_live):
    from botocore.exceptions import ClientError

    throttled = ClientError({"Error": {"Code": "ThrottlingException", "Message": "Too many tokens per day"}}, "Converse")
    result, _, bedrock = run_live([throttled])
    assert len(bedrock.requests) == 2
    assert result["status"] == "AWAITING_APPROVAL"
