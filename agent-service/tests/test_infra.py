"""Keeps the deployed definitions in step with the code they are supposed to mirror."""

import json
from pathlib import Path
import re

import cedarpy
import yaml

from kohra_agent import workflow
from kohra_agent.authz import cedar_policies

INFRA = Path(__file__).resolve().parents[2] / "infra"


class CloudFormationLoader(yaml.SafeLoader):
    pass


CloudFormationLoader.add_multi_constructor("!", lambda loader, suffix, node: {suffix: getattr(node, "value", None)})
TEMPLATE = yaml.load((INFRA / "template.yaml").read_text(), CloudFormationLoader)
ASL = json.loads((INFRA / "step-functions-approval.asl.json").read_text())


def normalized(cedar: str) -> list[str]:
    without_comments = re.sub(r"^\s*(//.*|@id\(.*\))$", "", cedar, flags=re.M)
    return sorted(" ".join(p.split()) for p in without_comments.split(";") if p.strip())


def test_deployed_policies_match_the_local_ones():
    deployed = [
        r["Properties"]["Definition"]["Static"]["Statement"]
        for r in TEMPLATE["Resources"].values()
        if r["Type"] == "AWS::VerifiedPermissions::Policy"
    ]
    assert normalized("\n".join(deployed)) == normalized(cedar_policies())
    schema = TEMPLATE["Resources"]["PolicyStore"]["Properties"]["Schema"]["CedarJson"]
    result = cedarpy.validate_policies("\n".join(deployed), json.loads(schema))
    assert result.validation_passed, result.errors


def test_every_state_is_defined_and_reachable():
    states = ASL["States"]
    targets = {ASL["StartAt"]}
    for state in states.values():
        targets |= {state[k] for k in ("Next", "Default") if k in state}
        targets |= {rule["Next"] for k in ("Choices", "Catch") for rule in state.get(k, [])}
    assert targets == set(states)


def test_state_machine_and_python_agree_on_names():
    waiting = ASL["States"]["WaitForExplicitHostApproval"]
    caught = {e for rule in waiting["Catch"] for e in rule["ErrorEquals"]}
    assert {workflow.HOST_REJECTED, workflow.ALREADY_DECIDED} <= caught
    commit = ASL["States"]["CommitViaJavaBookingService"]
    assert commit["Catch"][0]["ErrorEquals"] == [workflow.StaleProposalException.__name__]


def test_workflow_timeout_matches_proposal_lifetime():
    booking = TEMPLATE["Resources"]["BookingFunction"]["Properties"]["Environment"]["Variables"]
    assert int(booking["PROPOSAL_TTL_SECONDS"]) == ASL["States"]["WaitForExplicitHostApproval"]["TimeoutSeconds"]
