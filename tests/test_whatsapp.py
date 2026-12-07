from pathlib import Path

from chat_analysis.whatsapp import merge, read_export

IOS = """[15/03/2024 14:32:18] Léa: Salut ça va ?
[15/03/2024 14:33:02] Raph Sisso: Oui et toi
sur deux lignes
‎[15/03/2024 14:33:45] Léa: ‎<pièce jointe : 00000012-PHOTO-2024-03-15-14-33-45.jpg>
‎[15/03/2024 14:34:00] Léa: ‎image absente
[15/03/2024 14:35:00] Raph Sisso: ‎Ce message a été supprimé.
[15/03/2024 14:36:00] Léa: Je t'ai attendu ‎<Ce message a été modifié>
[15/03/2024 14:37:00] Léa a ajouté Marc
"""

ANDROID = """3/15/24, 2:32 PM - Messages and calls are end-to-end encrypted.
3/15/24, 2:32 PM - Léa: hello
3/15/24, 2:40 PM - Raph: PTT-20240315-WA0003.opus (file attached)
3/15/24, 2:41 PM - Raph: <Media omitted>
3/15/24, 12:05 AM - Raph: IMG-20240315-WA0004.jpg (file attached)
nice pic
"""

ANDROID_FR = """15/03/2024 14:32 - Léa: coucou
15/03/2024 14:40 - Raph: <Médias omis>
"""


def _read(tmp_path, text):
    f = tmp_path / "chat.txt"
    f.write_text(text, encoding="utf-8")
    return read_export(f)[0]


def test_iphone_french(tmp_path):
    ms = _read(tmp_path, IOS)
    assert [m.kind for m in ms] == ["text", "text", "photo", "media_missing", "deleted", "text", "system"]
    assert ms[1].text == "Oui et toi\nsur deux lignes"
    assert ms[1].author == "Raph Sisso"
    assert ms[2].file == "00000012-PHOTO-2024-03-15-14-33-45.jpg"
    assert ms[5].edited and ms[5].text == "Je t'ai attendu"


def test_android_english(tmp_path):
    ms = _read(tmp_path, ANDROID)
    assert ms[0].kind == "system"
    assert ms[2].kind == "voice" and ms[2].file.startswith("PTT")
    assert ms[3].kind == "media_missing"
    assert ms[4].timestamp.hour == 0 and ms[4].text == "nice pic"
    assert ms[1].timestamp.hour == 14


def test_android_french(tmp_path):
    ms = _read(tmp_path, ANDROID_FR)
    assert ms[0].timestamp.day == 15 and ms[1].kind == "media_missing"


def test_merge_drops_duplicates(tmp_path):
    a = _read(tmp_path, IOS)
    b = _read(tmp_path, IOS)
    merged = merge([a, b])
    assert len(merged) == len(a) and [m.id for m in merged] == list(range(1, len(a) + 1))


def test_missing_export_is_an_error_not_a_guess(tmp_path, monkeypatch):
    import pytest

    (tmp_path / "requirements.txt").write_text("pandas\n")  # must not be picked up by mistake
    monkeypatch.chdir(tmp_path)
    with pytest.raises(FileNotFoundError):
        read_export(Path("WhatsApp Chat - Nobody"))
