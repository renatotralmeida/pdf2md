"""Linha de comando ``pdf2md-split-md``: divide um ``.md`` único (e sua pasta
``_img/``) em arquivos por capítulo, no mesmo formato do ``pdf2md``.

Mesmas opções do md_single_to_md_multichapter_v1.py.
"""

from __future__ import annotations

import argparse
import logging
import re
import shutil
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from .index import IndexEntry, write_summary
from .markdown import frontmatter, read_frontmatter
from .plan import APPENDIX_TITLE, FRONT_TITLE

logger = logging.getLogger("pdf2md")

HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
CHAPTER_RE = re.compile(r"^(?P<num>\d{1,2})\.?\s+\S")
SECTION_RE = re.compile(r"^(?P<num>\d+(?:\.\d+)+)\.?\s+\S")
APPENDIX_HEADING_RE = re.compile(r"^(?:[IVXLCDM]+\s+)?(appendix|apêndice|anexo)\b", re.IGNORECASE)
IMG_REF_RE = re.compile(r"!\[(?P<alt>[^\]]*)\]\((?P<path>[^)]+)\)")


@dataclass
class Heading:
    depth: int
    line: int
    title: str
    num: str | None = None       # "1" capítulo, "1.2" seção
    is_appendix: bool = False


@dataclass
class Chunk:
    kind: str                    # "front" | "chapter" | "appendix"
    title: str
    body: str
    subjects: list[str] = field(default_factory=list)


def find_headings(lines: list[str]) -> list[Heading]:
    found, in_fence = [], False
    for i, line in enumerate(lines):
        if line.lstrip().startswith(("```", "~~~")):
            in_fence = not in_fence
            continue
        m = None if in_fence else HEADING_RE.match(line)
        if not m:
            continue
        h = Heading(depth=len(m[1]), line=i, title=m[2].strip())
        if APPENDIX_HEADING_RE.match(h.title):
            h.is_appendix = True
        elif ms := SECTION_RE.match(h.title):
            h.num = ms["num"]
        elif (mc := CHAPTER_RE.match(h.title)) and 1 <= int(mc["num"]) <= 99:
            h.num = mc["num"]
        found.append(h)
    return found


def chapter_depth(headings: list[Heading]) -> int | None:
    """Profundidade com mais headings de capítulo; empate -> a mais rasa."""
    count = Counter(h.depth for h in headings if h.num and "." not in h.num)
    if not count:
        return None
    return min(count, key=lambda d: (-count[d], d))


def split_chunks(lines: list[str], headings: list[Heading], depth: int) -> list[Chunk]:
    bounds = [h for h in headings
              if (h.depth == depth and h.num and "." not in h.num)
              or (h.is_appendix and h.depth <= depth)]
    if not bounds:
        return []
    chunks = []
    front = "\n".join(lines[:bounds[0].line]).strip()
    if front:
        chunks.append(Chunk("front", FRONT_TITLE, front))
    for i, h in enumerate(bounds):
        end = bounds[i + 1].line if i + 1 < len(bounds) else len(lines)
        body = "\n".join(lines[h.line:end]).strip()
        inner = [x for x in headings if h.line < x.line < end]
        if h.is_appendix:
            subjects = [x.title for x in inner if x.depth == h.depth + 1 and not x.is_appendix]
            chunks.append(Chunk("appendix", APPENDIX_TITLE, body, subjects))
        else:
            subjects = [x.title for x in inner if x.depth >= depth and x.num
                        and x.num.count(".") == 1 and x.num.startswith(f"{h.num}.")]
            chunks.append(Chunk("chapter", h.title, body, subjects))
    return chunks


def copy_images(body: str, src_dir: Path, dest_dir: Path, dest_stem: str) -> tuple[str, int]:
    """Copia as imagens referenciadas para ``dest_dir`` com numeração própria
    do capítulo e reescreve os links. URLs e imagens ausentes ficam como estão."""
    renamed: dict[str, str] = {}
    missing: set[str] = set()

    def repl(m: re.Match) -> str:
        old = m["path"].strip()
        if old.startswith(("http://", "https://", "data:")):
            return m[0]
        if old not in renamed:
            src = src_dir / Path(old).name
            if not src.exists():
                src = (src_dir.parent / old).resolve()
            if not src.exists():
                if old not in missing:
                    logger.warning("  Imagem não encontrada: %s", old)
                    missing.add(old)
                return m[0]
            name = f"{dest_stem}_img_{len(renamed) + 1}{src.suffix}"
            dest_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest_dir / name)
            renamed[old] = name
        return f"![{m['alt']}](./{dest_dir.name}/{renamed[old]})"

    return IMG_REF_RE.sub(repl, body), len(renamed)


def chunk_stem(chunk: Chunk, out_stem: str, chapter_idx: int) -> str:
    if chunk.kind == "front":
        return f"{out_stem}_front"
    if chunk.kind == "appendix":
        return f"{out_stem}_appendix"
    return f"{out_stem}_ch{chapter_idx:02d}"


def process(input_md: Path, img_dir: Path | None, output_dir: Path | None,
            force: bool, keep_source: bool, written: list[Path] | None = None) -> int:
    """Divide o .md; ``written``, se dado, recebe os arquivos gerados."""
    if not input_md.is_file():
        logger.error("Arquivo MD não encontrado: %s", input_md)
        return 1
    meta, body = read_frontmatter(input_md.read_text(encoding="utf-8"))
    out_stem = input_md.stem.removesuffix("_final")
    output_dir = (output_dir or input_md.parent).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    if img_dir is None:
        img_dir = input_md.parent / f"{out_stem}_img"
        if not img_dir.is_dir():
            img_dir = input_md.parent / f"{input_md.stem}_img"
    img_dir = img_dir.resolve()
    if not img_dir.is_dir():
        logger.warning("Pasta de imagens não encontrada em %s. Links mantidos como estão.", img_dir)

    lines = body.splitlines()
    headings = find_headings(lines)
    depth = chapter_depth(headings)
    if depth is None:
        logger.error("Nenhum heading com numeração de capítulo (ex.: '# 1 Título') encontrado.")
        return 2
    chunks = split_chunks(lines, headings, depth)
    n_chapters = sum(c.kind == "chapter" for c in chunks)
    if not n_chapters:
        logger.error("Nenhum capítulo extraído.")
        return 3
    logger.info("Capítulos: %d (profundidade %s)%s%s", n_chapters, "#" * depth,
                " + apêndice" if any(c.kind == "appendix" for c in chunks) else "",
                " + pré-capítulo" if chunks[0].kind == "front" else "")

    stems, idx = [], 0
    for c in chunks:
        idx += c.kind == "chapter"
        stems.append(chunk_stem(c, out_stem, idx))
    if not force:
        existing = [f"{s}_final.md" for s in stems if (output_dir / f"{s}_final.md").exists()]
        if existing:
            logger.error("Arquivos já existem (use --force para sobrescrever): %s",
                         ", ".join(existing[:3]) + ("..." if len(existing) > 3 else ""))
            return 4

    source = meta.get("source_file", input_md.name)
    entries, number, total_imgs = [], 0, 0
    for c, stem in zip(chunks, stems):
        text, n_imgs = copy_images(c.body, img_dir, output_dir / f"{stem}_img", stem)
        out = output_dir / f"{stem}_final.md"
        out.write_text(frontmatter(source, c.title) + text + "\n", encoding="utf-8")
        if written is not None:
            written.append(out)
        logger.info("  → %s (%d imagem(ns))", out.name, n_imgs)
        total_imgs += n_imgs
        if c.kind != "front":
            number += 1
        entries.append(IndexEntry("0" if c.kind == "front" else str(number),
                                  c.title, c.subjects, out.name))
    summary = output_dir / f"{out_stem}_ch00_summary.md"
    write_summary(summary, entries)
    if written is not None:
        written.insert(0, summary)
    logger.info("Sumário → %s; %d imagem(ns) distribuída(s).", summary.name, total_imgs)

    if not keep_source:
        input_md.unlink()
        logger.info("Removido original: %s (use --keep-source para preservar)", input_md.name)
    return 0


def main(argv: list[str] | None = None) -> int:
    from .cli import setup_logging

    p = argparse.ArgumentParser(prog="pdf2md-split-md",
                                description="Divide um .md único em arquivos por capítulo.")
    p.add_argument("input_md", help="Arquivo .md de entrada")
    p.add_argument("--img-dir", help="Pasta de imagens (padrão: <stem>_img ao lado do .md)")
    p.add_argument("--output-dir", help="Pasta de saída (padrão: a do .md)")
    p.add_argument("--force", action="store_true", help="Sobrescreve arquivos existentes")
    p.add_argument("--keep-source", action="store_true", help="Não apaga o .md original")
    p.add_argument("--log-level", default="INFO", choices=["DEBUG", "INFO", "WARNING", "ERROR"])
    args = p.parse_args(argv)
    setup_logging(args.log_level)
    return process(Path(args.input_md),
                   Path(args.img_dir) if args.img_dir else None,
                   Path(args.output_dir) if args.output_dir else None,
                   args.force, args.keep_source)


if __name__ == "__main__":
    sys.exit(main())
