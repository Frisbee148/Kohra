from __future__ import annotations

import json
import logging
import os
import re
from typing import Optional

from kohra_agent.models import ExtractedDisruption, Guest, Train
from kohra_agent.observability import log_event
from kohra_agent.time_utils import add_minutes_hhmm, format_hhmm, parse_hhmm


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


_WHOLE_TRAIN = re.compile(r"\b(?:whole|entire|full) train\b|\b(?:all|every) (?:guests?|passengers?)\b|\beveryone\b")
_GUEST_VERB = (
    r"miss(?:ed|es|ing)?|delayed|late|stuck|stranded|arriv(?:e|es|ing)|reach(?:es|ing)?|coming|"
    r"boarded|took|taking|switched|rebooked|travell?ing|will"
)


def _mentioned_guests(text: str, guests: list[Guest]) -> tuple[list[Guest], list[str]]:
    """
    Returns the guests a message refers to and the exact phrases that named them.
    "Rajesh Sharma's family" and "the Sharma family" expand to the whole travel group.
    """
    lower = text.lower()
    found: dict[str, Guest] = {}
    phrases: list[str] = []

    def add(members: list[Guest], phrase: str) -> None:
        phrases.append(phrase)
        found.update({m.guestId: m for m in members})

    for guest in guests:
        full, first, last = guest.name.lower(), guest.name.lower().split()[0], guest.name.lower().split()[-1]
        group = [g for g in guests if g.groupId == guest.groupId]
        for name in (full, first):
            match = re.search(rf"\b{re.escape(name)}\b(\s*(?:'s|’s)?\s+(?:and\s+)?(?:his\s+|her\s+|their\s+)?family\b)?", lower)
            if match:
                add(group if match.group(1) else [guest], match.group(0))
                break
        family = re.search(rf"\b(?:the\s+)?{re.escape(last)}(?:s|\s+family)\b", lower)
        if family:
            add(group, family.group(0))
    return list(found.values()), phrases


def _with_guardians(selected: list[Guest], guests: list[Guest]) -> list[Guest]:
    """A child always travels with their guardian, so naming one brings in the other."""
    ids = {g.guestId for g in selected}
    for guest in guests:
        if guest.child and guest.guardianId and (guest.guestId in ids or guest.guardianId in ids):
            ids |= {guest.guestId, guest.guardianId}
    return [g for g in guests if g.guestId in ids]


def _guest_scope(text: str, phrases: list[str], trains: list[Train]) -> Optional[str]:
    """TRAIN, GUESTS, or None when the message supports both readings."""
    lower = text.lower()
    if _WHOLE_TRAIN.search(lower):
        return "TRAIN"
    if not phrases:
        return "TRAIN"
    names = "|".join(re.escape(p) for p in sorted(set(phrases), key=len, reverse=True))
    if re.search(rf"\b(?:only|just)\s+(?:{names})", lower) or re.search(rf"(?:{names})\s+only\b", lower):
        return "GUESTS"
    guest_is_subject = re.search(rf"(?:{names})[^.;!?]{{0,60}}?\b(?:{_GUEST_VERB})\b", lower) is not None

    train_words = {w for t in trains for w in re.findall(r"[a-z]{4,}", t.name.lower())} | {"train"}
    train_names = "|".join(sorted(map(re.escape, train_words), key=len, reverse=True))
    train_is_late = re.search(
        rf"\b(?:{train_names})\b(?:\s*\([^)]*\))?\s*(?:(?:is|was|has been|will be|now|running|badly)\s+)*"
        r"(?:delayed|late|arriving)\b",
        lower,
    ) is not None
    if guest_is_subject and train_is_late:
        return None
    return "GUESTS" if guest_is_subject else "TRAIN"


def _try_bedrock_nova_extraction(
    combined_text: str, trains: list[Train], llm_provider: Optional[str] = None
) -> Optional[dict]:
    """
    Optional Amazon Bedrock (Nova) extraction when LLM_PROVIDER=bedrock is enabled
    and AWS credentials are present. Falls back safely on any error.
    """
    if (llm_provider or os.getenv("LLM_PROVIDER", "local")).lower() != "bedrock":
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
    except Exception as exc:
        log_event("BEDROCK_EXTRACTION_FALLBACK", logging.WARNING, errorType=type(exc).__name__)
        return None


def extract_disruption_facts(
    message: str,
    trains: list[Train],
    guests: list[Guest],
    clarification_reply: Optional[str] = None,
    llm_provider: Optional[str] = None,
) -> ExtractedDisruption:
    """
    Natural-language disruption extractor (FR-03).
    Extracts train, guest mentions, delay duration, revised arrival, and location.
    Requests clarification whenever critical fields are missing or ambiguous.
    """
    combined = f"{message.strip()} {clarification_reply.strip()}".strip() if clarification_reply else message.strip()
    source = "deterministic-local"

    bedrock_data = _try_bedrock_nova_extraction(combined, trains, llm_provider)
    matched_trains = _match_trains(combined, trains)

    train: Optional[Train] = None
    clarification_questions: list[str] = []

    if bedrock_data and bedrock_data.get("train_id"):
        by_id = {t.trainId: t for t in trains}
        if bedrock_data["train_id"] in by_id:
            train = by_id[bedrock_data["train_id"]]
            source = "amazon-bedrock-nova"

    named_guests, phrases = _mentioned_guests(combined, guests)
    scope = _guest_scope(combined, phrases, trains)
    scoped_guests = _with_guardians(named_guests, guests) if scope == "GUESTS" else []
    if scoped_guests:
        # The guests' own booking decides the train; any other train named is just how they travel now
        home_trains = {g.trainId for g in scoped_guests}
        train = next((t for t in trains if home_trains == {t.trainId}), None)
        if train is None:
            clarification_questions.append(
                "The guests you named are booked on different trains. Please report each train's guests separately."
            )
    elif scope is None:
        names = ", ".join(g.name for g in named_guests)
        clarification_questions.append(
            f"Does this affect only {names}, or everyone on the train? (Reply 'only ...' or 'whole train'.)"
        )

    if train is None and not scoped_guests:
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
            try:
                revised_arrival = format_hhmm(parse_hhmm(bedrock_data["revised_arrival"]))
            except ValueError:
                pass  # Malformed model output: leave it unresolved so the coordinator is asked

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

    location = _extract_location(combined, train)

    return ExtractedDisruption(
        raw_message=combined,
        train_id=train.trainId if train else None,
        train_name=train.name if train else None,
        delay_minutes=delay_minutes,
        revised_arrival=revised_arrival,
        location=location,
        mentioned_guests=[g.name for g in named_guests],
        needs_clarification=len(clarification_questions) > 0,
        clarification_questions=clarification_questions,
        extraction_source=source,
        scope="GUESTS" if scoped_guests else "TRAIN",
        affected_guest_ids=[g.guestId for g in scoped_guests],
    )
