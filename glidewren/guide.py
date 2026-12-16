"""OCR and highlights in image coordinates. No global input or screen grabs."""

import csv
from io import StringIO
import re
import subprocess
from .workspace import LOCAL, Problem


def normalize(text):
    return " ".join(re.findall(r"[^\W_]+", text.casefold()))


def locate(image, label):
    lang_dir = LOCAL / "tessdata"
    args = ["/usr/bin/tesseract", "stdin", "stdout"]
    if (lang_dir / "eng.traineddata").is_file():
        args += ["--tessdata-dir", str(lang_dir)]
    lang = "eng+hin" if any("\u0900" <= c <= "\u097f" for c in label) else "eng"
    proc = subprocess.run(
        args + ["-l", lang, "--psm", "11", "-c", "tessedit_create_tsv=1"],
        input=image,
        capture_output=True,
        timeout=15,
    )
    if proc.returncode:
        raise Problem(
            "OCR unavailable. Run scripts/setup-media to install language data."
        )
    records = list(
        csv.DictReader(
            StringIO(proc.stdout.decode()), delimiter="\t", quoting=csv.QUOTE_NONE
        )
    )
    return match(records, label)


def match(rows, label):
    words = normalize(label).split()
    if not words:
        raise Problem("Enter a visible control label.")
    groups = {}
    for row in rows:
        if not row.get("text", "").strip() or float(row["conf"]) < 40:
            continue
        key = tuple(row[k] for k in ("block_num", "par_num", "line_num"))
        groups.setdefault(key, []).append(row)
    matches = []
    for line in groups.values():
        for i in range(len(line) - len(words) + 1):
            part = line[i : i + len(words)]
            if [normalize(w["text"]) for w in part] != words:
                continue
            x = min(int(w["left"]) for w in part)
            y = min(int(w["top"]) for w in part)
            right = max(int(w["left"]) + int(w["width"]) for w in part)
            bottom = max(int(w["top"]) + int(w["height"]) for w in part)
            matches.append((x, y, right - x, bottom - y))
    return matches
