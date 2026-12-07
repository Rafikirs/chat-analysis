"""Numbers computed by code (free and exact): volumes, restarts, reply times, rhythm."""
from __future__ import annotations

import re

import pandas as pd

from .i18n import labels
from .model import Message

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def frame(messages: list[Message]) -> pd.DataFrame:
    df = pd.DataFrame([{
        "id": m.id, "t": m.timestamp, "author": m.author, "kind": m.kind,
        "words": len(re.findall(r"\w+", m.text or "")) + len(re.findall(r"\w+", (m.media or {}).get("transcript", ""))),
        "question": "?" in (m.text or "") or "?" in (m.media or {}).get("transcript", ""),
        "duration_s": (m.media or {}).get("duration_s") or 0,
        "edited": m.edited,
    } for m in messages if m.kind != "system"])
    if df.empty:
        return df
    return df.sort_values(["t", "id"]).reset_index(drop=True)


def _sessions(df: pd.DataFrame, gap_hours: float) -> pd.DataFrame:
    df = df.copy()
    gap = df["t"].diff()
    df["new_session"] = gap.isna() | (gap > pd.Timedelta(hours=gap_hours))
    df["session"] = df["new_session"].cumsum()
    return df


def _replies(df: pd.DataFrame) -> pd.DataFrame:
    """A reply = first message from someone after a message from someone else, within the same session."""
    prev = df.shift(1)
    rep = df[(df["author"] != prev["author"]) & (df["session"] == prev["session"])].copy()
    rep["delay_min"] = (rep["t"] - prev.loc[rep.index, "t"]).dt.total_seconds() / 60
    rep["to"] = prev.loc[rep.index, "author"]
    return rep


def compute(messages: list[Message], session_gap_hours: float = 6, detailed: bool = True) -> dict:
    df = frame(messages)
    if df.empty:
        return {"empty": True}
    df = _sessions(df, session_gap_hours)
    rep = _replies(df)
    authors = df["author"].value_counts().index.tolist()
    starts = df[df["new_session"]]
    ends = df.groupby("session").tail(1)

    per_author = {}
    for a in authors:
        d = df[df["author"] == a]
        r = rep[rep["author"] == a]
        per_author[a] = {
            "messages": int(len(d)),
            "message_share_pct": round(100 * len(d) / len(df), 1),
            "words": int(d["words"].sum()),
            "words_per_message": round(d["words"].mean(), 1),
            "voice_notes": int((d["kind"] == "voice").sum()),
            "voice_minutes": round(d.loc[d["kind"] == "voice", "duration_s"].sum() / 60, 1),
            "photos": int((d["kind"] == "photo").sum()),
            "videos": int((d["kind"] == "video").sum()),
            "stickers": int((d["kind"] == "sticker").sum()),
            "deleted": int((d["kind"] == "deleted").sum()),
            "edited": int(d["edited"].sum()),
            "questions": int(d["question"].sum()),
            "restarts_after_silence": int((starts["author"] == a).sum()),
            "restart_share_pct": round(100 * (starts["author"] == a).mean(), 1),
            "last_word_pct": round(100 * (ends["author"] == a).mean(), 1),
            "median_reply_min": round(r["delay_min"].median(), 1) if len(r) else None,
            "mean_reply_min": round(r["delay_min"].mean(), 1) if len(r) else None,
            "night_pct": round(100 * d["t"].dt.hour.lt(6).mean(), 1),
        }

    res = {
        "start": df["t"].min().strftime("%Y-%m-%d"),
        "end": df["t"].max().strftime("%Y-%m-%d"),
        "messages": int(len(df)),
        "active_days": int(df["t"].dt.date.nunique()),
        "sessions": int(df["session"].nunique()),
        "participants": authors,
        "per_author": per_author,
    }
    if not detailed:
        return res

    df["month"] = df["t"].dt.strftime("%Y-%m")
    res["messages_per_month"] = df.pivot_table(index="month", columns="author", values="id", aggfunc="count", fill_value=0).to_dict(orient="index")
    rep["month"] = rep["t"].dt.strftime("%Y-%m")
    res["median_reply_per_month"] = (
        rep.pivot_table(index="month", columns="author", values="delay_min", aggfunc="median").round(1)
        .astype(object).where(lambda x: x.notna(), None).to_dict(orient="index")
    )
    res["mean_reply_per_month"] = (
        rep.pivot_table(index="month", columns="author", values="delay_min", aggfunc="mean").round(1)
        .astype(object).where(lambda x: x.notna(), None).to_dict(orient="index")
    )
    res["who_replies_to_whom"] = rep.groupby(["author", "to"]).size().unstack(fill_value=0).to_dict(orient="index")
    res["messages_per_hour"] = df["t"].dt.hour.value_counts().sort_index().to_dict()
    res["messages_per_weekday"] = {WEEKDAYS[k]: int(v) for k, v in df["t"].dt.dayofweek.value_counts().sort_index().items()}
    gaps = df["t"].diff()
    res["longest_silences"] = [
        {"from": df.loc[i - 1, "t"].strftime("%Y-%m-%d"), "to": df.loc[i, "t"].strftime("%Y-%m-%d"),
         "days": round(v.total_seconds() / 86400, 1), "broken_by": df.loc[i, "author"]}
        for i, v in gaps.nlargest(5).items() if pd.notna(v)
    ]
    return res


def to_text(m: dict, lang: str = "fr", short: bool = False) -> str:
    """Readable rendering of the numbers, for the model and for the report appendix."""
    L = labels(lang)
    if m.get("empty"):
        return "(no messages)"
    out = [L["stats_intro"].format(start=m["start"], end=m["end"], messages=m["messages"],
                                   days=m["active_days"], sessions=m["sessions"])]
    cols = list(L["cols"].items())
    if short:
        cols = cols[:3] + cols[7:11]
    out.append(f"\n| {L['col_participant']} | " + " | ".join(c[1] for c in cols) + " |")
    out.append("| --- " * (len(cols) + 1) + "|")
    for a, v in m["per_author"].items():
        out.append(f"| {a} | " + " | ".join("—" if v[c[0]] is None else str(v[c[0]]) for c in cols) + " |")
    if short:
        return "\n".join(out)

    if m.get("longest_silences"):
        out.append("\n" + L["silences"] + " ; ".join(
            L["silence_item"].format(days=s["days"], start=s["from"], end=s["to"], by=s["broken_by"])
            for s in m["longest_silences"]))
    authors = m["participants"][:8]
    for key, title in (("messages_per_month", "per_month"), ("median_reply_per_month", "reply_per_month"),
                       ("mean_reply_per_month", "mean_reply_per_month")):
        if m.get(key):
            out.append(f"\n{L[title]}\n\n| {L['month']} | " + " | ".join(authors) + " |")
            out.append("| --- " * (len(authors) + 1) + "|")
            for month, v in m[key].items():
                out.append(f"| {month} | " + " | ".join("—" if v.get(a) is None else str(v.get(a)) for a in authors) + " |")
    if m.get("who_replies_to_whom") and len(m["participants"]) > 2:
        out.append("\n" + L["who_replies"])
        for a, v in m["who_replies_to_whom"].items():
            out.append(f"- {a} → " + ", ".join(f"{b}: {n}" for b, n in sorted(v.items(), key=lambda x: -x[1]) if n))
    return "\n".join(out)
