from datetime import datetime

from chat_analysis.model import Message
from chat_analysis.report import check_quotes, corpus, restore_names


def test_quote_check():
    msgs = [Message(id=1, timestamp=datetime(2024, 3, 15), author="Léa", text="Tu m’écoutes jamais quand je te parle !")]
    text = ("Elle écrit « tu m'écoutes jamais quand je te parle » (Léa, 15/03/2024), "
            "puis « tu m'écoutes … je te parle », et « une phrase qu'elle n'a jamais écrite ».")
    marked, missing, checked = check_quotes(text, corpus(msgs))
    assert checked == 3
    assert missing == ["une phrase qu'elle n'a jamais écrite"]
    assert marked.count("⚠") == 1


def test_restore_names():
    assert restore_names("Person A répond à Person B", {"Léa": "Person A", "Raph": "Person B"}) == "Léa répond à Raph"


def test_clean_raw_from_malformed_json():
    from chat_analysis.media import _clean_raw
    raw = '{"transcript": "il a dit "salut" puis c\'est tout", "tone": "calm"}'
    assert "salut" in _clean_raw(raw)
