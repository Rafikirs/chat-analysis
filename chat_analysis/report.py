"""Assembles the final report and checks every quote against the conversation."""
from __future__ import annotations

import re
from datetime import datetime

from .i18n import labels
from .llm import CostTracker
from .model import Message

QUOTE = re.compile(r"[«“]\s*([^»”]{4,}?)\s*[»”]")


def _norm(s: str) -> str:
    s = s.lower().replace("’", "'").replace("œ", "oe").replace("æ", "ae")
    return " ".join(re.sub(r"[^\w']+", " ", s).split())


def corpus(messages: list[Message]) -> str:
    return "\n".join(
        _norm(" ".join([m.text or "", (m.media or {}).get("transcript", ""), (m.media or {}).get("description", "")]))
        for m in messages)


def check_quotes(text: str, corpus_: str) -> tuple[str, list[str], int]:
    """Marks each quote not found in the conversation with ⚠. Returns (text, missing quotes, number checked)."""
    missing, checked, positions = [], 0, []
    for m in QUOTE.finditer(text):
        pieces = [p for p in re.split(r"…|\.\.\.|\[…\]|\(…\)", m.group(1)) if len(_norm(p)) >= 6]
        if not pieces:
            continue
        checked += 1
        if not all(_norm(p) in corpus_ for p in pieces):
            missing.append(m.group(1))
            positions.append(m.end())
    for pos in reversed(positions):
        text = text[:pos] + " ⚠" + text[pos:]
    return text, missing, checked


def restore_names(text: str, pseudonyms: dict[str, str]) -> str:
    """pseudonyms: real name -> pseudonym. Puts the real names back into the final text."""
    for real, fake in sorted(pseudonyms.items(), key=lambda x: -len(x[1])):
        text = re.sub(r"\b" + re.escape(fake) + r"\b", real, text)
    return text


def blind_spots(messages: list[Message], lang: str, limits: dict | None = None) -> str:
    L = labels(lang)
    missing = sum(m.kind == "media_missing" for m in messages)
    deleted = sum(m.kind == "deleted" for m in messages)
    parts = [L["limit_base"]]
    if missing:
        parts.append(L["limit_missing"].format(n=missing))
    if deleted:
        parts.append(L["limit_deleted"].format(n=deleted))
    lim = limits or {}
    if lim.get("messages_total", 0) >= 39000 or (not lim and len(messages) >= 39000):
        parts.append(L["limit_cap"])
    if lim.get("messages_kept", 0) < lim.get("messages_total", 0):
        parts.append(L["limit_messages"].format(kept=lim["messages_kept"], total=lim["messages_total"],
                                                start=lim.get("start", "?"), end=lim.get("end", "?")))
    if lim and lim.get("media_analysed", 0) < lim.get("media_total", 0) - lim.get("videos_skipped", 0):
        parts.append(L["limit_media"].format(analysed=lim["media_analysed"], total=lim["media_total"]))
    if lim.get("videos_skipped"):
        parts.append(L["limit_videos"].format(n=lim["videos_skipped"]))
    return " ".join(parts)


def cost_table(costs: CostTracker) -> str:
    """Terminal-only summary of the real cost (not part of the report)."""
    rows = ["| Step | Calls | Tokens read | of which audio | Tokens written | Cost |", "| --- | --- | --- | --- | --- | --- |"]
    for step, s in costs.steps.items():
        rows.append(f"| {step} | {int(s['calls'])} | {int(s['input_tokens'] + s['audio_tokens']):,} | "
                    f"{int(s['audio_tokens']):,} | {int(s['output_tokens']):,} | {s['cost_usd']:.3f} $ |".replace(",", " "))
    rows.append(f"| **Total** | | | | | **{costs.total():.2f} $** |")
    if costs.unpriced_models:
        rows.append("\nNo price in config.toml for: " + ", ".join(sorted(costs.unpriced_models)) + " (counted as $0).")
    return "\n".join(rows)


def assemble(outline: dict, sections: list[str], stats_text: str, messages: list[Message],
             stats: dict, limits: str, models: dict, pseudonyms: dict[str, str], lang: str) -> tuple[str, dict]:
    L = labels(lang)
    body = "\n\n".join(sections)
    title = outline.get("report_title", L["default_title"])
    if pseudonyms:
        body, title = restore_names(body, pseudonyms), restore_names(title, pseudonyms)
    body, missing, checked = check_quotes(body, corpus(messages))

    header = [
        f"# {title}", "",
        L["header"].format(start=stats["start"], end=stats["end"], messages=stats["messages"],
                           participants=", ".join(a for a in stats["participants"] if a)),
        L["generated"].format(date=datetime.now().strftime("%d/%m/%Y %H:%M"), reading=models["reading"], writing=models["writing"]),
        "", L["limits"].format(text=limits), "",
    ]
    appendix = ["", "---", "", L["annex_numbers"], "", stats_text, "", L["annex_quotes"], "",
                L["quotes_summary"].format(checked=checked, missing=len(missing))]
    appendix += [f"- {L['quote_open']} {q} {L['quote_close']}" for q in missing]
    appendix += [""]
    text = "\n".join(header) + "\n" + body + "\n" + "\n".join(appendix)
    return text, {"quotes_checked": checked, "quotes_missing": len(missing)}


def to_html(markdown_text: str, title: str, lang: str) -> str | None:
    try:
        import markdown
    except ImportError:
        return None
    body = markdown.markdown(markdown_text, extensions=["tables"])
    return f"""<!doctype html><html lang="{lang}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{title}</title>
<style>
body{{font:17px/1.6 Georgia,serif;max-width:760px;margin:40px auto;padding:0 16px;color:#222;background:#fdfcf9}}
h1{{font-size:1.9em;line-height:1.2}} h2{{margin-top:2em;border-bottom:1px solid #ddd;padding-bottom:.2em}}
blockquote{{border-left:3px solid #c9a227;margin:1em 0;padding:.2em 1em;color:#555;background:#f7f3e8}}
table{{border-collapse:collapse;font:14px/1.4 system-ui,sans-serif;margin:1em 0;display:block;overflow-x:auto}}
td,th{{border:1px solid #ddd;padding:4px 8px}} th{{background:#f1efe9}}
@media (prefers-color-scheme:dark){{body{{background:#1c1c1c;color:#ddd}}th{{background:#2a2a2a}}blockquote{{background:#262420;color:#bbb}}}}
</style></head><body>{body}</body></html>"""
