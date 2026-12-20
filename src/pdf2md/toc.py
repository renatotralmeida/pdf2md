"""Extração do sumário (TOC) de um PDF.

Tier 1: bookmarks embutidos (pymupdf ``get_toc``).
Tier 2: parser textual sobre as páginas do sumário impresso (``--toc-crop``).
"""

from __future__ import annotations

import logging
import re
from collections import Counter
from dataclasses import dataclass, field

import pymupdf

logger = logging.getLogger(__name__)

NUMBERED_TITLE_RE = re.compile(r"^(?P<num>\d+(?:\.\d+)*)\.?\s+(?P<title>.+)$")
APPENDIX_RE = re.compile(r"\b(appendix|appendices|apêndices?|anexos?)\b", re.IGNORECASE)
CHAPTER_NUM_RE = re.compile(r"^\d{1,2}$")


@dataclass
class TocEntry:
    num: str    # "1", "1.2", "3.4.1"
    title: str  # título com o número: "1 Module Overview"
    page: int   # índice 0-based da página no PDF original
    y: float | None = None  # começa no meio da página: altura do título (pt, a partir do topo)

    @property
    def level(self) -> int:
        return self.num.count(".") + 1


@dataclass
class Toc:
    entries: list[TocEntry]
    appendix_page: int | None = None              # 0-based
    appendix_titles: list[str] = field(default_factory=list)

    def chapters(self) -> list[TocEntry]:
        return [e for e in self.entries if is_chapter(e.num)]

    def subsections(self, chapter_num: str) -> list[str]:
        return [e.title for e in self.entries
                if e.level == 2 and e.num.split(".")[0] == chapter_num]


def is_chapter(num: str) -> bool:
    """Capítulo = inteiro de 1 a 99, sem pontos."""
    return bool(CHAPTER_NUM_RE.match(num)) and 1 <= int(num) <= 99


# ---------------------------------------------------------------------------
# Tier 1: bookmarks
# ---------------------------------------------------------------------------
def from_bookmarks(doc: pymupdf.Document) -> Toc | None:
    # [[nível, título, página 1-based, destino], ...]
    bookmarks = [b[:3] for b in doc.get_toc(simple=False)]
    destinations = [b[3] for b in doc.get_toc(simple=False)]
    entries = []
    for (_level, raw, page), dest in zip(bookmarks, destinations):
        m = NUMBERED_TITLE_RE.match(raw.strip())
        if m and 1 <= page <= len(doc):
            entry = TocEntry(m["num"], f"{m['num']} {m['title'].strip()}", page - 1)
            if is_chapter(entry.num):
                point = dest.get("to") if isinstance(dest, dict) else None
                # o destino do bookmark vem com origem embaixo; converte para origem no topo
                y = doc[page - 1].rect.height - point.y if point is not None else None
                entry.page, entry.y = locate_start(doc, page - 1, y, entry.title)
            entries.append(entry)
    if not entries:
        return None
    toc = Toc(entries)
    _detect_appendix(bookmarks, toc)
    logger.info("TOC via bookmarks: %d entrada(s) numerada(s).", len(entries))
    return toc


def _detect_appendix(bookmarks: list, toc: Toc) -> None:
    """Part de nível 1 cujo título contém 'Appendix'; coleta os filhos de nível 2."""
    for i, (level, raw, page) in enumerate(bookmarks):
        if level == 1 and APPENDIX_RE.search(raw) and not NUMBERED_TITLE_RE.match(raw.strip()):
            toc.appendix_page = max(0, page - 1)
            for lvl, child, _ in bookmarks[i + 1:]:
                if lvl == 1:
                    break
                if lvl == 2 and child.strip():
                    toc.appendix_titles.append(child.strip())
            logger.info("Apêndice detectado: começa na pág %d, %d subseção(ões).",
                        page, len(toc.appendix_titles))
            return


# ---------------------------------------------------------------------------
# Tier 2: sumário impresso
# ---------------------------------------------------------------------------
_NUM_ONLY = re.compile(r"^\d+(?:\.\d+)*\.?$")
_PAGE_ONLY = re.compile(r"^\d+$")
# Título seguido de pontilhado (ou 2+ espaços) e do número da página.
_LEADER = r"(?:\s*[.·…_]{2,}[\s.·…_]*|\s{2,})"
_TITLE_PAGE = re.compile(rf"^(?P<title>.*[^\W\d_].*?){_LEADER}(?P<page>\d+)$")
_NUM_TITLE_PAGE = re.compile(rf"^(?P<num>\d+(?:\.\d+)*)\.?\s+(?P<title>.*[^\W\d_].*?){_LEADER}(?P<page>\d+)$")


def parse_toc_lines(lines: list[str]) -> list[tuple[str, str, int]]:
    """Reconhece entradas (número, título, página impressa) em três layouts:
    ``num / título / pág`` (3 linhas), ``num / título.... pág`` (2 linhas)
    e ``num título .... pág`` (1 linha)."""
    lines = [ln.strip() for ln in lines if ln.strip()]
    found, i = [], 0
    while i < len(lines):
        a = lines[i]
        b = lines[i + 1] if i + 1 < len(lines) else ""
        c = lines[i + 2] if i + 2 < len(lines) else ""
        if _NUM_ONLY.match(a):
            m2 = _TITLE_PAGE.match(b)
            if m2:
                found.append((a.rstrip("."), _clean_title(m2["title"]), int(m2["page"])))
                i += 2
                continue
            if b and _PAGE_ONLY.match(c) and not _PAGE_ONLY.match(b):
                found.append((a.rstrip("."), _clean_title(b), int(c)))
                i += 3
                continue
        m1 = _NUM_TITLE_PAGE.match(a)
        if m1:
            found.append((m1["num"], _clean_title(m1["title"]), int(m1["page"])))
        i += 1
    return found


def _clean_title(title: str) -> str:
    return re.sub(r"[\s.·…_]+$", "", title).strip()


def from_text(doc: pymupdf.Document, toc_start: int, toc_end: int) -> Toc | None:
    """Parser textual sobre as páginas ``toc_start``..``toc_end`` (1-based)."""
    start, end = max(0, toc_start - 1), min(toc_end - 1, len(doc) - 1)
    if start > end:
        return None
    lines = []
    for i in range(start, end + 1):
        lines.extend(doc[i].get_text().splitlines())
    raw = parse_toc_lines(lines)
    if not raw:
        return None
    offset = _page_offset(doc, raw, skip=range(start, end + 1))
    entries = [TocEntry(num, f"{num} {title}", printed - 1 + offset)
               for num, title, printed in raw if 0 <= printed - 1 + offset < len(doc)]
    entries.sort(key=lambda e: e.page)
    entries = _drop_out_of_sequence(entries)
    for e in entries:
        if is_chapter(e.num):
            e.page, e.y = locate_start(doc, e.page, None, e.title)
    logger.info("Sumário extraído das páginas %d-%d: %d entrada(s), deslocamento de página %+d.",
                toc_start, toc_end, len(entries), offset)
    return Toc(entries) if entries else None


def _drop_out_of_sequence(entries: list[TocEntry]) -> list[TocEntry]:
    """Descarta "capítulos" fora da sequência (ex.: 1, 50, 2, 3 -> 1, 2, 3), que
    vêm de linhas parecidas com o sumário, como listas de tabelas."""
    kept, last = [], 0
    for e in entries:
        if is_chapter(e.num):
            if not last < int(e.num) <= last + 3:
                logger.debug("Entrada fora da sequência descartada: %s (pág %d)", e.title, e.page + 1)
                continue
            last = int(e.num)
        kept.append(e)
    return kept


def _page_offset(doc: pymupdf.Document, raw: list[tuple[str, str, int]], skip: range) -> int:
    """Diferença entre a página impressa e o índice real no PDF, estimada
    procurando o título dos primeiros capítulos perto da página impressa."""
    votes: Counter[int] = Counter()
    deltas = [0] + [d for k in range(1, 60) for d in (k, -k)]
    for num, title, printed in [r for r in raw if is_chapter(r[0])][:5]:
        needle = _norm(title)
        for d in deltas:
            idx = printed - 1 + d
            if idx in skip or not 0 <= idx < len(doc):
                continue
            if needle in _norm(doc[idx].get_text()):
                votes[d] += 1
                break
    return votes.most_common(1)[0][0] if votes else 0


def _norm(text: str) -> str:
    return " ".join(text.lower().split())


# ---------------------------------------------------------------------------
# Capítulo que começa no meio da página
# ---------------------------------------------------------------------------
_MARGIN_BAND = 0.12  # cabeçalho e rodapé corridos ficam nos 12% de cima ou de baixo
_MARGIN_WINDOW = 5   # páginas vizinhas (de cada lado) comparadas
_CUT_SLACK = 2.0     # pt de folga ao comparar alturas


def _block_key(b) -> tuple:
    """Identidade de um bloco: texto com os números trocados (página, versão),
    ou "imagem", e a posição."""
    label = "img" if b[6] == 1 else re.sub(r"\d+", "#", " ".join(b[4].split()))
    return label, round(b[0]), round(b[1]), round(b[3])


def _body_blocks(doc: pymupdf.Document, page_idx: int) -> list:
    """Blocos do corpo da página (texto ou imagem), abaixo do cabeçalho e acima
    do rodapé corridos. Esses são os blocos das margens que se repetem, iguais e
    na mesma posição, em duas ou mais páginas vizinhas; o corpo pode começar logo
    abaixo deles, então uma faixa fixa não serve."""
    page = doc[page_idx]
    height = page.rect.height
    top, bottom = _MARGIN_BAND * height, (1 - _MARGIN_BAND) * height
    seen: Counter = Counter()
    for i in range(max(0, page_idx - _MARGIN_WINDOW), min(len(doc), page_idx + _MARGIN_WINDOW + 1)):
        if doc[i].rotation == page.rotation and doc[i].rect.height == height:
            seen.update({_block_key(b) for b in doc[i].get_text("blocks")
                         if b[3] <= top or b[1] >= bottom})
    running = [k for k, n in seen.items() if n >= 2]
    header_end = max((k[3] for k in running if k[2] < height / 2), default=0)
    footer_start = min((k[2] for k in running if k[2] >= height / 2), default=height)
    return [b for b in page.get_text("blocks")
            if (b[6] == 1 or b[4].strip()) and b[1] >= header_end and b[3] <= footer_start]


def locate_start(doc: pymupdf.Document, page_idx: int, y: float | None,
                 title: str) -> tuple[int, float | None]:
    """Onde o capítulo começa: (página, altura do título a partir do topo, ou
    None se ele começa no topo da página).

    ``y`` vem do bookmark; sem ele, procura o título na página (com e sem o
    número do capítulo). Alguns PDFs apontam o bookmark para o fim do texto da
    página anterior: sem nada do corpo abaixo da altura, o capítulo começa no
    topo da página seguinte. Páginas giradas não são cortadas."""
    page = doc[page_idx]
    if page.rotation:
        return page_idx, None
    if y is None:
        bare = title.split(" ", 1)[-1]
        hits = page.search_for(title) or page.search_for(bare)
        if not hits:
            return page_idx, None
        y = min(r.y0 for r in hits)
    body = _body_blocks(doc, page_idx)
    if page_idx + 1 < len(doc) and body and not any(b[1] >= y - _CUT_SLACK for b in body):
        return page_idx + 1, None
    if not any(b[3] <= y + _CUT_SLACK for b in body):
        return page_idx, None
    return page_idx, y


# ---------------------------------------------------------------------------
def find_toc_pages(doc: pymupdf.Document, max_scan: int = 30) -> tuple[int, int] | None:
    """Procura o sumário impresso nas primeiras páginas: o primeiro trecho de
    páginas seguidas com 5+ linhas no formato "número, título, página". O trecho
    termina antes de uma página onde a numeração dos capítulos recomeça (lista
    de figuras ou de tabelas). Devolve páginas 1-based."""
    run: list[int] = []
    last_chapter = 0
    for i in range(min(max_scan, len(doc))):
        entries = parse_toc_lines(doc[i].get_text().splitlines())
        if len(entries) < 5:
            if run:
                break
            continue
        chapters = [int(num) for num, _, _ in entries if is_chapter(num)]
        if run and chapters and chapters[0] < last_chapter:
            break
        run.append(i)
        last_chapter = max(chapters, default=last_chapter)
    return (run[0] + 1, run[-1] + 1) if run else None


def extract_toc(doc: pymupdf.Document, toc_crop: tuple[int, int] | None) -> Toc | None:
    """Tier 1 (bookmarks) e, se ausentes, Tier 2 (sumário impresso, nas páginas
    de ``--toc-crop`` ou encontrado automaticamente)."""
    toc = from_bookmarks(doc)
    if toc:
        if toc_crop:
            logger.info("--toc-crop ignorado: o PDF tem bookmarks.")
        return toc
    if not toc_crop:
        toc_crop = find_toc_pages(doc)
        if not toc_crop:
            logger.warning("PDF sem bookmarks e sem sumário impresso reconhecível nas primeiras "
                           "páginas: use --toc-crop para indicar as páginas do sumário.")
            return None
        logger.info("Sem bookmarks: sumário impresso encontrado nas páginas %d-%d.", *toc_crop)
    else:
        logger.info("Sem bookmarks: usando parser textual em --toc-crop %d-%d.", *toc_crop)
    return from_text(doc, *toc_crop)
