"""The paid part of the analysis (media to report), shared by the command line and the website."""
from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from string import ascii_uppercase
from typing import Callable

from . import metrics, passes, periods, prompts, report
from .i18n import labels
from .media import process_media
from .model import Message, save

# Paid steps, in order. "report" is the final free assembly.
STEPS = ["media", "metrics", "reading", "portraits", "outline", "writing", "report"]


def pseudonyms_for(participants: list[str], enabled: bool) -> dict[str, str]:
    """Real name -> "Person A", "Person B"… (empty when pseudonymisation is off)."""
    if not enabled:
        return {}
    letters = list(ascii_uppercase) + [str(i) for i in range(27, 500)]
    return {name: f"Person {letters[i]}" for i, name in enumerate(participants) if name}


def run(messages: list[Message], llm, conf: dict, out: Path, context: str = "",
        no_media: bool = False, until: str = "report",
        progress: Callable[[str], None] | None = None) -> Path | None:
    """Runs every step from media to the final report and returns the report path.

    Each step saves its result in out/work, so a second call resumes without paying again.
    `progress(step)` is called when a step starts; `until` stops after that step.
    """
    an = conf["analysis"]
    lang = an["report_language"]
    L = labels(lang)
    work_dir = out / "work"
    work_dir.mkdir(parents=True, exist_ok=True)
    stop = STEPS.index(until)

    def step(name: str) -> None:
        if progress:
            progress(name)

    real_stats = metrics.compute(messages, an["session_gap_hours"])
    pseudonyms = pseudonyms_for(real_stats["participants"], an["pseudonymize"])

    # Media
    step("media")
    if not no_media:
        print("\nConverting media to text…")
        summary = process_media(messages, llm, work_dir, an["media_workers"], names=pseudonyms)
        save(messages, work_dir / "messages.jsonl")
        print(f"  {summary['done']} analysed, {summary['cached']} from cache, {len(summary['failures'])} failures")
        for f in summary["failures"][:10]:
            print("   -", f)
    if stop <= 0:
        return None

    msgs = [replace(m, author=pseudonyms.get(m.author, m.author)) for m in messages]

    # Metrics
    step("metrics")
    stats = metrics.compute(msgs, an["session_gap_hours"])
    (out / "numbers.md").write_text(metrics.to_text(real_stats, lang), encoding="utf-8")
    print(f"\nNumbers written to {out / 'numbers.md'}")
    if stop <= 1:
        return None

    system = prompts.system_prompt(an["stance"], L["language_name"],
                                   " ".join(x for x in (an["user_context"], context) if x))
    print("\nAnalysis…")
    step("reading")
    ranges_file = work_dir / "periods.json"
    if ranges_file.exists():
        ranges = [tuple(x) for x in json.loads(ranges_file.read_text())]
    else:
        ranges = periods.split(msgs, an["period_tokens_min"], an["period_tokens_max"])
        ranges_file.write_text(json.dumps(ranges))
    notes = passes.reading(msgs, ranges, llm, work_dir, system, an["session_gap_hours"], lang)
    if stop <= 2:
        return None

    step("portraits")
    portraits = passes.portraits(notes, stats, llm, work_dir, system, an["max_portraits"], lang)
    dyn = passes.dynamics(notes, stats, llm, work_dir, system, lang)
    if stop <= 3:
        return None

    step("outline")
    limits_file = work_dir / "limits.json"
    limits_info = json.loads(limits_file.read_text(encoding="utf-8")) if limits_file.exists() else None
    limits = report.blind_spots(messages, lang, limits_info)
    dossier = passes.build_dossier(notes, portraits, dyn, stats, limits, lang)
    (work_dir / "dossier.txt").write_text(dossier, encoding="utf-8")
    outline = passes.outline(dossier, llm, work_dir, system, L["language_name"])
    if stop <= 4:
        return None

    step("writing")
    sections = passes.writing(dossier, outline, llm, work_dir, system, L)
    if stop <= 5:
        return None

    step("report")
    text, check = report.assemble(outline, sections, metrics.to_text(real_stats, lang),
                                  messages, real_stats, limits, conf["models"], pseudonyms, lang)
    (out / "report.md").write_text(text, encoding="utf-8")
    (out / "report_check.json").write_text(json.dumps(check), encoding="utf-8")
    html = report.to_html(text, outline.get("report_title", L["default_title"]), lang)
    path = out / "report.md"
    if html:
        path = out / "report.html"
        path.write_text(html, encoding="utf-8")
    print(f"\nReport: {path}")
    print(f"Quotes: {check['quotes_checked']} checked, {check['quotes_missing']} not found (⚠)")
    return path
