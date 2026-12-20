"""Long-polling SQS worker for running outside Lambda: uv run python -m kohra_agent.worker"""

from __future__ import annotations

from kohra_agent.authz import build_authorizer
from kohra_agent.booking_client import build_booking_client
from kohra_agent.bootstrap import build_orchestrator, build_queue, build_workflow
from kohra_agent.messaging import poll_once
from kohra_agent.observability import configure_logging, log_event
from kohra_agent.settings import Settings


def main() -> None:
    configure_logging()
    settings = Settings.from_env()
    queue = build_queue(settings)
    if queue is None:
        raise SystemExit("DISRUPTION_QUEUE_URL must be set to run the worker")
    orchestrator = build_orchestrator(
        settings, build_booking_client(settings), build_authorizer(settings), build_workflow(settings)
    )
    log_event("WORKER_STARTED")
    while True:
        poll_once(orchestrator, queue)


if __name__ == "__main__":
    main()
