"""Runs the whole pipeline with a fake model: no key, no cost."""
from chat_analysis.cli import main
from tests.factory import build


def test_full_pipeline(tmp_path, monkeypatch):
    monkeypatch.setenv("CHAT_ANALYSIS_FAKE_LLM", "1")
    export = build(tmp_path, n=600)
    out = tmp_path / "report"
    main([str(export), "--out", str(out)])
    text = (out / "report.md").read_text(encoding="utf-8")
    assert text.startswith("# Test report")
    assert "⚠" in text  # the quote invented by the fake model is caught
    assert "Annexe A" in text and "Annexe B" in text  # report written in French by default
    assert "Annexe C" not in text and "Coût" not in text  # costs are shown in the terminal and costs.json only
    assert (out / "report.html").exists()
    # a rerun does not pay again for anything
    before = (out / "work" / "costs.json").read_text()
    main([str(export), "--out", str(out)])
    assert (out / "work" / "costs.json").read_text() == before


def test_estimate_only_makes_no_call(tmp_path, monkeypatch):
    monkeypatch.setenv("CHAT_ANALYSIS_FAKE_LLM", "1")
    export = build(tmp_path, n=200)
    out = tmp_path / "estimate"
    main([str(export), "--out", str(out), "--estimate"])
    assert not (out / "work" / "costs.json").exists()
