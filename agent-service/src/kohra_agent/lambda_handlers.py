"""AWS Lambda entry points, wired in infra/template.yaml. Components are built once per container."""

from __future__ import annotations

from functools import lru_cache
from typing import Any

from kohra_agent.authz import build_authorizer
from kohra_agent.booking_client import build_booking_client
from kohra_agent.bootstrap import build_orchestrator, build_workflow
from kohra_agent.messaging import handle_sqs_batch
from kohra_agent.observability import configure_logging
from kohra_agent.settings import Settings
from kohra_agent.workflow import WorkflowTasks


@lru_cache
def _api() -> Any:
    from mangum import Mangum

    from kohra_agent.api import create_app

    return Mangum(create_app(), lifespan="off")


@lru_cache
def _orchestrator() -> Any:
    configure_logging()
    settings = Settings.from_env()
    return build_orchestrator(
        settings, build_booking_client(settings), build_authorizer(settings), build_workflow(settings)
    )


@lru_cache
def _workflow_tasks() -> WorkflowTasks:
    import boto3

    configure_logging()
    settings = Settings.from_env()
    return WorkflowTasks(
        build_booking_client(settings),
        build_authorizer(settings),
        boto3.client("stepfunctions", region_name=settings.aws_region),
    )


def api_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    return _api()(event, context)


def queue_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    return handle_sqs_batch(_orchestrator(), event)


def workflow_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    return _workflow_tasks().handle(event)
