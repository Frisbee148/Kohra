"""Wires settings into running components. Shared by the API, the SQS worker and the Lambda handlers."""

from __future__ import annotations

from typing import Any, Optional

from kohra_agent.agent import KohraAgentOrchestrator
from kohra_agent.authz import Authorizer
from kohra_agent.booking_client import BookingClientProtocol
from kohra_agent.live_agent import LiveAgentRunner, bedrock_model_factory
from kohra_agent.messaging import DisruptionQueue
from kohra_agent.settings import Settings
from kohra_agent.workflow import ApprovalWorkflow


def _aws(service: str, settings: Settings) -> Any:
    import boto3

    return boto3.client(service, region_name=settings.aws_region)


def build_workflow(settings: Settings) -> Optional[ApprovalWorkflow]:
    if not settings.approval_state_machine_arn:
        return None
    return ApprovalWorkflow(_aws("stepfunctions", settings), settings.approval_state_machine_arn)


def build_queue(settings: Settings) -> Optional[DisruptionQueue]:
    if not settings.disruption_queue_url:
        return None
    return DisruptionQueue(_aws("sqs", settings), settings.disruption_queue_url)


def build_orchestrator(
    settings: Settings,
    client: BookingClientProtocol,
    authorizer: Authorizer,
    workflow: Optional[ApprovalWorkflow] = None,
) -> KohraAgentOrchestrator:
    live_agent = None
    if settings.llm_provider == "bedrock":
        live_agent = LiveAgentRunner(
            bedrock_model_factory(settings.bedrock_model_id, settings.aws_region),
            authorizer,
            settings.agent_max_turns,
            settings.agent_max_tool_calls,
        )
    return KohraAgentOrchestrator(
        booking_client=client, live_agent=live_agent, workflow=workflow, llm_provider=settings.llm_provider
    )
