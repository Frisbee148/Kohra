from kohra_agent.extractor import extract_disruption_facts


def test_extracts_valid_fog_delay_message(sample_snapshot):
    msg = "Dense fog around Agra: Bhopal Shatabdi Express (TR-12002) is delayed by 2 hours 30 minutes arriving at NDLS."
    extracted = extract_disruption_facts(msg, sample_snapshot.trains, sample_snapshot.guests)

    assert extracted.needs_clarification is False
    assert extracted.train_id == "TR-12002"
    assert extracted.delay_minutes == 150
    assert extracted.revised_arrival == "11:00"
    assert extracted.location == "NDLS"


def test_triggers_clarification_when_train_is_ambiguous_or_missing(sample_snapshot):
    msg = "Fog is really bad, the morning train is delayed by 2 hours."
    extracted = extract_disruption_facts(msg, sample_snapshot.trains, sample_snapshot.guests)

    assert extracted.needs_clarification is True
    assert len(extracted.clarification_questions) >= 1
    assert any("train" in q.lower() for q in extracted.clarification_questions)


def test_triggers_clarification_when_delay_or_revised_time_missing(sample_snapshot):
    msg = "Howrah Rajdhani Express is running late due to winter fog."
    extracted = extract_disruption_facts(msg, sample_snapshot.trains, sample_snapshot.guests)

    assert extracted.train_id == "TR-12302"
    assert extracted.needs_clarification is True
    assert any("delay" in q.lower() or "arrival" in q.lower() for q in extracted.clarification_questions)


def test_clarification_followup_resolves_previously_missing_fields(sample_snapshot):
    initial = "Howrah Rajdhani Express is delayed due to fog."
    followup = "It is delayed by 90 minutes, arriving at 11:30."
    extracted = extract_disruption_facts(
        initial,
        sample_snapshot.trains,
        sample_snapshot.guests,
        clarification_reply=followup,
    )
    assert extracted.needs_clarification is False
    assert extracted.train_id == "TR-12302"
    assert extracted.delay_minutes == 90
    assert extracted.revised_arrival == "11:30"
