"""Builds a fake WhatsApp chat (iPhone layout, French phone) with a few media files."""
import random
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

PHRASES = {
    "Léa": ["Tu rentres à quelle heure ?", "Je t'ai attendu une heure hier soir", "Merci pour ce matin, c'était adorable",
            "On peut en parler ce soir ?", "J'ai eu une journée horrible", "Haha t'es bête", "Tu m'écoutes jamais quand je te parle"],
    "Raph": ["Je finis vers 19h", "Désolé, le boulot m'a retenu", "Avec plaisir 😊", "Oui bien sûr",
             "Tu veux qu'on se fasse un resto ?", "Arrête de dramatiser", "Je suis là si tu as besoin"],
}


def build(folder: Path, n: int = 600, seed: int = 1) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    random.seed(seed)
    t = datetime(2024, 1, 3, 9, 0)
    lines, files = [], {}
    for i in range(n):
        t += timedelta(minutes=random.choice([1, 2, 3, 10, 45, 240, 900]))
        if i in (150, 151):
            t += timedelta(days=9)
        author = random.choice(["Léa", "Raph"])
        ts = t.strftime("[%d/%m/%Y %H:%M:%S]")
        r = random.random()
        if r < 0.03:
            name = f"{i:08d}-PHOTO-{t:%Y-%m-%d-%H-%M-%S}.jpg"
            files[name] = b"\xff\xd8\xff\xe0fake-image"
            lines.append(f"{ts} {author}: ‎<pièce jointe : {name}>")
        elif r < 0.05:
            name = f"{i:08d}-AUDIO-{t:%Y-%m-%d-%H-%M-%S}.opus"
            files[name] = b"OggS-fake-audio"
            lines.append(f"{ts} {author}: ‎<pièce jointe : {name}>")
        elif r < 0.06:
            lines.append(f"{ts} {author}: ‎image absente")
        elif r < 0.065:
            lines.append(f"{ts} {author}: ‎Ce message a été supprimé.")
        else:
            text = random.choice(PHRASES[author])
            if r > 0.97:
                text += "\net une deuxième ligne"
            lines.append(f"{ts} {author}: {text}")
    path = folder / "WhatsApp Chat - Léa.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("_chat.txt", "\n".join(lines) + "\n")
        for name, data in files.items():
            z.writestr(name, data)
    return path


if __name__ == "__main__":
    import sys
    print(build(Path(sys.argv[1] if len(sys.argv) > 1 else ".")))
