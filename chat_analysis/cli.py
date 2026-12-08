"""Entry point: python -m chat_analysis EXPORT.zip --out reports/lea"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from pathlib import Path

from . import limits, metrics, pipeline, report
from .config import load_config
from .llm import CostTracker, FakeLLM, Gemini
from .media import duration
from .model import load, save
from .whatsapp import apply_aliases, merge, read_export

STEPS = ["import", "media", "metrics", "reading", "portraits", "outline", "writing", "report"]
ROOT = Path(__file__).resolve().parent.parent


def load_env(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def import_exports(exports: list[Path], work_dir: Path, conf: dict):
    """Reads the export(s) (free), applies the message and media limits, then extracts only the media to analyse."""
    batches, sources = [], {}
    for e in exports:
        print(f"Reading {e.name}…")
        msgs, source = read_export(e, conf["analysis"]["date_order"])
        sources.update({id(m): source for m in msgs})
        batches.append(msgs)
    messages = merge(batches)
    apply_aliases(messages, conf.get("aliases", {}))
    messages, info = limits.trim(messages, conf)
    for m in messages:
        if m.file and m.media_available and not m.media.get("skipped"):
            path = sources[id(m)].extract(m.file, work_dir / "media")
            if m.kind in ("voice", "video"):
                m.media["duration_s"] = duration(path)
    if messages:  # never keep an empty import: it would be "resumed" on the next run
        save(messages, work_dir / "messages.jsonl")
        (work_dir / "limits.json").write_text(json.dumps(info), encoding="utf-8")
    return messages


def budget(messages, work_dir: Path, conf: dict, with_media: bool = True) -> tuple[str, float, dict]:
    """Fits the number of analysed media to the cost cap and records what was set aside (free)."""
    table, cost, info = limits.fit_budget(messages, conf, with_media)
    f = work_dir / "limits.json"
    previous = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    info = {"messages_total": len(messages), "messages_kept": len(messages), **previous, **info}
    f.write_text(json.dumps(info), encoding="utf-8")
    save(messages, work_dir / "messages.jsonl")
    return table, cost, info


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="chat_analysis", description="In-depth analysis of a WhatsApp conversation.")
    ap.add_argument("exports", nargs="+", type=Path, help="WhatsApp export(s): .zip, .txt or unzipped folder")
    ap.add_argument("--out", type=Path, required=True, help="folder for the report and the work files")
    ap.add_argument("--config", type=Path, default=ROOT / "config.toml")
    ap.add_argument("--estimate", action="store_true", help="estimate the cost without running anything paid")
    ap.add_argument("--until", choices=STEPS, default="report", help="stop after this step")
    ap.add_argument("--no-media", action="store_true", help="skip photos, voice notes and videos")
    ap.add_argument("--reimport", action="store_true", help="read the exports again even if already imported")
    ap.add_argument("--context", default="", help="free context for the model (who the people are, etc.)")
    ap.add_argument("--check-models", action="store_true", help="free check that the configured models exist for your key, then stop")
    ap.add_argument("--yes", action="store_true", help="do not ask for confirmation before spending")
    args = ap.parse_args(argv)

    load_env(ROOT / ".env")
    conf = load_config(args.config)
    an = conf["analysis"]
    work_dir = args.out / "work"
    work_dir.mkdir(parents=True, exist_ok=True)
    until = STEPS.index(args.until)

    # 1. Import (free)
    for e in args.exports:
        if not e.exists():
            sys.exit(f"Export not found: {e.resolve()}\nCheck the name and the folder you are in "
                     "(the path is relative to the current folder); quote it if it contains spaces.")
    messages = []
    if (work_dir / "messages.jsonl").exists() and not args.reimport:
        messages = load(work_dir / "messages.jsonl")
        if messages:
            print(f"Resuming previous import: {len(messages)} messages.")
    if not messages:  # nothing imported yet, or an empty import left by an earlier failed run
        messages = import_exports(args.exports, work_dir, conf)
    if not messages:
        (work_dir / "messages.jsonl").unlink(missing_ok=True)
        sys.exit("No message recognised. Check the file (see README, Troubleshooting).")

    real_stats = metrics.compute(messages, an["session_gap_hours"])
    kinds = Counter(m.kind for m in messages)
    print(f"\n{real_stats['messages']} messages from {real_stats['start']} to {real_stats['end']}, "
          f"participants: {', '.join(real_stats['participants'])}")
    print("Kinds: " + ", ".join(f"{k} {v}" for k, v in kinds.most_common()))

    table, total, info = budget(messages, work_dir, conf, not args.no_media)
    if info["messages_kept"] < info["messages_total"]:
        print(f"Limit: only the last {info['messages_kept']} of {info['messages_total']} messages are analysed.")
    print(f"Media analysed: {info['media_analysed']} of {info['media_total']}"
          + (f" ({info['videos_skipped']} videos not analysed)" if info["videos_skipped"] else ""))
    print("\nEstimated cost of the full analysis:\n" + table)
    if info["refused"]:
        sys.exit(f"The estimate stays above the ${info['max_cost']:.2f} cap even without media: analysis refused. "
                 "Raise max_cost_usd or lower max_messages in config.toml ([limits]).")
    if (args.estimate and not args.check_models) or until == 0:
        return

    fake = os.environ.get("CHAT_ANALYSIS_FAKE_LLM") == "1"

    costs = CostTracker(conf["prices"], work_dir / "costs.json")
    llm = (FakeLLM if fake else Gemini)(conf, costs)

    # Free preflight: fail now, before any spending, if a configured model does not exist for this key.
    problems = llm.check_models()
    if problems:
        print("\nSome configured models are not available with your key:")
        for p in problems:
            print("  -", p)
        print("Models your key can use for generateContent:")
        for name in llm.available_models():
            print("  ", name)
        sys.exit("Fix the model names in config.toml ([models]) and run again. Nothing was spent.")
    if args.check_models:
        print("All configured models are available.")
        return
    if not args.yes and not fake:
        if input(f"\nRun the analysis (about ${total:.2f})? [y/N] ").strip().lower() not in ("y", "yes", "o", "oui"):
            return

    path = pipeline.run(messages, llm, conf, args.out, context=args.context,
                        no_media=args.no_media, until=args.until)
    if path is None:
        return
    print("\nActual cost:\n" + report.cost_table(costs))
