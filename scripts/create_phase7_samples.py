"""Generate four synthetic files outside the repository."""

import argparse
from pathlib import Path

import pymupdf
from docx import Document


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    target = parser.parse_args().directory
    target.mkdir(parents=True, exist_ok=True)
    text = "WorkSphere test policy: team lunch is on Friday."
    paths = [
        target / name
        for name in ["policy.pdf", "policy.docx", "policy.txt", "policy.csv"]
    ]
    if any(path.exists() for path in paths):
        raise SystemExit("Choose an empty sample directory; existing files preserved.")
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((72, 72), text)
        pdf.save(paths[0])
    document = Document()
    document.add_paragraph(text)
    document.save(paths[1])
    paths[2].write_text(text, encoding="utf-8")
    paths[3].write_text("topic,day\nteam lunch,Friday\n", encoding="utf-8")
    print("Created four sample files:", target)


if __name__ == "__main__":
    main()
