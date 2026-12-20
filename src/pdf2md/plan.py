"""Planejamento de páginas: intervalo -> seções (capítulos) -> blocos.

Tudo aqui trabalha com índices de página 0-based do PDF original e não chama
o Docling, então pode ser testado sem os modelos.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

import pymupdf

from .toc import Toc

logger = logging.getLogger(__name__)

APPENDIX_TITLE = "Appendix"
FRONT_TITLE = "Pré-capítulo"


@dataclass
class Section:
    """Um trecho do PDF que vira um único ``<stem>_final.md``."""
    stem: str                       # "manual", "manual_ch01", "manual_appendix"
    start: int                      # 0-based, inclusivo
    end: int                        # 0-based, inclusivo
    title: str | None = None        # vai para o frontmatter (section:)
    next_title: str | None = None   # título da seção seguinte (corte de sobreposição)
    subjects: list[str] = field(default_factory=list)  # coluna "Assunto Principal"
    kind: str = "chapter"           # "single" | "front" | "chapter" | "appendix"
    # Corte dentro da página (pt, a partir do topo): na página ``start`` fica só o
    # que está abaixo de ``start_y``; na página ``end``, só o que está acima de ``end_y``.
    start_y: float | None = None
    end_y: float | None = None


def parse_range(text: str, name: str) -> tuple[int, int]:
    """'29-771' -> (29, 771). Páginas 1-based, início <= fim."""
    m = re.fullmatch(r"\s*(\d+)\s*-\s*(\d+)\s*", text)
    if not m:
        raise ValueError(f"{name} inválido: {text!r} (use INÍCIO-FIM, ex.: 29-771)")
    s, e = int(m[1]), int(m[2])
    if s < 1 or s > e:
        raise ValueError(f"{name} inválido: {text!r} (início deve ser >= 1 e <= fim)")
    return s, e


def page_window(total: int, crop: tuple[int, int] | None) -> tuple[int, int]:
    """Intervalo 1-based do usuário -> janela 0-based dentro do PDF."""
    if not crop:
        return 0, total - 1
    s, e = crop[0] - 1, min(crop[1] - 1, total - 1)
    if s > e:
        raise ValueError(f"--crop {crop[0]}-{crop[1]} fora do PDF ({total} páginas)")
    return s, e


def single_section(stem: str, window: tuple[int, int]) -> list[Section]:
    return [Section(stem=stem, start=window[0], end=window[1], kind="single")]


def plan_chapters(toc: Toc, stem: str, window: tuple[int, int]) -> list[Section]:
    """Divide a janela em seções sem perder nenhuma página.

    - Páginas antes do 1º capítulo da janela viram a seção ``<stem>_front``.
    - Um capítulo que começa antes da janela entra recortado no seu início.
    - Com Part 'Appendix' dentro da janela, o último capítulo termina antes
      dela e o apêndice vira ``<stem>_appendix``.
    - Um capítulo que começa no meio da página divide essa página com a seção
      anterior, cortada na altura do título.
    """
    w_start, w_end = window
    appendix_page = toc.appendix_page
    if appendix_page is not None and not (w_start <= appendix_page <= w_end):
        logger.warning("Página do apêndice (%d) fora do intervalo processado; "
                       "o apêndice fica no último capítulo.", appendix_page + 1)
        appendix_page = None
    content_end = appendix_page - 1 if appendix_page is not None else w_end

    chapters = sorted(toc.chapters(), key=lambda e: e.page)
    # capítulos que tocam a janela: começam até content_end e terminam depois de w_start
    selected = []
    for i, ch in enumerate(chapters):
        if ch.page > content_end:
            break
        if i + 1 < len(chapters) and max(ch.page, chapters[i + 1].page - 1) < w_start:
            continue  # termina antes da janela
        selected.append(ch)

    def starts_inside(ch) -> float | None:
        """Altura do corte, se o capítulo começa no meio de uma página da janela."""
        return ch.y if ch.page >= w_start else None

    sections: list[Section] = []
    first = selected[0] if selected else None
    if first and first.page >= w_start and (first.page > w_start or starts_inside(first)):
        cut = starts_inside(first)
        sections.append(Section(stem=f"{stem}_front", start=w_start,
                                end=first.page if cut else first.page - 1, end_y=cut,
                                title=FRONT_TITLE, kind="front"))
    elif not selected and content_end >= w_start:
        sections.append(Section(stem=f"{stem}_front", start=w_start, end=content_end,
                                title=FRONT_TITLE, kind="front"))

    for idx, ch in enumerate(selected):
        start = max(ch.page, w_start)
        end_y = None
        if idx + 1 < len(selected):
            nxt = selected[idx + 1]
            end_y = starts_inside(nxt)
            end = nxt.page if end_y else nxt.page - 1
        else:
            end = content_end
        end = max(start, end)  # sem a altura do título: sobreposição de 1 página
        sections.append(Section(stem=f"{stem}_ch{idx + 1:02d}", start=start, end=end,
                                title=ch.title, subjects=toc.subsections(ch.num),
                                start_y=starts_inside(ch), end_y=end_y))

    if appendix_page is not None:
        sections.append(Section(stem=f"{stem}_appendix", start=appendix_page, end=w_end,
                                title=APPENDIX_TITLE, subjects=list(toc.appendix_titles),
                                kind="appendix"))

    for cur, nxt in zip(sections, sections[1:]):
        cur.next_title = nxt.title
    return sections


# ---------------------------------------------------------------------------
# Blocos
# ---------------------------------------------------------------------------
_CONT_END = re.compile(r"(cont'?d|continued)\s+on\s+(the\s+)?next\s+page\s*$",
                       re.IGNORECASE | re.MULTILINE)
_CONT_START = re.compile(r"(cont'?d|continued)\s+from\s+(the\s+)?previous\s+page",
                         re.IGNORECASE)


def table_continues(text_a: str, text_b: str) -> bool:
    """A tabela da página A continua na página B?"""
    return bool(_CONT_END.search(text_a) and _CONT_START.search(text_b))


def plan_blocks(doc: pymupdf.Document, start: int, end: int, max_pages: int) -> list[tuple[int, int]]:
    """Fatia [start, end] em blocos de até ``max_pages`` páginas. Se uma tabela
    continua na página seguinte, a fronteira avança (o bloco cresce)."""
    if max_pages < 1:
        raise ValueError("--max-pages deve ser >= 1")
    blocks, s = [], start
    while s <= end:
        e = min(s + max_pages - 1, end)
        while e < end and table_continues(doc[e].get_text(), doc[e + 1].get_text()):
            logger.debug("Tabela continua entre as págs %d e %d: bloco estendido.", e + 1, e + 2)
            e += 1
        blocks.append((s, e))
        s = e + 1
    return blocks
