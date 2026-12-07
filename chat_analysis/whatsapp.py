"""Reads WhatsApp exports (.zip with media, bare .txt, or unzipped folder).

Supported layouts (Android and iPhone, French or English phone settings):
  Android: 15/03/2024 14:32 - Léa: texte          3/15/24, 2:32 PM - Léa: text
  iPhone:  [15/03/2024 14:32:18] Léa: texte       [3/15/24, 2:32:18 PM] Léa: text
"""
from __future__ import annotations

import re
import zipfile
from datetime import datetime
from pathlib import Path

from .model import Message

INVISIBLE = dict.fromkeys(map(ord, "‎‏‪‫‬‭‮﻿⁦⁧⁨⁩"), None)

HEADER = re.compile(
    r"""^\[?
    (?P<date>\d{1,4}[./-]\d{1,2}[./-]\d{1,4})
    (?:,\s*|\s+à\s+|\s+)
    (?P<time>\d{1,2}[:.h]\d{2}(?:[:.]\d{2})?)
    (?:\s*(?P<ampm>[AaPp]\.?\s?[Mm]\.?))?
    (?:\]\s*|\s+-\s+)
    (?P<rest>.*)$""",
    re.X,
)
AUTHOR = re.compile(r"^(?P<author>[^:\n]{1,80}?[^:\s]):\s?(?P<text>.*)$", re.S)

EXT_KIND = {
    **dict.fromkeys(["jpg", "jpeg", "png", "heic", "gif"], "photo"),
    **dict.fromkeys(["webp"], "sticker"),
    **dict.fromkeys(["opus", "ogg", "m4a", "mp3", "aac", "wav", "amr"], "voice"),
    **dict.fromkeys(["mp4", "mov", "3gp", "mkv", "webm"], "video"),
    **dict.fromkeys(["pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "txt", "zip", "csv"], "document"),
    **dict.fromkeys(["vcf"], "contact"),
}
FILENAME = re.compile(r"[\w\-.]+\.(?:" + "|".join(EXT_KIND) + r")\b", re.I)
# The patterns below match the export's own wording, in French and English.
MISSING = re.compile(
    r"^<?\s*(?:(?:m[ée]dias?|media|image|photo|vid[ée]o|video|audio|sticker|autocollant|gif|document|fichier|contact)"
    r"[\w\s]*?\s(?:omis|omise|omises|omitted|absente?s?|exclue?s?|non inclus)|<?attached:?\s*>?)\s*>?$",
    re.I,
)
DELETED = re.compile(
    r"^(?:ce message a été supprimé|vous avez supprimé ce message|this message was deleted|"
    r"you deleted this message|message supprimé|ce message a été supprimé par un admin)\.?$",
    re.I,
)
EDITED = re.compile(r"\s*<\s*(?:ce message a été modifié|this message was edited|message modifié|modifié|edited)\s*>\s*$", re.I)
ATTACHED_MARK = re.compile(r"\((?:fichier joint|file attached)\)|<(?:attached|pi[eè]ce jointe|joint)", re.I)


class Source:
    """Uniform access to an export's content: zip, folder, or bare .txt."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self._zip = None
        if not self.path.exists():
            raise FileNotFoundError(
                f"Export not found: {self.path.resolve()}\n"
                "Check the name and the folder you are in (the path is relative to the current folder), "
                "and put the whole path in quotes if it contains spaces.")
        if self.path.suffix.lower() == ".zip":
            self._zip = zipfile.ZipFile(self.path)
            self.names = {Path(n).name: n for n in self._zip.namelist() if not n.endswith("/")}
        elif self.path.is_dir():
            self.names = {p.name: str(p) for p in self.path.rglob("*") if p.is_file()}
        else:
            self.names = {p.name: str(p) for p in self.path.parent.iterdir() if p.is_file()}

    def chat_file(self) -> str:
        if not self._zip and self.path.is_file():
            return self.path.name
        txts = [n for n in self.names if n.lower().endswith(".txt")]
        if not txts:
            raise ValueError(f"No chat .txt file found in {self.path}")
        preferred = [n for n in txts if n.startswith("_chat") or "whatsapp" in n.lower()]
        return (preferred or sorted(txts, key=lambda n: -self.size(n)))[0]

    def size(self, name: str) -> int:
        if self._zip:
            return self._zip.getinfo(self.names[name]).file_size
        return Path(self.names[name]).stat().st_size

    def read(self, name: str) -> bytes:
        if self._zip:
            return self._zip.read(self.names[name])
        return Path(self.names[name]).read_bytes()

    def extract(self, name: str, folder: Path) -> Path:
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / Path(name).name  # never a sub-path: nothing is written outside the folder
        if not target.exists():
            target.write_bytes(self.read(name))
        return target


def _date_order(dates: list[str], default: str) -> str:
    """Guesses day/month/year (dmy) or month/day/year (mdy)."""
    for d in dates:
        a, b, _ = re.split(r"[./-]", d)
        if len(a) == 4:
            return "ymd"
        if int(a) > 12:
            return "dmy"
        if int(b) > 12:
            return "mdy"
    return default


def _timestamp(date: str, time: str, ampm: str | None, order: str) -> datetime:
    a, b, c = (int(x) for x in re.split(r"[./-]", date))
    if order == "ymd" or a > 999:
        year, month, day = a, b, c
    elif order == "mdy":
        month, day, year = a, b, c
    else:
        day, month, year = a, b, c
    if year < 100:
        year += 2000
    parts = [int(x) for x in re.split(r"[:.h]", time)]
    h, mi, s = (parts + [0])[:3]
    if ampm:
        p = ampm.lower().replace(".", "").replace(" ", "")
        if p == "pm" and h < 12:
            h += 12
        if p == "am" and h == 12:
            h = 0
    return datetime(year, month, day, h, mi, s)


def _file_kind(name: str) -> str:
    kind = EXT_KIND.get(name.rsplit(".", 1)[-1].lower(), "document")
    upper = name.upper()
    if "STK" in upper or "STICKER" in upper:
        return "sticker"
    if "PTT" in upper or "AUDIO" in upper:
        return "voice"
    return kind


def read_export(path: Path, default_order: str = "dmy") -> tuple[list[Message], Source]:
    source = Source(path)
    raw = source.read(source.chat_file()).decode("utf-8-sig", errors="replace")
    lines = raw.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    lines = [l.translate(INVISIBLE).replace(" ", " ").replace(" ", " ") for l in lines]

    order = _date_order([m.group("date") for l in lines if (m := HEADER.match(l))], default_order)

    entries: list[list] = []  # [timestamp, rest of line]
    for line in lines:
        m = HEADER.match(line)
        if m:
            try:
                ts = _timestamp(m.group("date"), m.group("time"), m.group("ampm"), order)
            except ValueError:
                pass
            else:
                entries.append([ts, m.group("rest")])
                continue
        if entries:  # continuation of a multi-line message
            entries[-1][1] += "\n" + line
        # lines before the first message are ignored

    available = set(source.names)
    messages: list[Message] = []
    for ts, rest in entries:
        rest = rest.rstrip("\n")
        ma = AUTHOR.match(rest)
        if not ma:
            messages.append(Message(id=0, timestamp=ts, author="", kind="system", text=rest.strip()))
            continue
        msg = Message(id=0, timestamp=ts, author=ma.group("author").strip(), text=ma.group("text").strip())

        if EDITED.search(msg.text):
            msg.edited = True
            msg.text = EDITED.sub("", msg.text).strip()

        if DELETED.match(msg.text):
            msg.kind, msg.text = "deleted", ""
        elif MISSING.match(msg.text):
            msg.kind, msg.text = "media_missing", msg.text.strip("<> ")
        else:
            name = next((f for f in FILENAME.findall(msg.text) if f in available), None)
            if name is None:  # file names containing spaces (documents)
                name = next((f for f in available if " " in f and f in msg.text), None)
            if name is None:  # file referenced but absent from the export (bare .txt)
                cited = FILENAME.findall(msg.text)
                if cited and ATTACHED_MARK.search(msg.text):
                    name = cited[0]
            if name:
                msg.file = name
                msg.media_available = name in available
                msg.kind = _file_kind(name)
                caption = re.sub(r"<[^<>]*" + re.escape(name) + r"[^<>]*>", "", msg.text)
                caption = re.sub(re.escape(name) + r"\s*(\([^)]*\))?", "", caption)
                msg.text = caption.strip()
        messages.append(msg)
    return messages, source


def merge(batches: list[list[Message]]) -> list[Message]:
    """Merges several exports of the same chat and drops duplicates."""
    seen, merged = set(), []
    for batch in batches:
        for m in batch:
            key = (m.timestamp.replace(second=0), m.author, m.kind, m.text[:200], m.file)
            if key not in seen:
                seen.add(key)
                merged.append(m)
    merged.sort(key=lambda m: m.timestamp)  # stable sort: original order kept within the same minute
    for i, m in enumerate(merged, 1):
        m.id = i
    return merged


def apply_aliases(messages: list[Message], aliases: dict[str, str]) -> None:
    for m in messages:
        if m.author in aliases:
            m.author = aliases[m.author]
