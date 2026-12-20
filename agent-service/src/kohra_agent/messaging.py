"""Amazon SQS FIFO intake: producer used by the API, consumer used by Lambda and the local worker."""

from __future__ import annotations

import hashlib
import json
import logging
from typing import TYPE_CHECKING, Any

from kohra_agent.models import ObjectiveWeights
from kohra_agent.observability import correlation_id, log_event

if TYPE_CHECKING:
    from kohra_agent.agent import KohraAgentOrchestrator

# Every event of a wedding shares one ordered group. Grouping by train would let two trains be planned
# at once against the same cabs, so one of the two proposals would always turn out stale.
MESSAGE_GROUP_ID = "WEDDING-DEFAULT"


class EventProcessingError(RuntimeError):
    """Raised so SQS redelivers the message and eventually moves it to the dead-letter queue."""


class DisruptionQueue:
    def __init__(self, sqs_client: Any, queue_url: str) -> None:
        self.sqs = sqs_client
        self.queue_url = queue_url

    def enqueue(self, payload: dict[str, Any]) -> None:
        # A clarification reply or a retry after a failure reuses the eventId, so that alone cannot be the
        # deduplication ID: SQS would silently drop the second message. True repeats that get through are
        # recognised later by the stored session and the booking service's event record.
        identity = json.dumps([payload["eventId"], payload.get("clarificationReply"), payload.get("eventTimestamp")])
        self.sqs.send_message(
            QueueUrl=self.queue_url,
            MessageBody=json.dumps(payload),
            MessageGroupId=MESSAGE_GROUP_ID,
            MessageDeduplicationId=hashlib.sha256(identity.encode()).hexdigest(),
        )
        log_event("DISRUPTION_ENQUEUED", eventId=payload["eventId"])


def process_message(orchestrator: "KohraAgentOrchestrator", body: str, receive_count: int) -> dict[str, Any]:
    payload = json.loads(body)
    event_id = payload["eventId"]
    token = correlation_id.set(event_id)
    try:
        weights = payload.get("weights")
        result = orchestrator.handle_disruption_message(
            message=payload.get("message"),
            event_id=event_id,
            clarification_reply=payload.get("clarificationReply"),
            weights=ObjectiveWeights.model_validate(weights) if weights else None,
            event_timestamp=payload.get("eventTimestamp"),
            resume=receive_count > 1,
        )
        log_event("DISRUPTION_PROCESSED", eventId=event_id, status=result["status"], receiveCount=receive_count)
        if result.get("error"):
            raise EventProcessingError(event_id)
        return result
    finally:
        correlation_id.reset(token)


def handle_sqs_batch(orchestrator: "KohraAgentOrchestrator", event: dict[str, Any]) -> dict[str, Any]:
    """Lambda SQS handler. After a failure the rest of the batch is returned too, which keeps FIFO order."""
    records = event.get("Records", [])
    for index, record in enumerate(records):
        try:
            receive_count = int(record.get("attributes", {}).get("ApproximateReceiveCount", "1"))
            process_message(orchestrator, record["body"], receive_count)
        except Exception as exc:
            log_event("DISRUPTION_PROCESSING_FAILED", logging.ERROR, errorType=type(exc).__name__)
            return {"batchItemFailures": [{"itemIdentifier": r["messageId"]} for r in records[index:]]}
    return {"batchItemFailures": []}


def poll_once(orchestrator: "KohraAgentOrchestrator", queue: DisruptionQueue, wait_seconds: int = 20) -> int:
    """Receives and processes one message. Returns how many were completed."""
    response = queue.sqs.receive_message(
        QueueUrl=queue.queue_url,
        MaxNumberOfMessages=1,
        WaitTimeSeconds=wait_seconds,
        AttributeNames=["ApproximateReceiveCount"],
    )
    completed = 0
    for message in response.get("Messages", []):
        try:
            process_message(orchestrator, message["Body"], int(message["Attributes"]["ApproximateReceiveCount"]))
        except Exception as exc:
            log_event("DISRUPTION_PROCESSING_FAILED", logging.ERROR, errorType=type(exc).__name__)
            continue  # Not deleted: it becomes visible again after the visibility timeout
        queue.sqs.delete_message(QueueUrl=queue.queue_url, ReceiptHandle=message["ReceiptHandle"])
        completed += 1
    return completed
