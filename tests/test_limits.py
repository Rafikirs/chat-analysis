"""Cost limits: last messages kept, videos set aside, media lowered step by step, refusal."""
import copy
import random
from datetime import datetime, timedelta

from chat_analysis.cli import ROOT
from chat_analysis.config import load_config
from chat_analysis.limits import fit_budget, trim
from chat_analysis.model import Message


def _conf(**limits):
    conf = copy.deepcopy(load_config(ROOT / "config.toml"))
    conf["limits"].update(limits)
    return conf


def _chat(n_text, n_photos, n_videos=0):
    start = datetime(2025, 1, 1)
    messages = []
    kinds = ["photo"] * n_photos + ["video"] * n_videos + ["text"] * n_text
    for i, kind in enumerate(kinds):
        m = Message(id=i, timestamp=start + timedelta(minutes=i), author="A" if i % 2 else "B", kind=kind,
                    text="hello there, how are you doing today?" if kind == "text" else "")
        if kind != "text":
            m.file, m.media_available = f"IMG-{i}.jpg", True
        messages.append(m)
    # mix media in the thread so "most recent" means something
    random.Random(1).shuffle(messages)
    for i, m in enumerate(messages):
        m.id, m.timestamp = i, start + timedelta(minutes=i)
    return messages


def test_trim_keeps_last_messages_and_sets_videos_aside():
    messages = _chat(300, 50, 5)
    kept, info = trim(messages, _conf(max_messages=200, media_steps=[20, 10, 0]))
    assert info == {"messages_total": 355, "messages_kept": 200}
    assert kept == messages[-200:]
    videos = [m for m in kept if m.kind == "video"]
    assert all(m.media["skipped"] == "video" for m in videos)
    photos = [m for m in kept if m.kind == "photo"]
    analysed = [m for m in photos if not m.media.get("skipped")]
    assert len(analysed) == min(20, len(photos))
    # the analysed ones are the most recent
    assert min(m.id for m in analysed) > max(m.id for m in photos if m.media.get("skipped"))


def test_no_reduction_when_under_the_cap():
    messages, _ = trim(_chat(200, 30), _conf())
    _, cost, info = fit_budget(messages, _conf())
    assert info["media_analysed"] == 30 and not info["refused"] and cost < 5


def test_media_go_down_by_steps_until_under_the_cap():
    conf = _conf(media_steps=[40, 20, 10, 0])
    messages, _ = trim(_chat(200, 60), conf)
    _, full, _ = fit_budget(messages, conf)
    _, none, _ = fit_budget(messages, conf, with_media=False)
    conf["limits"]["max_cost_usd"] = (full + none) / 2  # 40 photos too much, 0 fine
    _, cost, info = fit_budget(messages, conf)
    assert info["media_analysed"] in (20, 10, 0) and cost <= conf["limits"]["max_cost_usd"]
    assert not info["refused"]
    skipped = [m for m in messages if m.media.get("skipped") == "budget"]
    assert len(skipped) == 40 - info["media_analysed"]


def test_refused_when_even_without_media_it_is_too_expensive():
    conf = _conf(max_cost_usd=0.0001)
    messages, _ = trim(_chat(200, 30), conf)
    _, _, info = fit_budget(messages, conf)
    assert info["refused"] and info["media_analysed"] == 0


def test_large_group_estimate_is_capped():
    # Size of the 44k-message test group: 3,866 media. With the limits, the estimate stays under $5.
    conf = _conf()
    messages, info = trim(_chat(40_425, 3_700, 166), conf)
    assert info["messages_kept"] == 20_000
    _, cost, info = fit_budget(messages, conf)
    assert not info["refused"] and cost <= 5
    assert info["media_analysed"] <= 1000
