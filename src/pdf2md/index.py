"""Geração do índice ``<stem>_ch00_summary.md``."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass
class IndexEntry:
    number: str          # "0" (pré-capítulo), "1", "2", …
    title: str           # "1 Module Overview", "Appendix", …
    subjects: list[str]  # subseções de nível 2
    filename: str        # "<stem>_ch01_final.md"


def _cell(text: str) -> str:
    return text.replace("|", "\\|")


def summary_markdown(entries: list[IndexEntry]) -> str:
    lines = [
        "# Sumário\n",
        "| Nº | Capítulo | Assunto Principal | Link |",
        "|:--:|----------|-------------------|------|",
    ]
    for e in entries:
        title = _cell(e.title)
        subjects = _cell(", ".join(e.subjects)) or "—"
        lines.append(f"| {e.number} | {title} | {subjects} | [{title}](./{e.filename}) |")
    return "\n".join(lines) + "\n"


def write_summary(path: Path, entries: list[IndexEntry]) -> None:
    path.write_text(summary_markdown(entries), encoding="utf-8")
