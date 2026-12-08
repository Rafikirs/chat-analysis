"""Analysis passes: reading by period, portraits, dynamics, outline, writing.

Each pass saves its result in the work folder: if the analysis stops, rerunning it resumes
where it left off without paying again for what is already done.
"""
from __future__ import annotations

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import metrics, prompts
from .model import Message, estimate_tokens, render


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _as_dict(x) -> dict:
    if isinstance(x, list):
        x = next((e for e in x if isinstance(e, dict)), {})
    return x if isinstance(x, dict) else {}


def _label(p: dict) -> str:
    return f"### Period {p.get('n')} ({p.get('start')} → {p.get('end')})"


def reading(messages: list[Message], ranges, llm, work_dir: Path, system: str, gap_hours: float, lang: str) -> list[dict]:
    notes, logbook = [], "(start of the conversation)"
    for n, (a, b) in enumerate(ranges, 1):
        path = work_dir / "reading" / f"period_{n:02d}.json"
        chunk = messages[a:b]
        if path.exists():
            note = _read(path)
        else:
            print(f"  reading: period {n}/{len(ranges)} ({len(chunk)} messages)", flush=True)
            prompt = prompts.READING.format(
                n=n, total=len(ranges), count=len(chunk),
                start=chunk[0].timestamp.strftime("%Y-%m-%d"), end=chunk[-1].timestamp.strftime("%Y-%m-%d"),
                logbook=logbook, numbers=metrics.to_text(metrics.compute(chunk, gap_hours, detailed=False), lang, short=True),
                messages="\n".join(render(m) for m in chunk),
            )
            try:
                note = _as_dict(llm.generate_json("reading", "reading", prompt, system))
            except RuntimeError as e:
                if "Empty response" not in str(e):
                    raise
                # The model refused this period: one refused period must not sink the whole analysis.
                print(f"  reading: period {n} refused by the model ({e})", flush=True)
                note = {"summary": "(This period could not be read: the model refused to process it.)"}
            note["period"] = {"n": n, "start": chunk[0].timestamp.strftime("%Y-%m-%d"),
                              "end": chunk[-1].timestamp.strftime("%Y-%m-%d"), "messages": len(chunk)}
            _write(path, note)
        logbook = note.get("logbook") or logbook
        notes.append(note)
    return notes


def portraits(notes: list[dict], stats: dict, llm, work_dir: Path, system: str, max_portraits: int, lang: str) -> list[dict]:
    names = [a for a in stats["participants"] if a][:max_portraits]

    def one(name: str) -> dict:
        path = work_dir / "portraits" / (hashlib.md5(name.encode()).hexdigest()[:10] + ".json")
        if path.exists():
            return _read(path)
        observations = []
        for note in notes:
            for part in note.get("participants", []) or []:
                if isinstance(part, dict) and str(part.get("name", "")).strip().lower() == name.lower():
                    observations.append(_label(note.get("period", {})) + "\n"
                                        + json.dumps({k: v for k, v in part.items() if k != "name"}, ensure_ascii=False))
        numbers = json.dumps(stats["per_author"].get(name, {}), ensure_ascii=False) + "\n" + metrics.to_text(stats, lang, short=True)
        print(f"  portrait: {name}", flush=True)
        prompt = prompts.PORTRAIT.format(name=name, numbers=numbers,
                                         observations="\n\n".join(observations) or "(no detailed observation)")
        result = _as_dict(llm.generate_json("portraits", "portraits", prompt, system))
        result["name"] = name
        _write(path, result)
        return result

    with ThreadPoolExecutor(max_workers=4) as pool:
        return list(pool.map(one, names))


def dynamics(notes: list[dict], stats: dict, llm, work_dir: Path, system: str, lang: str) -> dict:
    path = work_dir / "dynamics.json"
    if path.exists():
        return _read(path)
    observations = [_label(n.get("period", {})) + "\n"
                    + json.dumps({"dynamics": n.get("dynamics", []), "changes": n.get("changes", "")}, ensure_ascii=False)
                    for n in notes]
    print("  dynamics", flush=True)
    result = _as_dict(llm.generate_json("dynamics", "portraits",
                                        prompts.DYNAMICS.format(numbers=metrics.to_text(stats, lang),
                                                                observations="\n\n".join(observations)), system))
    _write(path, result)
    return result


def _behaviours(note: dict) -> list[str]:
    lines = []
    for part in note.get("participants", []) or []:
        if not isinstance(part, dict):
            continue
        for b in part.get("behaviours", []) or []:
            if not isinstance(b, dict):
                continue
            quotes = " ; ".join(f"« {q.get('text', '')} » ({q.get('author') or part.get('name')}, {q.get('date', '')})"
                                for q in (b.get("quotes") or []) if isinstance(q, dict))
            lines.append(f"- {part.get('name')} [{b.get('nature', '')} / {b.get('category', '')}] {b.get('description', '')} {quotes}")
    return lines


def build_dossier(notes, portraits_, dyn, stats, blind_spots: str, lang: str, token_limit: int = 180000) -> str:
    def build(with_details: bool) -> str:
        p = ["ANALYSIS FILE", "", "== KEY NUMBERS (computed by code, reliable) ==", metrics.to_text(stats, lang), "",
             "== WHAT THE ANALYSIS CANNOT SEE ==", blind_spots, "", "== PERIOD BY PERIOD =="]
        for note in notes:
            per = note.get("period", {})
            p.append(f"\n### Period {per.get('n')}: {per.get('start')} → {per.get('end')} ({per.get('messages')} messages)")
            p.append(f"Climate: {note.get('climate', '')}")
            p.append(f"Summary: {note.get('summary', '')}")
            events = [e for e in note.get("key_events") or [] if isinstance(e, dict)]
            if events:
                p.append("Events: " + " ; ".join(f"{e.get('date')} {e.get('description')}" for e in events))
            if note.get("changes"):
                p.append(f"Changes: {note['changes']}")
            if with_details:
                p.extend(_behaviours(note))
        p += ["", "== PORTRAITS ==", *(json.dumps(x, ensure_ascii=False) for x in portraits_),
              "", "== RELATIONSHIPS AND DYNAMICS ==", json.dumps(dyn, ensure_ascii=False)]
        return "\n".join(p)

    text = build(True)
    if estimate_tokens(text) > token_limit:
        text = build(False)
    return text


def outline(dossier: str, llm, work_dir: Path, system: str, language: str) -> dict:
    path = work_dir / "outline.json"
    if path.exists():
        return _read(path)
    print("  report outline", flush=True)
    result = _as_dict(llm.generate_json("outline", "outline", prompts.OUTLINE.format(dossier=dossier, language=language), system))
    if not result.get("sections"):
        raise RuntimeError("The outline has no sections: rerun this step (delete outline.json).")
    _write(path, result)
    return result


def writing(dossier: str, outline_: dict, llm, work_dir: Path, system: str, L: dict) -> list[str]:
    sections, done = [], []
    plan = "\n".join(f"{i}. {s.get('title')}: {s.get('goal', '')}" for i, s in enumerate(outline_["sections"], 1))
    for i, s in enumerate(outline_["sections"], 1):
        path = work_dir / "sections" / f"{i:02d}.md"
        if path.exists():
            text = path.read_text(encoding="utf-8")
        else:
            print(f"  writing: {i}/{len(outline_['sections'])} {s.get('title')}", flush=True)
            prompt = prompts.WRITING.format(
                dossier=dossier, outline=plan, done="\n".join(done) or "(none)", title=s.get("title", f"Section {i}"),
                goal=s.get("goal", ""), points=" ; ".join(map(str, s.get("points", []) or [])),
                words=s.get("target_words", 400), language=L["language_name"],
                quote_open=L["quote_open"], quote_close=L["quote_close"], quote_example=L["quote_example"],
            )
            text = llm.generate("writing", "writing", prompt, system, temperature=0.6).strip()
            if not text.startswith("#"):
                text = f"## {s.get('title')}\n\n{text}"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        sections.append(text)
        done.append(f"- {s.get('title')}: {text.split(chr(10), 1)[-1].strip()[:220]}…")
    return sections
