"""Common format: one message, whatever the source platform."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

# Possible message kinds
KINDS = (
    "text", "photo", "voice", "video", "sticker", "document", "contact",
    "media_missing", "deleted", "system",
)


@dataclass
class Message:
    id: int                        # position in the thread (used as a reference)
    timestamp: datetime            # phone local time (exports carry no time zone)
    author: str                    # "" for system messages
    kind: str = "text"
    text: str = ""                 # message text, or caption of a media file
    file: str | None = None        # media file name inside the export
    media_available: bool = False
    edited: bool = False
    source: str = "whatsapp"
    media: dict = field(default_factory=dict)  # transcript, description, tone, duration...

    def to_dict(self) -> dict:
        d = asdict(self)
        d["timestamp"] = self.timestamp.isoformat(timespec="seconds")
        return d

    @staticmethod
    def from_dict(d: dict) -> "Message":
        d = dict(d)
        d["timestamp"] = datetime.fromisoformat(d["timestamp"])
        return Message(**d)


def save(messages: list[Message], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        for m in messages:
            f.write(json.dumps(m.to_dict(), ensure_ascii=False) + "\n")
    tmp.replace(path)


def load(path: Path) -> list[Message]:
    with path.open(encoding="utf-8") as f:
        return [Message.from_dict(json.loads(line)) for line in f if line.strip()]


def render(m: Message, names: dict[str, str] | None = None) -> str:
    """One line readable by the model: [2024-03-15 14:32] Léa: text"""
    names = names or {}
    ts = m.timestamp.strftime("%Y-%m-%d %H:%M")
    author = names.get(m.author, m.author)
    md = m.media or {}
    caption = f" {m.text}" if m.text else ""

    if md.get("skipped") and m.kind in ("voice", "photo", "video", "sticker", "document"):
        label = {"voice": "Voice note", "photo": "Photo", "video": "Video", "sticker": "Sticker", "document": "Document"}[m.kind]
        return f"[{ts}] {author}: [{label}, not analysed]{caption}"
    if m.kind == "system":
        return f"[{ts}] — [Event: {m.text}]"
    if m.kind == "deleted":
        body = "[Deleted message]"
    elif m.kind == "media_missing":
        body = f"[{m.text or 'Media'} not included in the export]"
    elif m.kind == "voice":
        dur = f" {round(md['duration_s'])} s" if md.get("duration_s") else ""
        tone = f", tone: {md['tone']}" if md.get("tone") else ""
        body = f"[Voice note{dur}{tone}] {md.get('transcript') or '(not transcribed)'}{caption}"
    elif m.kind == "photo":
        body = f"[Photo: {md.get('description') or 'not described'}]{caption}"
    elif m.kind == "video":
        dur = f" {round(md['duration_s'])} s" if md.get("duration_s") else ""
        body = f"[Video{dur}: {md.get('description') or 'not described'}]{caption}"
    elif m.kind == "sticker":
        body = f"[Sticker: {md.get('description') or 'not described'}]{caption}"
    elif m.kind == "document":
        body = f"[Document {m.file or ''}: {md.get('description') or 'not read'}]{caption}"
    elif m.kind == "contact":
        body = f"[Shared contact card]{caption}"
    else:
        body = m.text
    if m.edited:
        body += " (edited)"
    return f"[{ts}] {author}: {body}"


def estimate_tokens(text: str) -> int:
    """Rough estimate: about 4 characters per token for French text."""
    return max(1, len(text) // 4)
