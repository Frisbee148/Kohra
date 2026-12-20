"""Cedar authorization: evaluated in-process by default, or by Amazon Verified Permissions."""

from __future__ import annotations

from enum import StrEnum
from functools import lru_cache
import hmac
from importlib.resources import files
from typing import Any, Optional, Protocol

import cedarpy

from kohra_agent.observability import log_event
from kohra_agent.settings import Settings

WEDDING_ID = "DEFAULT"


class Principal(StrEnum):
    HOST = "Host"
    COORDINATOR = "Coordinator"
    AGENT = "Agent"
    WORKFLOW = "Workflow"


class Action(StrEnum):
    VIEW = "view"
    SUBMIT_DISRUPTION = "submitDisruption"
    MANAGE_DEMO = "manageDemo"
    MANAGE_BOOKINGS = "manageBookings"
    REQUEST_APPROVAL = "requestApproval"
    APPROVE = "approve"
    REJECT = "reject"
    COMMIT = "commit"


class AuthorizationDenied(PermissionError):
    def __init__(self, principal: Principal, action: Action) -> None:
        self.principal = principal
        self.action = action
        super().__init__(f"{principal} is not permitted to {action}")


class Authorizer(Protocol):
    def is_allowed(
        self, principal: Principal, action: Action, proposal: Optional[dict[str, Any]] = None
    ) -> bool: ...


def _policy_file(name: str) -> str:
    return files("kohra_agent").joinpath("policies", name).read_text(encoding="utf-8")


@lru_cache
def cedar_policies() -> str:
    return _policy_file("kohra.cedar")


@lru_cache
def cedar_schema() -> str:
    return _policy_file("kohra.cedarschema")


class LocalCedarAuthorizer:
    def is_allowed(
        self, principal: Principal, action: Action, proposal: Optional[dict[str, Any]] = None
    ) -> bool:
        principal_uid = {"type": f"Kohra::{principal}", "id": principal.lower()}
        wedding_uid = {"type": "Kohra::Wedding", "id": WEDDING_ID}
        entities = [
            {"uid": principal_uid, "attrs": {}, "parents": []},
            {"uid": wedding_uid, "attrs": {}, "parents": []},
        ]
        resource_uid = wedding_uid
        if proposal is not None:
            resource_uid = {"type": "Kohra::Proposal", "id": proposal["proposalId"]}
            entities.append(
                {"uid": resource_uid, "attrs": {"status": proposal["status"]}, "parents": [wedding_uid]}
            )
        result = cedarpy.is_authorized(
            {
                "principal": principal_uid,
                "action": {"type": "Kohra::Action", "id": str(action)},
                "resource": resource_uid,
                "context": {},
            },
            cedar_policies(),
            entities,
            cedar_schema(),
        )
        return result.allowed


class VerifiedPermissionsAuthorizer:
    """Same decision, made by the policy store deployed from infra/template.yaml."""

    def __init__(self, policy_store_id: str, client: Any) -> None:
        self.policy_store_id = policy_store_id
        self.client = client

    def is_allowed(
        self, principal: Principal, action: Action, proposal: Optional[dict[str, Any]] = None
    ) -> bool:
        request: dict[str, Any] = {
            "policyStoreId": self.policy_store_id,
            "principal": {"entityType": f"Kohra::{principal}", "entityId": principal.lower()},
            "action": {"actionType": "Kohra::Action", "actionId": str(action)},
            "resource": {"entityType": "Kohra::Wedding", "entityId": WEDDING_ID},
        }
        if proposal is not None:
            request["resource"] = {"entityType": "Kohra::Proposal", "entityId": proposal["proposalId"]}
            request["entities"] = {
                "entityList": [
                    {
                        "identifier": request["resource"],
                        "attributes": {"status": {"string": proposal["status"]}},
                        "parents": [{"entityType": "Kohra::Wedding", "entityId": WEDDING_ID}],
                    }
                ]
            }
        # An unreachable policy store raises, which callers surface as an error: never an implicit allow
        return self.client.is_authorized(**request)["decision"] == "ALLOW"


def build_authorizer(settings: Settings) -> Authorizer:
    if settings.policy_store_id:
        import boto3

        client = boto3.client("verifiedpermissions", region_name=settings.aws_region)
        return VerifiedPermissionsAuthorizer(settings.policy_store_id, client)
    return LocalCedarAuthorizer()


def require(
    authorizer: Authorizer, principal: Principal, action: Action, proposal: Optional[dict[str, Any]] = None
) -> None:
    if not authorizer.is_allowed(principal, action, proposal):
        log_event(
            "AUTHORIZATION_DENIED",
            principal=str(principal),
            action=str(action),
            proposalId=proposal["proposalId"] if proposal else None,
        )
        raise AuthorizationDenied(principal, action)


def token_matches(presented: Optional[str], expected: str) -> bool:
    return bool(expected) and hmac.compare_digest((presented or "").encode(), expected.encode())
