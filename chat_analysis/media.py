"""Turns each media file into text (transcript, description) once, with a cache."""
from __future__ import annotations

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from . import prompts
from .model import Message, render

MIME = {
    "jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "webp": "image/webp",
    "heic": "image/heic", "gif": "image/gif",
    "opus": "audio/ogg", "ogg": "audio/ogg", "m4a": "audio/aac", "aac": "audio/aac",
    "mp3": "audio/mp3", "wav": "audio/wav", "amr": "audio/amr",
    "mp4": "video/mp4", "mov": "video/quicktime", "3gp": "video/3gpp", "webm": "video/webm", "mkv": "video/x-matroska",
    "pdf": "application/pdf", "txt": "text/plain", "csv": "text/csv",
}
PROMPT_VERSION = "1"  # bump when the media prompts change (invalidates the cache)
HANDLED = ("photo", "sticker", "voice", "video", "document")


def duration(path: Path) -> float | None:
    try:
        import mutagen
        f = mutagen.File(path)
        return round(f.info.length, 1) if f and f.info else None
    except Exception:  # noqa: BLE001
        return None


def _context(messages: list[Message], i: int, names: dict) -> str:
    around = messages[max(0, i - 5): i] + messages[i + 1: i + 6]
    return "\n".join(render(m, names) for m in around if m.kind in ("text", "voice", "photo"))


def _prompt(m: Message, ctx: str) -> str | None:
    return {
        "photo": prompts.MEDIA_PHOTO.format(context=ctx),
        "sticker": prompts.MEDIA_STICKER.format(),
        "voice": prompts.MEDIA_VOICE.format(context=ctx),
        "video": prompts.MEDIA_VIDEO.format(context=ctx),
        "document": prompts.MEDIA_DOCUMENT.format(),
    }.get(m.kind)


def _clean_raw(text: str) -> str:
    """Best-effort text from a malformed JSON answer."""
    import re
    parts = re.findall(r'"(?:transcript|description)"\s*:\s*"(.*?)"\s*(?:,\s*"tone"|\}|$)', text, re.S)
    return (parts[0] if parts else text).replace('\\"', '"').strip()[:3000]


def _pending(m: Message) -> bool:
    done = m.media.get("description") or m.media.get("transcript")
    if m.media.get("skipped"):  # set aside by the cost limits (see limits.py)
        return False
    return bool(m.file and m.media_available and m.kind in HANDLED and (not done or m.media.get("failed")))


def process_media(messages: list[Message], llm, work_dir: Path, workers: int = 4, names: dict | None = None) -> dict:
    media_dir, cache_dir = work_dir / "media", work_dir / "media_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    todo = [(i, m) for i, m in enumerate(messages) if _pending(m)]
    summary = {"todo": len(todo), "done": 0, "cached": 0, "failures": []}
    if not todo:
        return summary

    def one(i: int, m: Message):
        path = media_dir / Path(m.file).name  # extracted during import
        ext = path.suffix.lower().lstrip(".")
        mime = MIME.get(ext)
        info = {k: v for k, v in m.media.items() if k == "duration_s"}
        if not mime or (m.kind == "document" and ext not in ("pdf", "txt", "csv")):
            return i, {**info, "description": f"{ext} file not analysed"}, False
        cache = cache_dir / (hashlib.sha1(path.read_bytes()).hexdigest() + PROMPT_VERSION + ".json")
        if cache.exists():
            try:
                return i, {**info, **json.loads(cache.read_text(encoding="utf-8"))}, True
            except json.JSONDecodeError:
                pass  # incomplete cache file: redo it
        answer = llm.generate_json("media", "media", [llm.file_part(path, mime), _prompt(m, _context(messages, i, names or {}))],
                                   raw_fallback=True)
        if isinstance(answer, list):
            answer = answer[0] if answer else {}
        if "_raw" in answer:  # malformed JSON twice: keep the model's text rather than losing a paid answer
            answer = {"transcript" if m.kind == "voice" else "description": _clean_raw(answer["_raw"])}
        result = {k: v for k, v in answer.items() if k in ("description", "transcript", "tone")}
        tmp = cache.with_suffix(f".{i}.tmp")
        tmp.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
        tmp.replace(cache)  # atomic write: an identical file processed in parallel never reads a half-written cache
        return i, {**info, **result}, False

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(one, i, m): m for i, m in todo}
        for n, fut in enumerate(as_completed(futures), 1):
            m = futures[fut]
            try:
                i, result, from_cache = fut.result()
                messages[i].media = result
                summary["cached" if from_cache else "done"] += 1
            except Exception as e:  # noqa: BLE001
                summary["failures"].append(f"{m.file}: {e}")
                m.media = {**m.media, "description": "(analysis failed)", "failed": True}
            if n % 25 == 0 or n == len(todo):
                print(f"  media: {n}/{len(todo)}", flush=True)
    return summary
