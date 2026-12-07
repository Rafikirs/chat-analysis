"""Splits the thread into reading periods, preferably at silences and month boundaries."""
from __future__ import annotations

from .model import Message, estimate_tokens, render


def split(messages: list[Message], tok_min: int = 30000, tok_max: int = 90000) -> list[tuple[int, int]]:
    """Returns [start, end) index ranges into the message list."""
    sizes = [estimate_tokens(render(m)) + 3 for m in messages]
    periods, start, total = [], 0, 0
    for i, m in enumerate(messages):
        if i > start:
            gap_days = (m.timestamp - messages[i - 1].timestamp).total_seconds() / 86400
            new_month = m.timestamp.month != messages[i - 1].timestamp.month
            if total >= tok_max or (total >= tok_min and (gap_days >= 3 or new_month)):
                periods.append((start, i))
                start, total = i, 0
        total += sizes[i]
    periods.append((start, len(messages)))
    # a tiny last period is merged into the previous one
    if len(periods) > 1 and sum(sizes[periods[-1][0]:]) < tok_min / 4:
        a, _ = periods[-2]
        periods[-2:] = [(a, len(messages))]
    return periods
