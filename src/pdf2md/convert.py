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
