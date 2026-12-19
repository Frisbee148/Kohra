from __future__ import annotations


def parse_hhmm(time_str: str) -> int:
    """Convert HH:MM (24-hour) to minutes since midnight."""
    parts = time_str.strip().split(":")
    if len(parts) != 2:
        raise ValueError(f"Invalid HH:MM time format: {time_str}")
    hours, minutes = int(parts[0]), int(parts[1])
    if not (0 <= hours <= 23 and 0 <= minutes <= 59):
        raise ValueError(f"Out of range HH:MM time: {time_str}")
    return hours * 60 + minutes


def format_hhmm(total_minutes: int) -> str:
    """Convert minutes since midnight into HH:MM (24-hour), clamped within day."""
    clamped = total_minutes % (24 * 60)
    hours, minutes = divmod(clamped, 60)
    return f"{hours:02d}:{minutes:02d}"


def add_minutes_hhmm(time_str: str, delta_minutes: int) -> str:
    return format_hhmm(parse_hhmm(time_str) + delta_minutes)


def is_within_window(time_str: str, start_str: str, end_str: str) -> bool:
    try:
        t = parse_hhmm(time_str)
        start = parse_hhmm(start_str)
        end = parse_hhmm(end_str)
        return start <= t <= end
    except ValueError:
        return False
