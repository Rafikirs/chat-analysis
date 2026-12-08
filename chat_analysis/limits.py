"""Limits that keep the cost of an analysis under control.

1. Only the most recent `max_messages` messages are analysed.
2. Videos are not analysed (unless `analyse_videos` is true).
3. Only the most recent media are analysed: the first step of `media_steps` (e.g. 1000).
4. If the estimate is above `max_cost_usd`, the number of analysed media goes down step by step
   (1000, 500, 250, 0), keeping the most recent ones. If it is still above, the analysis is refused.

Media that are not analysed stay in the conversation as "[Photo: not analysed]" so the model knows they were sent.
"""
from __future__ import annotations

from . import estimate, metrics, periods
from .model import Message

ANALYSED = ("photo", "sticker", "voice", "video", "document")


def _is_media(m: Message) -> bool:
    return bool(m.file and m.media_available and m.kind in ANALYSED)


def trim(messages: list[Message], conf: dict) -> tuple[list[Message], dict]:
    """Free, before any media is extracted: keeps the last messages, sets videos and older media aside."""
    lim = conf["limits"]
    total = len(messages)
    if lim["max_messages"] and total > lim["max_messages"]:
        messages = messages[-lim["max_messages"]:]
    first_step = max(lim["media_steps"]) if lim["media_steps"] else None
    kept = 0
    for m in reversed(messages):  # most recent first
        if not _is_media(m):
            continue
        if m.kind == "video" and not lim["analyse_videos"]:
            m.media["skipped"] = "video"
        elif first_step is not None and kept >= first_step:
            m.media["skipped"] = "limit"
        else:
            kept += 1
    return messages, {"messages_total": total, "messages_kept": len(messages)}


def fit_budget(messages: list[Message], conf: dict, with_media: bool = True) -> tuple[str, float, dict]:
    """Free: lowers the number of analysed media step by step until the estimate is under the cap.

    Returns (estimate table, estimated cost, info). info["refused"] is true when even the last step is too expensive.
    """
    lim, an = conf["limits"], conf["analysis"]
    cap = lim["max_cost_usd"] or 0
    candidates = []
    for m in reversed(messages):  # most recent first
        if _is_media(m) and m.media.get("skipped") in (None, "budget"):
            m.media.pop("skipped", None)
            candidates.append(m)
    stats = metrics.compute(messages, an["session_gap_hours"])
    n_periods = len(periods.split(messages, an["period_tokens_min"], an["period_tokens_max"]))
    n_portraits = min(len(stats["participants"]), an["max_portraits"])

    steps = sorted({s for s in lim["media_steps"] if s < len(candidates)} | {len(candidates)}, reverse=True)
    if not with_media:
        steps = [0]
    for step in steps:
        for i, m in enumerate(candidates):
            if i < step:
                m.media.pop("skipped", None)
            else:
                m.media["skipped"] = "budget"
        table, cost = estimate.estimate(messages, n_periods, n_portraits, conf, with_media)
        if not cap or cost <= cap:
            break
    media_total = sum(_is_media(m) for m in messages)
    analysed = sum(_is_media(m) and not m.media.get("skipped") for m in messages)
    info = {"media_total": media_total, "media_analysed": analysed if with_media else 0,
            "videos_skipped": sum(m.media.get("skipped") == "video" for m in messages),
            "estimated_cost": round(cost, 2), "max_cost": cap, "refused": bool(cap and cost > cap),
            "start": stats["start"], "end": stats["end"]}
    return table, cost, info
