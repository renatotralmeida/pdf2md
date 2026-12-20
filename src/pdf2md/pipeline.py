"""Orquestração da conversão de um PDF."""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from importlib.metadata import version
from pathlib import Path

import psutil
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
    max_pages: int | None = None              # None: escolhido pela RAM livre
    split_level: str = "none"                 # "none" | "chapter"
    toc_crop: tuple[int, int] | None = None   # 1-based
    crop: tuple[int, int] | None = None       # 1-based
    expected_chapters: int | None = None


@dataclass
class PdfResult:
    ok: bool = True
    files: list[Path] = field(default_factory=list)   # .md gerados (inclui o índice)
    figures: int = 0

    def __bool__(self) -> bool:
        return self.ok


# Progresso: recebe eventos {"event": "section"|"block", ...}. Para cancelar a
# conversão, o callback levanta uma exceção, que é propagada.
Progress = Callable[[dict], None]

# Medido no ESP32 TRM: os modelos ocupam ~1 GB e cada página do bloco soma até
# ~100 MB no pico. Blocos maiores que 10 páginas não ficaram mais rápidos.
_RESERVED_MB = 1536
_MB_PER_PAGE = 100
_MIN_BLOCK, _MAX_BLOCK = 2, 10


def auto_block_pages(available_mb: float | None = None) -> int:
    """Páginas por bloco que cabem na RAM livre."""
    if available_mb is None:
        available_mb = psutil.virtual_memory().available / 2**20
    pages = int((available_mb - _RESERVED_MB) // _MB_PER_PAGE)
    return max(_MIN_BLOCK, min(_MAX_BLOCK, pages))


def process_pdf(pdf_path: Path, opts: Options, converter: DoclingConverter,
                out_dir: Path | None = None, progress: Progress | None = None) -> PdfResult:
    """Converte um PDF. A saída vai para ``out_dir`` (padrão: a pasta do PDF)."""
    out_dir = out_dir or pdf_path.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    max_pages = opts.max_pages or auto_block_pages()
    if not opts.max_pages:
        logger.info("Blocos de até %d página(s), pela memória livre.", max_pages)
    result = PdfResult()
    with pymupdf.open(pdf_path) as pdf:
        window = page_window(len(pdf), opts.crop)
        sections = _plan_sections(pdf, pdf_path, opts, window, out_dir, result)
        pdf_hash = _file_sha256(pdf_path)
        for n, section in enumerate(sections, 1):
            if progress:
                progress({"event": "section", "section": section.stem, "index": n,
                          "total": len(sections)})
            if not _convert_section(pdf, pdf_path, pdf_hash, section, opts, converter,
                                    max_pages, out_dir, result, progress):
                result.ok = False
    return result


def _plan_sections(pdf: pymupdf.Document, pdf_path: Path, opts: Options,
                   window: tuple[int, int], out_dir: Path, result: PdfResult) -> list[Section]:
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
    index = out_dir / f"{stem}_ch00_summary.md"
    _write_index(index, sections)
    result.files.append(index)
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
                     opts: Options, converter: DoclingConverter, max_pages: int, out_dir: Path,
                     result: PdfResult, progress: Progress | None) -> bool:
    final_md = out_dir / f"{section.stem}_final.md"
    img_dir = out_dir / f"{section.stem}_img"
    key = _cache_key(pdf_hash, section)
    if not opts.force and _cached(final_md, key):
        logger.info("Pulado (sem mudanças): %s", final_md.name)
        result.files.append(final_md)
        result.figures += len(list(img_dir.glob("*.png"))) if img_dir.is_dir() else 0
        return True

    store = FigureStore(img_dir, section.stem)
    store.clear_stale()
    blocks = plan_blocks(pdf, section.start, section.end, max_pages)
    logger.info("%s: págs %d-%d em %d bloco(s).", section.stem, section.start + 1,
                section.end + 1, len(blocks))

    parts, failed = [], 0
    for i, (start, end) in enumerate(blocks, 1):
        if progress:
            progress({"event": "block", "section": section.stem, "index": i, "total": len(blocks),
                      "pages": (start + 1, end + 1)})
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
    result.files.append(final_md)
    result.figures += store.count
    logger.info("Final → %s (%d figura(s))", final_md.name, store.count)
    return failed == 0


def _cache_key(pdf_hash: str, section: Section) -> str:
    # o tamanho do bloco fica de fora: é ajuste de memória, e com o modo
    # automático varia de uma máquina (ou execução) para outra
    raw = "|".join([pdf_hash, str(section.start), str(section.end),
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
