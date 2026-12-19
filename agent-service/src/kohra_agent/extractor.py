from __future__ import annotations

import json
import os
import re
from typing import Optional

from kohra_agent.models import ExtractedDisruption, Guest, Train
from kohra_agent.time_utils import add_minutes_hhmm, parse_hhmm


def _match_trains(text: str, trains: list[Train]) -> list[Train]:
    lower = text.lower()
    matched: list[Train] = []
    for t in trains:
        if t.trainId.lower() in lower:
            matched.append(t)
            continue
        # Match numeric train code (e.g. 12002)
        digits = re.sub(r"\D", "", t.trainId)
        if digits and re.search(rf"\b{re.escape(digits)}\b", lower):
            matched.append(t)
            continue
        # Match distinctive train name tokens (e.g. "bhopal shatabdi", "howrah rajdhani", "mumbai rajdhani")
        name_lower = t.name.lower().replace(" express", "").strip()
        if name_lower in lower:
            matched.append(t)
            continue
        first_token = name_lower.split()[0]
        if len(first_token) >= 4 and re.search(rf"\b{re.escape(first_token)}\b", lower):
            matched.append(t)
    return matched


def _extract_delay_minutes(text: str) -> Optional[int]:
    lower = text.lower()
    # Pattern: "2 hours 30 minutes" / "2 hr 15 min" / "1h 30m"
    m_hm = re.search(
        r"(\d+(?:\.\d+)?)\s*(?:hours?|hrs?|h)\s*(?:and\s*)?(\d+)\s*(?:minutes?|mins?|m)\b",
        lower,
    )
    if m_hm:
        return int(round(float(m_hm.group(1)) * 60 + int(m_hm.group(2))))

    # Pattern: "2.5 hours" / "2 hrs" / "3h"
    m_h = re.search(r"(\d+(?:\.\d+)?)\s*(?:hours?|hrs?|h)\b", lower)
    if m_h:
        return int(round(float(m_h.group(1)) * 60))

    # Pattern: "90 minutes" / "150 mins" / "45 min"
    m_m = re.search(r"(\d+)\s*(?:minutes?|mins?|m)\b", lower)
    if m_m:
        return int(m_m.group(1))

    return None


def _extract_revised_time(text: str) -> Optional[str]:
    # Matches explicit arrival times like "11:00", "11:30 AM", "2:15 PM", "14:00"
    m = re.search(
        r"(?:arriving|arrival|reach(?:ing)?|at|eta|revised(?:\s+arrival)?(?:\s+time)?)\s*(?:at\s*|is\s*|:?\s*)(\d{1,2}):(\d{2})\s*(am|pm)?",
        text.lower(),
    )
    if not m:
        return None
    hour = int(m.group(1))
    minute = int(m.group(2))
    ampm = m.group(3)
    if ampm == "pm" and hour < 12:
        hour += 12
    elif ampm == "am" and hour == 12:
        hour = 0
    if 0 <= hour <= 23 and 0 <= minute <= 59:
        return f"{hour:02d}:{minute:02d}"
    return None


def _extract_location(text: str, train: Optional[Train]) -> Optional[str]:
    upper = text.upper()
    for code in ("NDLS", "NZM", "ANVT", "DLI"):
        if re.search(rf"\b{code}\b", upper):
            return code
    if "new delhi" in text.lower():
        return "NDLS"
    return train.station if train else None


def _try_bedrock_nova_extraction(
    combined_text: str, trains: list[Train]
) -> Optional[dict]:
    """
    Optional Amazon Bedrock (Nova) extraction when LLM_PROVIDER=bedrock is enabled
    and AWS credentials are present. Falls back safely on any error.
    """
    if os.getenv("LLM_PROVIDER", "local").lower() != "bedrock":
        return None
    try:
        import boto3

        model_id = os.getenv("BEDROCK_MODEL_ID", "amazon.nova-micro-v1:0")
        region = os.getenv("AWS_REGION", "us-east-1")
        client = boto3.client("bedrock-runtime", region_name=region)
        train_catalog = [{"trainId": t.trainId, "name": t.name, "scheduledArrival": t.scheduledArrival} for t in trains]
        prompt = (
            "Extract structured winter train delay fields from the message below as strict JSON with keys: "
            "train_id (string or null), delay_minutes (integer or null), revised_arrival (HH:MM 24h or null), "
            "location (string or null). Known trains: "
            f"{json.dumps(train_catalog)}\nMessage: {combined_text}\nReturn ONLY valid JSON."
        )
        resp = client.converse(
            modelId=model_id,
            messages=[{"role": "user", "content": [{"text": prompt}]}],
            inferenceConfig={"temperature": 0.0, "maxTokens": 256},
        )
        raw_out = resp["output"]["message"]["content"][0]["text"].strip()
        # Strip markdown fences if present
        raw_out = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_out, flags=re.DOTALL)
        return json.loads(raw_out)
    except Exception:
        return None


def extract_disruption_facts(
    message: str,
    trains: list[Train],
    guests: list[Guest],
    clarification_reply: Optional[str] = None,
) -> ExtractedDisruption:
    """
    Natural-language disruption extractor (FR-03).
    Extracts train, guest mentions, delay duration, revised arrival, and location.
    Requests clarification whenever critical fields are missing or ambiguous.
    """
    combined = f"{message.strip()} {clarification_reply.strip()}".strip() if clarification_reply else message.strip()
    source = "deterministic-local"

    bedrock_data = _try_bedrock_nova_extraction(combined, trains)
    matched_trains = _match_trains(combined, trains)

    train: Optional[Train] = None
    clarification_questions: list[str] = []

    if bedrock_data and bedrock_data.get("train_id"):
        by_id = {t.trainId: t for t in trains}
        if bedrock_data["train_id"] in by_id:
            train = by_id[bedrock_data["train_id"]]
            source = "amazon-bedrock-nova"

    if train is None:
        if len(matched_trains) == 1:
            train = matched_trains[0]
        elif len(matched_trains) > 1:
            names = ", ".join(f"{t.name} ({t.trainId})" for t in matched_trains)
            clarification_questions.append(
                f"Multiple trains matched your message ({names}). Which specific train is delayed?"
            )
        else:
            known = ", ".join(f"{t.name} ({t.trainId})" for t in trains)
            clarification_questions.append(
                f"Which train is affected? Known wedding trains: {known}."
            )

    delay_minutes = _extract_delay_minutes(combined)
    revised_arrival = _extract_revised_time(combined)

    if bedrock_data:
        if delay_minutes is None and isinstance(bedrock_data.get("delay_minutes"), int):
            delay_minutes = bedrock_data["delay_minutes"]
        if revised_arrival is None and isinstance(bedrock_data.get("revised_arrival"), str):
            revised_arrival = bedrock_data["revised_arrival"]

    # Derive missing half when train is known
    if train is not None:
        if delay_minutes is not None and revised_arrival is None:
            revised_arrival = add_minutes_hhmm(train.scheduledArrival, delay_minutes)
        elif revised_arrival is not None and delay_minutes is None:
            diff = parse_hhmm(revised_arrival) - parse_hhmm(train.scheduledArrival)
            delay_minutes = max(0, diff)

    if delay_minutes is None and revised_arrival is None:
        clarification_questions.append(
            "What is the estimated delay duration (e.g., '2 hours 30 minutes') or revised arrival time (e.g., '11:00')?"
        )

    # Identify explicitly mentioned guests
    lower_combined = combined.lower()
    mentioned_guests = [
        g.name for g in guests if g.name.lower() in lower_combined or g.name.split()[0].lower() in lower_combined
    ]

    location = _extract_location(combined, train)

    return ExtractedDisruption(
        raw_message=combined,
        train_id=train.trainId if train else None,
        train_name=train.name if train else None,
        delay_minutes=delay_minutes,
        revised_arrival=revised_arrival,
        location=location,
        mentioned_guests=mentioned_guests,
        needs_clarification=len(clarification_questions) > 0,
        clarification_questions=clarification_questions,
        extraction_source=source,
    )
