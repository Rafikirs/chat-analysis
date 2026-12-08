"""Loads config.toml (missing values fall back to the defaults below)."""
from __future__ import annotations

import copy
import tomllib
from pathlib import Path

DEFAULTS = {
    "api": {"provider": "aistudio", "version": "v1beta", "gcp_project": "", "region": "global"},
    "models": {
        "media": "gemini-3.5-flash-lite",
        "reading": "gemini-3.8-flash",
        "portraits": "gemini-3.8-flash",
        "outline": "gemini-3.1-pro-preview",
        "writing": "gemini-3.1-pro-preview",
    },
    "thinking": {"media": "low", "reading": "", "portraits": "", "outline": "", "writing": ""},
    "prices": {},
    "analysis": {
        "report_language": "fr",
        "date_order": "dmy",
        "session_gap_hours": 6,
        "period_tokens_min": 30000,
        "period_tokens_max": 90000,
        "max_portraits": 8,
        "media_workers": 4,
        "pseudonymize": False,
        "stance": "nuanced",
        "user_context": "",
    },
    "limits": {
        "max_messages": 20000,
        "media_steps": [1000, 500, 250, 0],
        "analyse_videos": False,
        "max_cost_usd": 5.0,
    },
    "aliases": {},
}


def _merge(base: dict, extra: dict) -> dict:
    for k, v in extra.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict) and k not in ("aliases", "prices"):
            _merge(base[k], v)
        else:
            base[k] = v
    return base


def load_config(path: Path | None) -> dict:
    conf = copy.deepcopy(DEFAULTS)
    if path and Path(path).exists():
        with open(path, "rb") as f:
            _merge(conf, tomllib.load(f))
    return conf
