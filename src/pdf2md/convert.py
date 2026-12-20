"""Conversão de blocos de páginas com o Docling e ligação das figuras."""

from __future__ import annotations

import logging
import re
from pathlib import Path

import pymupdf
from docling_core.types.doc import DoclingDocument, ImageRef, ImageRefMode, PictureItem
from docling_core.types.doc.base import Size

from .figures import RENDER_DPI, FigureStore, bbox_to_rect, render_region

logger = logging.getLogger(__name__)

_TOKEN = "pdf2md-fig-"
_TOKEN_LINK_RE = re.compile(rf"!\[[^\]]*\]\(({_TOKEN}\d+)\)")
_PLACEHOLDER = "<!-- image -->"


class DoclingConverter:
    """Um único DocumentConverter para o lote inteiro: os modelos são
    carregados na primeira conversão e reaproveitados depois."""

    def __init__(self) -> None:
        self._converter = None

    def _get(self):
        if self._converter is None:
            from docling.datamodel.base_models import InputFormat
            from docling.datamodel.pipeline_options import PdfPipelineOptions
            from docling.document_converter import DocumentConverter, PdfFormatOption

            options = PdfPipelineOptions()
            options.do_ocr = False
            options.do_table_structure = True
            options.generate_picture_images = False  # as figuras são recortadas pelo pymupdf
            self._converter = DocumentConverter(
                format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)})
        return self._converter

    def convert(self, pdf_path: Path, start: int, end: int) -> DoclingDocument:
        """Converte as páginas ``start``..``end`` (0-based) do PDF original."""
        result = self._get().convert(str(pdf_path), page_range=(start + 1, end + 1))
        return result.document


_CUT_TOLERANCE_PT = 2.0
_ANCHOR_PT = 12.0  # distância máxima entre a altura do corte e o topo do título
_SAME_COLUMN_PT = 20.0


def crop_to_section(ddoc: DoclingDocument, first_page: int, start_y: float | None,
                    last_page: int, end_y: float | None) -> None:
    """Remove o que pertence à seção vizinha nas páginas compartilhadas com ela:
    na página ``first_page``, o que vem antes do título da seção; na página
    ``last_page``, o título da seção seguinte e o que vem depois dele (páginas
    0-based; alturas em pt, a partir do topo).

    Ver ``_next_section_items`` para a divisão de uma página. Se nenhum item
    estiver na altura do título, corta só pela altura."""
    if start_y is None and end_y is None:
        return
    by_page: dict[int, list[tuple[object, pymupdf.Rect]]] = {}
    for item, _level in ddoc.iterate_items():
        if getattr(item, "prov", None):
            prov = item.prov[0]
            rect = bbox_to_rect(prov.bbox, ddoc.pages[prov.page_no].size.height)
            by_page.setdefault(prov.page_no - 1, []).append((item, rect))

    drop: list = []
    if start_y is not None:
        items = by_page.get(first_page, [])
        nxt = _next_section_items(items, start_y)
        drop += [it for i, (it, _) in enumerate(items) if i not in nxt]
    if end_y is not None:
        items = by_page.get(last_page, [])
        nxt = _next_section_items(items, end_y)
        drop += [it for i, (it, _) in enumerate(items) if i in nxt and it not in drop]
    if drop:
        ddoc.delete_items(node_items=drop)


def _next_section_items(items: list[tuple[object, pymupdf.Rect]], y: float) -> set[int]:
    """Índices (na ordem de leitura do Docling) dos itens da página que pertencem
    à seção cujo título está na altura ``y``.

    Pertence à seção o título e o que vem depois dele na ordem de leitura, o que
    acerta páginas de duas colunas. Exceção: um item que vem depois mas fica todo
    acima do título só pertence à seção se a coluna dele continua abaixo do
    título (texto que flui de uma coluna para a outra); senão é um quadro ou
    tabela da seção anterior posto ao lado."""
    near = [(abs(r.y0 - y), i) for i, (_, r) in enumerate(items) if abs(r.y0 - y) <= _ANCHOR_PT]
    if not near:
        return {i for i, (_, r) in enumerate(items) if r.y0 >= y - _CUT_TOLERANCE_PT}
    pos = min(near)[1]
    title_top = items[pos][1].y0
    after = range(pos, len(items))
    below = [items[i][1] for i in after if items[i][1].y0 >= title_top - _CUT_TOLERANCE_PT]
    return {i for i in after
            if items[i][1].y1 > title_top
            or any(abs(r.x0 - items[i][1].x0) <= _SAME_COLUMN_PT for r in below)}


def block_to_markdown(ddoc: DoclingDocument, pdf: pymupdf.Document, store: FigureStore) -> str:
    """Markdown do bloco com cada figura ligada ao seu próprio item do Docling.

    Cada PictureItem recebe um identificador único como URI; depois da exportação,
    o identificador é trocado pelo link real. Figuras descartadas (pequenas, sem
    posição ou repetidas) não deslocam as demais.
    """
    links: dict[str, str] = {}
    for item, _level in ddoc.iterate_items():
        if not isinstance(item, PictureItem):
            continue
        item.image = None
        if not item.prov:
            continue
        prov = item.prov[0]
        page_idx = prov.page_no - 1
        if not 0 <= page_idx < len(pdf):
            continue
        page = pdf[page_idx]
        rect = bbox_to_rect(prov.bbox, page.rect.height)
        pix = render_region(page, rect)
        if pix is None:
            continue
        name = store.add(pix, rect, page.rect)
        if name is None:
            logger.debug("Figura repetida descartada (pág %d).", prov.page_no)
            continue
        token = f"{_TOKEN}{len(links)}"
        item.image = ImageRef(mimetype="image/png", dpi=RENDER_DPI,
                              size=Size(width=pix.width, height=pix.height), uri=Path(token))
        alt = _alt_text(item.caption_text(ddoc), prov.page_no)
        links[token] = f"![{alt}](./{store.img_dir.name}/{name})"

    md = ddoc.export_to_markdown(image_mode=ImageRefMode.REFERENCED)
    md = _TOKEN_LINK_RE.sub(lambda m: links[m[1]], md)
    return md.replace(_PLACEHOLDER, "")


def _alt_text(caption: str | None, page_no: int) -> str:
    alt = " ".join((caption or "").split()).replace("]", ")")
    return alt or f"Figure page {page_no}"
