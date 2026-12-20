"""Orquestração da conversão de um PDF."""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from importlib.metadata import version
from pathlib import Path

import pymupdf

from . import __version__
from .convert import DoclingConverter, block_to_markdown, crop_to_section
from .figures import FigureStore
from .index import IndexEntry, write_summary
from .markdown import cut_at_next_section, frontmatter, merge_blocks, read_frontmatter
from .plan import Section, page_window, plan_blocks, plan_chapters, single_section
from .toc import Toc, extract_toc

logger = logging.getLogger(__name__)


@dataclass
class Options:
    force: bool = False
    max_pages: int = 5
    split_level: str = "none"                 # "none" | "chapter"
    toc_crop: tuple[int, int] | None = None   # 1-based
    crop: tuple[int, int] | None = None       # 1-based
    expected_chapters: int | None = None


def process_pdf(pdf_path: Path, opts: Options, converter: DoclingConverter) -> bool:
    with pymupdf.open(pdf_path) as pdf:
        window = page_window(len(pdf), opts.crop)
        sections = _plan_sections(pdf, pdf_path, opts, window)
        pdf_hash = _file_sha256(pdf_path)
        ok = True
        for section in sections:
            if not _convert_section(pdf, pdf_path, pdf_hash, section, opts, converter):
                ok = False
    return ok


def _plan_sections(pdf: pymupdf.Document, pdf_path: Path, opts: Options,
                   window: tuple[int, int]) -> list[Section]:
    stem = pdf_path.stem
    if opts.split_level != "chapter":
        return single_section(stem, window)
    toc = extract_toc(pdf, opts.toc_crop)
    if not toc or not toc.chapters():
        logger.info("Sumário sem capítulos numerados. Processando sem divisão.")
        return single_section(stem, window)
    _validate_chapters(toc, opts.expected_chapters)
    sections = plan_chapters(toc, stem, window)
    for s in sections:
        cuts = "".join([f", começa na altura {s.start_y:.0f} pt" if s.start_y else "",
                        f", termina na altura {s.end_y:.0f} pt" if s.end_y else ""])
        logger.info("  Seção %s: págs %d-%d%s", s.stem, s.start + 1, s.end + 1, cuts)
    _write_index(pdf_path.parent / f"{stem}_ch00_summary.md", sections)
    return sections


def _validate_chapters(toc: Toc, expected: int | None) -> None:
    nums = [int(e.num) for e in toc.chapters()]
    logger.info("Capítulos numerados detectados: %d (%s … %s)", len(nums), nums[0], nums[-1])
    if nums != list(range(1, len(nums) + 1)):
        logger.warning("Sequência de capítulos não contígua: %s", nums)
    if expected and len(nums) != expected:
        logger.warning("Esperados %d capítulos, detectados %d.", expected, len(nums))


def _write_index(path: Path, sections: list[Section]) -> None:
    entries, n = [], 0
    for s in sections:
        if s.kind == "front":
            number = "0"
        else:
            n += 1
            number = str(n)
        entries.append(IndexEntry(number, s.title or s.stem, s.subjects, f"{s.stem}_final.md"))
    write_summary(path, entries)
    logger.info("Sumário → %s (%d entrada(s))", path.name, len(entries))


def _convert_section(pdf: pymupdf.Document, pdf_path: Path, pdf_hash: str, section: Section,
                     opts: Options, converter: DoclingConverter) -> bool:
    out_dir = pdf_path.parent
    final_md = out_dir / f"{section.stem}_final.md"
    key = _cache_key(pdf_hash, section, opts.max_pages)
    if not opts.force and _cached(final_md, key):
        logger.info("Pulado (sem mudanças): %s", final_md.name)
        return True

    store = FigureStore(out_dir / f"{section.stem}_img", section.stem)
    store.clear_stale()
    blocks = plan_blocks(pdf, section.start, section.end, opts.max_pages)
    logger.info("%s: págs %d-%d em %d bloco(s).", section.stem, section.start + 1,
                section.end + 1, len(blocks))

    parts, failed = [], 0
    for i, (start, end) in enumerate(blocks, 1):
        try:
            ddoc = converter.convert(pdf_path, start, end)
            crop_to_section(ddoc, section.start, section.start_y if start == section.start else None,
                            section.end, section.end_y if end == section.end else None)
            parts.append(block_to_markdown(ddoc, pdf, store))
            logger.info("  Bloco %d/%d (págs %d-%d) convertido.", i, len(blocks), start + 1, end + 1)
        except Exception as exc:  # um bloco com erro não derruba o PDF inteiro
            failed += 1
            logger.error("  Bloco %d/%d (págs %d-%d) falhou: %s: %s",
                         i, len(blocks), start + 1, end + 1, type(exc).__name__, exc)
    store.remove_dir_if_empty()
    if not parts:
        logger.error("Nenhum conteúdo convertido para %s.", section.stem)
        return False

    body = cut_at_next_section(merge_blocks(parts), section.next_title)
    header = frontmatter(pdf_path.name, section.title, key if not failed else None)
    final_md.write_text(header + body + "\n", encoding="utf-8")
    logger.info("Final → %s (%d figura(s))", final_md.name, store.count)
    return failed == 0


def _cache_key(pdf_hash: str, section: Section, max_pages: int) -> str:
    raw = "|".join([pdf_hash, str(section.start), str(section.end), str(max_pages),
                    section.title or "", section.next_title or "",
                    str(section.start_y), str(section.end_y),
                    __version__, version("docling")])
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def _cached(final_md: Path, key: str) -> bool:
    if not final_md.exists():
        return False
    head = final_md.read_text(encoding="utf-8")[:2000]
    return read_frontmatter(head)[0].get("cache_key") == key


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()
