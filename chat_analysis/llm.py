"""Gemini calls, with automatic retries and tracking of the real cost of each step."""
from __future__ import annotations

import json
import os
import re
import threading
import time
from collections import defaultdict
from pathlib import Path

UNKNOWN_PRICE = {"input": 0.0, "input_audio": 0.0, "output": 0.0}


class CostTracker:
    """Sums the tokens actually billed, per step, and converts them to dollars."""

    def __init__(self, prices: dict, path: Path | None = None):
        self.prices = prices
        self.path = path
        self.lock = threading.Lock()
        self.steps = defaultdict(lambda: defaultdict(float))
        self.unpriced_models: set[str] = set()
        if path and path.exists():  # resuming an interrupted analysis
            for step, v in json.loads(path.read_text(encoding="utf-8")).get("steps", {}).items():
                self.steps[step].update(v)

    def add(self, step: str, model: str, input_tokens: int, audio_tokens: int, output_tokens: int) -> None:
        p = self.prices.get(model)
        if p is None:
            self.unpriced_models.add(model)
            p = UNKNOWN_PRICE
        long = input_tokens + audio_tokens > p.get("long_threshold", 10**12)
        p_in = p.get("input_long", p["input"]) if long else p["input"]
        p_out = p.get("output_long", p["output"]) if long else p["output"]
        p_audio = p.get("input_audio", p["input"])
        cost = (input_tokens * p_in + audio_tokens * p_audio + output_tokens * p_out) / 1e6
        with self.lock:
            s = self.steps[step]
            s["calls"] += 1
            s["input_tokens"] += input_tokens
            s["audio_tokens"] += audio_tokens
            s["output_tokens"] += output_tokens
            s["cost_usd"] += cost
            self._save()

    def total(self) -> float:
        return sum(s["cost_usd"] for s in self.steps.values())

    def _save(self) -> None:
        if self.path:
            data = {"steps": {k: dict(v) for k, v in self.steps.items()}, "total_usd": self.total()}
            self.path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def parse_json(text: str):
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start = min([i for i in (text.find("{"), text.find("[")) if i >= 0], default=-1)
        end = max(text.rfind("}"), text.rfind("]"))
        if start >= 0 and end > start:
            return json.loads(text[start:end + 1])
        raise


class Gemini:
    def __init__(self, conf: dict, costs: CostTracker):
        from google import genai
        from google.genai import types

        self.types = types
        self.conf = conf
        self.costs = costs
        api = conf["api"]
        self.vertex = api["provider"] == "vertex"
        if self.vertex:
            self.client = genai.Client(vertexai=True, project=api["gcp_project"], location=api["region"])
        else:
            key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
            if not key:
                raise SystemExit("Missing key: put GEMINI_API_KEY in the .env file (see README).")
            # The SDK defaults to API version "v1", where preview models (like Pro) do not exist: use "v1beta".
            self.client = genai.Client(api_key=key, http_options=types.HttpOptions(api_version=api.get("version", "v1beta")))
        # Real chats contain insults, arguments and intimate topics: switch the optional filters off
        # (BLOCK_ONLY_HIGH still refused some periods of a real conversation with FinishReason.SAFETY).
        self.safety = [
            types.SafetySetting(category=c, threshold=types.HarmBlockThreshold.BLOCK_NONE)
            for c in (
                types.HarmCategory.HARM_CATEGORY_HARASSMENT,
                types.HarmCategory.HARM_CATEGORY_HATE_SPEECH,
                types.HarmCategory.HARM_CATEGORY_SEXUALLY_EXPLICIT,
                types.HarmCategory.HARM_CATEGORY_DANGEROUS_CONTENT,
            )
        ]

    def check_models(self) -> list[str]:
        """Free check that every configured model exists for this key. Returns a list of problems."""
        problems = []
        for model in sorted(set(self.conf["models"].values())):
            try:
                self.client.models.get(model=model)
            except Exception as e:  # noqa: BLE001
                code = getattr(e, "code", None)
                if code != 404:  # not a missing model: bad key, no billing, network...
                    raise SystemExit(f"Cannot reach Gemini (error {code}): {str(e)[:300]}\nNothing was spent. Check the key in .env.")
                problems.append(f"{model}: not found")
        return problems

    def available_models(self) -> list[str]:
        out = []
        for m in self.client.models.list():
            actions = getattr(m, "supported_actions", None) or []
            if "generateContent" in actions:
                out.append((m.name or "").removeprefix("models/"))
        return sorted(out)

    def file_part(self, path: Path, mime: str):
        """Sends the file inline in the request, or uploads it first if it is too large."""
        if path.stat().st_size < 15 * 1024 * 1024:
            return self.types.Part.from_bytes(data=path.read_bytes(), mime_type=mime)
        if self.vertex:
            raise ValueError("file over 15 MB: not supported with Vertex AI in this version")
        f = self.client.files.upload(file=str(path), config={"mime_type": mime})
        for _ in range(60):  # videos must finish processing before use
            if getattr(f.state, "name", str(f.state)) != "PROCESSING":
                break
            time.sleep(5)
            f = self.client.files.get(name=f.name)
        return f

    def generate(self, step: str, role: str, contents, system: str = "", want_json: bool = False,
                 temperature: float = 0.4) -> str:
        t = self.types
        model = self.conf["models"][role]
        level = (self.conf.get("thinking", {}).get(role) or "").upper()
        cfg = dict(system_instruction=system or None, temperature=temperature,
                   safety_settings=self.safety, max_output_tokens=32768)
        if want_json:
            cfg["response_mime_type"] = "application/json"
        if level:
            cfg["thinking_config"] = t.ThinkingConfig(thinking_level=level)

        wait = 4
        blocked = 0
        for attempt in range(9):
            try:
                resp = self.client.models.generate_content(model=model, contents=contents,
                                                           config=t.GenerateContentConfig(**cfg))
            except Exception as e:  # noqa: BLE001
                code = getattr(e, "code", None)
                if code == 400 and "thinking_config" in cfg:
                    cfg.pop("thinking_config")  # model does not accept this setting: drop it
                    continue
                if code in (429, 500, 502, 503, 504) or (code is None and attempt < 3):
                    time.sleep(wait)
                    wait = min(wait * 2, 120)
                    continue
                raise
            self._track(step, model, resp)
            text = resp.text or ""
            if not text and blocked < 2:
                blocked += 1  # an empty answer is sometimes a one-off: ask again before giving up
                cfg["temperature"] = min(temperature + 0.2 * blocked, 1.0)
                continue
            if not text:
                reason = resp.candidates[0].finish_reason if resp.candidates else resp.prompt_feedback
                raise RuntimeError(f"Empty response from {model} ({reason})")
            return text
        raise RuntimeError(f"{model} still unavailable after several attempts")

    def generate_json(self, step: str, role: str, contents, system: str = "", temperature: float = 0.3,
                      raw_fallback: bool = False):
        """JSON answer. If it is malformed twice: raises, or with raw_fallback returns {"_raw": text}."""
        text = self.generate(step, role, contents, system, want_json=True, temperature=temperature)
        try:
            return parse_json(text)
        except json.JSONDecodeError:
            text = self.generate(step, role, contents, system + "\nAnswer with valid JSON only; escape every double quote inside strings.",
                                 want_json=True, temperature=0.1)
            try:
                return parse_json(text)
            except json.JSONDecodeError:
                if raw_fallback:
                    return {"_raw": text.strip()}
                raise

    def _track(self, step: str, model: str, resp) -> None:
        u = resp.usage_metadata
        if not u:
            return
        audio = sum(d.token_count or 0 for d in (u.prompt_tokens_details or [])
                    if getattr(d.modality, "value", d.modality) == "AUDIO")
        output = (u.candidates_token_count or 0) + (u.thoughts_token_count or 0)  # thinking is billed as output
        self.costs.add(step, model, (u.prompt_token_count or 0) - audio, audio, output)


class FakeLLM:
    """Stands in for Gemini to test the whole pipeline with no key and no cost (CHAT_ANALYSIS_FAKE_LLM=1)."""

    def __init__(self, conf: dict, costs: CostTracker):
        self.conf = conf
        self.costs = costs

    def file_part(self, path: Path, mime: str):
        return f"<file {path.name}>"

    def check_models(self) -> list[str]:
        return []

    def generate_json(self, step, role, contents, system="", temperature=0.3, raw_fallback=False):
        return parse_json(self.generate(step, role, contents, system, want_json=True))

    def generate(self, step, role, contents, system="", want_json=False, temperature=0.4):
        text = contents if isinstance(contents, str) else " ".join(map(str, contents))
        self.costs.add(step, self.conf["models"][role], len(text) // 4, 0, 500)
        if step == "writing":
            title = re.search(r"SECTION TO WRITE: (.+)", text)
            quote = re.search(r"\] (\w[^:\n]*): ([^\[\n]{12,60})", text)
            real = f"« {quote.group(2).strip()} » ({quote.group(1)})" if quote else ""
            return (f"## {title.group(1) if title else 'Section'}\n\nTest paragraph. {real}\n\n"
                    "An invented quote: « ceci n'a jamais été écrit dans la conversation ».")
        return json.dumps(_fake_json(step), ensure_ascii=False)


def _fake_json(step: str):
    if step == "media":
        return {"description": "test photo", "transcript": "test voice note", "tone": "neutral"}
    if step == "reading":
        return {"summary": "Test summary.", "climate": "calm", "key_events": [], "participants": [],
                "dynamics": [], "changes": "", "logbook": "nothing"}
    if step == "outline":
        return {"report_title": "Test report", "sections": [
            {"title": "Vue d'ensemble", "goal": "test", "points": [], "target_words": 300},
            {"title": "Bilan", "goal": "test", "points": [], "target_words": 200}]}
    return {"test": True}
