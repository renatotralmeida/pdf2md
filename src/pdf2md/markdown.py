"""Limpeza e fusão do Markdown dos blocos; frontmatter YAML."""

from __future__ import annotations

import json
import re
from datetime import date

_PAGE_NUMBER_RES = [
    re.compile(r"^\s*\d+\s*$"),
    re.compile(r"^\s*Page\s+\d+\s+of\s+\d+\s*$", re.IGNORECASE),
    re.compile(r"^\s*Página\s+\d+\s+de\s+\d+\s*$", re.IGNORECASE),
    re.compile(r"^\s*\d+\s*/\s*\d+\s*$"),
    re.compile(r"^\s*\d+\s*-\s*\d+\s*$"),
]
_FENCE_RE = re.compile(r"^\s*(```|~~~)")


def clean_markdown(text: str, title_to_remove: str | None = None) -> str:
    """Remove números de página soltos e linhas em branco repetidas.
    Nada dentro de blocos de código é alterado."""
    out: list[str] = []
    in_fence = False
    title_pending = title_to_remove is not None
    for line in text.splitlines():
        if _FENCE_RE.match(line):
            in_fence = not in_fence
            out.append(line)
            continue
        if not in_fence:
            if title_pending and line.strip() == title_to_remove.strip():
                title_pending = False
                continue
            if any(p.match(line) for p in _PAGE_NUMBER_RES):
                continue
            if not line.strip() and out and not out[-1].strip():
                continue
        out.append(line)
    return "\n".join(out).strip()


def merge_blocks(blocks: list[str]) -> str:
    """Junta os blocos de uma seção. O título '# ...' do 1º bloco, quando
    repetido no início de outro bloco, é removido."""
    if not blocks:
        return ""
    title = next((ln.strip() for ln in blocks[0].splitlines() if ln.startswith("# ")), None)
    parts = [clean_markdown(blocks[0])]
    parts += [clean_markdown(b, title_to_remove=title) for b in blocks[1:]]
    return "\n\n".join(p for p in parts if p)


def cut_at_next_section(md: str, next_title: str | None) -> str:
    """Corta o texto onde começa a seção seguinte: uma linha inteira igual ao
    título dela (com ou sem '#'). Referências no meio de frases não cortam."""
    if not next_title or not md:
        return md
    words = r"\s+".join(re.escape(w) for w in next_title.split())
    m = re.search(rf"^(?:#{{1,6}}\s+)?{words}\s*$", md, re.MULTILINE)
    return md[:m.start()].rstrip() if m else md


def frontmatter(source_file: str, section: str | None = None, cache_key: str | None = None) -> str:
    def q(value: str) -> str:
        return json.dumps(value, ensure_ascii=False)  # string YAML entre aspas, escapada

    lines = ["---", f"source_file: {q(source_file)}", f"processed_at: {q(date.today().isoformat())}"]
    if section:
        lines.append(f"section: {q(section)}")
    if cache_key:
        lines.append(f"cache_key: {q(cache_key)}")
    lines.append("---")
    return "\n".join(lines) + "\n\n"


_FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.DOTALL)


def read_frontmatter(text: str) -> tuple[dict[str, str], str]:
    """Devolve (campos simples do frontmatter, corpo sem frontmatter)."""
    m = _FRONTMATTER_RE.match(text)
    if not m:
        return {}, text
    data = {}
    for line in m[1].splitlines():
        key, sep, value = line.partition(":")
        if sep:
            value = value.strip()
            try:
                value = json.loads(value) if value.startswith('"') else value.strip("'")
            except json.JSONDecodeError:
                value = value.strip('"')
            data[key.strip()] = value
    return data, text[m.end():]
