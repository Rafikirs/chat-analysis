"""Cost estimate BEFORE running the analysis (no paid call)."""
from __future__ import annotations

from .model import Message, estimate_tokens, render

# Assumptions (orders of magnitude). Recalibrated on 2026-12-08 with the first real analysis (9,410 messages,
# 1,482 media: $1.69 real for $3.93 estimated, the gap being mostly the size of the writing dossier).
PHOTO_IN, PHOTO_OUT = 1000, 100                 # image + prompt + context / description
AUDIO_TOKENS_PER_S, VOICE_OUT_PER_MIN = 32, 250  # ~32 tokens per second of audio
VIDEO_TOKENS_PER_S, VIDEO_OUT = 300, 150
DEFAULT_VOICE_S, DEFAULT_VIDEO_S = 30, 20
THINKING = {"reading": 2000, "portraits": 1500, "outline": 3000, "writing": 3000}  # thinking tokens per call


def _cost(prices: dict, model: str, tokens_in: float, tokens_out: float, audio: float = 0, per_call: float | None = None) -> float:
    p = prices.get(model, {"input": 0, "output": 0})
    long = (per_call or tokens_in) > p.get("long_threshold", 10**12)
    p_in = p.get("input_long", p["input"]) if long else p["input"]
    p_out = p.get("output_long", p["output"]) if long else p["output"]
    return (tokens_in * p_in + audio * p.get("input_audio", p["input"]) + tokens_out * p_out) / 1e6


def estimate(messages: list[Message], n_periods: int, n_portraits: int, conf: dict, with_media: bool = True) -> tuple[str, float]:
    prices, models = conf["prices"], conf["models"]
    media = [m for m in messages if m.media_available and with_media and not (m.media or {}).get("skipped")]
    images = sum(m.kind in ("photo", "sticker", "document") for m in media)
    voices = [m for m in media if m.kind == "voice"]
    videos = [m for m in media if m.kind == "video"]
    voice_s = sum((m.media or {}).get("duration_s") or DEFAULT_VOICE_S for m in voices)
    video_s = sum((m.media or {}).get("duration_s") or DEFAULT_VIDEO_S for m in videos)

    thread = sum(estimate_tokens(render(m)) for m in messages) + images * 80 + voice_s / 60 * 200 + len(videos) * 150
    summaries = thread * 0.08
    dossier = min(thread * 0.02 + 5000, 180000)  # real dossier: ~13k tokens for ~380k tokens of chat
    n_sections = int(min(12, max(4, 4 + thread / 40000)))  # the outline adapts the number of sections to the material

    rows = [
        ("Photos, stickers, documents", _cost(prices, models["media"], images * PHOTO_IN, images * PHOTO_OUT), f"{images} files"),
        ("Voice notes", _cost(prices, models["media"], len(voices) * 300, voice_s / 60 * VOICE_OUT_PER_MIN, audio=voice_s * AUDIO_TOKENS_PER_S),
         f"{len(voices)} notes, {voice_s / 60:.0f} min"),
        ("Videos", _cost(prices, models["media"], video_s * VIDEO_TOKENS_PER_S, len(videos) * VIDEO_OUT),
         f"{len(videos)} videos, {video_s / 60:.0f} min"),
        ("Reading by period", _cost(prices, models["reading"], thread * 1.15, summaries + n_periods * THINKING["reading"]),
         f"{n_periods} periods, ~{thread / 1000:.0f}k tokens of chat"),
        ("Portraits and dynamics", _cost(prices, models["portraits"], (n_portraits + 1) * (summaries / max(n_portraits, 1) + 4000),
                                         (n_portraits + 1) * (2500 + THINKING["portraits"])), f"{n_portraits} portraits"),
        ("Outline", _cost(prices, models["outline"], dossier + 2000, 2000 + THINKING["outline"]), "1 call"),
        ("Writing", _cost(prices, models["writing"], n_sections * (dossier + 3000), n_sections * (1500 + THINKING["writing"]),
                          per_call=dossier + 3000), f"~{n_sections} sections, file ~{dossier / 1000:.0f}k tokens"),
    ]
    total = sum(c for _, c, _ in rows)
    out = ["| Step | Volume | Estimated cost |", "| --- | --- | --- |"]
    out += [f"| {name} | {vol} | ${cost:.3f} |" for name, cost, vol in rows]
    out.append(f"| **Total** | | **${total:.2f}** |")
    return "\n".join(out), total
