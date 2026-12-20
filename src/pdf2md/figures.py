"""Recorte das figuras do PDF e gravação em ``<stem>_img/``."""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path

import pymupdf
from PIL import Image, ImageOps

logger = logging.getLogger(__name__)

MIN_FIGURE_SIDE_PT = 10.0  # descarta ícones e ruído
RENDER_DPI = 200
# Figuras repetidas no cabeçalho/rodapé (ex.: logotipo em toda página): o recorte
# varia alguns pixels de página para página, então a comparação usa uma miniatura
# 64x64 em cinza, sem as margens brancas, contando os pixels muito diferentes.
# Nos PDFs de teste: o mesmo logotipo dá até 25 pixels. Fora do cabeçalho/rodapé
# só se descarta cópia idêntica, porque figuras diferentes podem ficar muito
# parecidas (ex.: dois diagramas de comando que só mudam o código: 17 pixels).
_BAND = 0.10               # faixa de cabeçalho/rodapé: 10% da altura da página
_THUMB = 64
_STRONG_DIFF = 64          # diferença de cinza (0-255) que conta como "muito diferente"
_MAX_STRONG_PIXELS = 50
_MAX_SIZE_DIFF_PX = 6

def bbox_to_rect(bbox, page_height: float) -> pymupdf.Rect:
    """BoundingBox do Docling (qualquer origem) -> Rect do pymupdf (origem no topo)."""
    tl = bbox.to_top_left_origin(page_height=page_height)
    x0, x1 = sorted((tl.l, tl.r))
    y0, y1 = sorted((tl.t, tl.b))
    return pymupdf.Rect(x0, y0, x1, y1)


def render_region(page: pymupdf.Page, rect: pymupdf.Rect, dpi: int = RENDER_DPI) -> pymupdf.Pixmap | None:
    """Renderiza a região em RGB com fundo branco; None se for pequena demais."""
    rect = rect & page.rect
    if rect.is_empty or rect.width < MIN_FIGURE_SIDE_PT or rect.height < MIN_FIGURE_SIDE_PT:
        return None
    pix = page.get_pixmap(clip=rect, dpi=dpi, alpha=False)
    return pix if pix.width > 0 and pix.height > 0 else None


class FigureStore:
    """Grava figuras numeradas (``<base>_img_N.png``) e descarta, dentro de uma
    seção, as cópias idênticas e as repetidas no cabeçalho/rodapé."""

    def __init__(self, img_dir: Path, base: str):
        self.img_dir = img_dir
        self.base = base
        self.count = 0
        self._digests: set[str] = set()
        self._band_thumbs: list[tuple[tuple[int, int], bytes]] = []

    def clear_stale(self) -> None:
        """Remove figuras de uma execução anterior desta mesma seção."""
        if self.img_dir.is_dir():
            for old in self.img_dir.glob(f"{self.base}_img_*.png"):
                old.unlink()

    def add(self, pix: pymupdf.Pixmap, rect: pymupdf.Rect, page_rect: pymupdf.Rect) -> str | None:
        """Grava e devolve o nome do arquivo, ou None se for repetida."""
        png = pix.tobytes("png")
        digest = hashlib.sha256(png).hexdigest()
        if digest in self._digests:
            return None
        in_band = (rect.y1 <= page_rect.y0 + _BAND * page_rect.height
                   or rect.y0 >= page_rect.y1 - _BAND * page_rect.height)
        if in_band:
            thumb = _thumbnail(pix)
            if any(_similar(thumb, seen) for seen in self._band_thumbs):
                return None
            self._band_thumbs.append(thumb)
        self._digests.add(digest)
        self.count += 1
        name = f"{self.base}_img_{self.count}.png"
        self.img_dir.mkdir(parents=True, exist_ok=True)
        (self.img_dir / name).write_bytes(png)
        return name

    def remove_dir_if_empty(self) -> None:
        if self.img_dir.is_dir() and not any(self.img_dir.iterdir()):
            self.img_dir.rmdir()


def _thumbnail(pix: pymupdf.Pixmap) -> tuple[tuple[int, int], bytes]:
    """(tamanho sem margens brancas, miniatura 64x64 em cinza)."""
    img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples).convert("L")
    bbox = ImageOps.invert(img).point(lambda v: 255 if v > 32 else 0).getbbox()
    if bbox:
        img = img.crop(bbox)
    return img.size, img.resize((_THUMB, _THUMB), Image.BILINEAR).tobytes()


def _similar(a: tuple[tuple[int, int], bytes], b: tuple[tuple[int, int], bytes]) -> bool:
    (wa, ha), ta = a
    (wb, hb), tb = b
    if abs(wa - wb) > _MAX_SIZE_DIFF_PX or abs(ha - hb) > _MAX_SIZE_DIFF_PX:
        return False
    return sum(1 for x, y in zip(ta, tb) if abs(x - y) > _STRONG_DIFF) <= _MAX_STRONG_PIXELS
