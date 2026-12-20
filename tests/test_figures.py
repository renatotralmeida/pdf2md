"""Figuras: cada imagem fica no lugar da sua própria figura (bug B1 do v12)."""
import pymupdf
from docling_core.types.doc import BoundingBox, CoordOrigin, DocItemLabel, DoclingDocument, ProvenanceItem, Size

from pdf2md.convert import block_to_markdown
from pdf2md.figures import FigureStore, render_region

RED, BLUE, GREEN = (1, 0, 0), (0, 0, 1), (0, 0.6, 0)
A = (50, 200, 250, 300)            # vermelho, meio da página
TINY = (300, 400, 305, 405)        # pequeno demais: descartado
C = (50, 450, 250, 550)            # azul
LOGO = (400, 20, 550, 60)          # verde, no cabeçalho
LOGO_P2 = (400.3, 19.6, 550.6, 61.1)  # o mesmo logotipo na pág 2, recorte um pouco diferente


def draw(page, rect, color):
    page.draw_rect(pymupdf.Rect(rect), color=color, fill=color)


def build():
    pdf = pymupdf.open()
    p1 = pdf.new_page(width=595, height=842)
    draw(p1, A, RED)
    draw(p1, C, BLUE)
    draw(p1, LOGO, GREEN)
    p2 = pdf.new_page(width=595, height=842)
    draw(p2, A, RED)                # cópia idêntica de A na pág 2
    draw(p2, (400, 20, 550, 60), GREEN)

    ddoc = DoclingDocument(name="t")
    ddoc.add_page(page_no=1, size=Size(width=595, height=842))
    ddoc.add_page(page_no=2, size=Size(width=595, height=842))

    def pic(rect, page_no=1):
        l, t, r, b = rect
        ddoc.add_picture(prov=ProvenanceItem(
            page_no=page_no, charspan=(0, 0),
            bbox=BoundingBox(l=l, t=t, r=r, b=b, coord_origin=CoordOrigin.TOPLEFT)))

    for i, (rect, page_no) in enumerate([(LOGO, 1), (A, 1), (TINY, 1), (C, 1), (LOGO_P2, 2), (A, 2)]):
        ddoc.add_text(label=DocItemLabel.TEXT, text=f"P{i}")
        pic(rect, page_no)
    ddoc.add_text(label=DocItemLabel.TEXT, text="FIM")
    return pdf, ddoc


def test_figuras_descartadas_nao_deslocam_as_demais(tmp_path):
    pdf, ddoc = build()
    store = FigureStore(tmp_path / "m_img", "m")
    md = block_to_markdown(ddoc, pdf, store)
    lines = [ln for ln in md.splitlines() if ln.strip()]
    assert lines == [
        "P0", "![Figure page 1](./m_img/m_img_1.png)",   # logotipo
        "P1", "![Figure page 1](./m_img/m_img_2.png)",   # A
        "P2",                                            # TINY descartada
        "P3", "![Figure page 1](./m_img/m_img_3.png)",   # C
        "P4",                                            # logotipo repetido descartado
        "P5",                                            # cópia idêntica de A descartada
        "FIM",
    ]
    assert sorted(p.name for p in (tmp_path / "m_img").iterdir()) == ["m_img_1.png", "m_img_2.png", "m_img_3.png"]


def test_cores_corretas_em_cada_arquivo(tmp_path):
    pdf, ddoc = build()
    block_to_markdown(ddoc, pdf, FigureStore(tmp_path / "m_img", "m"))
    mid = lambda name: (lambda px: px.pixel(px.width // 2, px.height // 2))(
        pymupdf.Pixmap(str(tmp_path / "m_img" / name)))
    assert mid("m_img_2.png") == (255, 0, 0)
    assert mid("m_img_3.png") == (0, 0, 255)


def test_figuras_parecidas_fora_do_cabecalho_sao_mantidas(tmp_path):
    # dois "diagramas" iguais exceto por um detalhe, no meio da página
    pdf = pymupdf.open()
    page = pdf.new_page(width=595, height=842)
    r1, r2 = pymupdf.Rect(50, 200, 250, 300), pymupdf.Rect(50, 400, 250, 500)
    for r in (r1, r2):
        page.draw_rect(r, color=(0, 0, 0), width=2)
    page.draw_rect(pymupdf.Rect(60, 210, 70, 220), color=(0, 0, 0), fill=(0, 0, 0))
    store = FigureStore(tmp_path / "m_img", "m")
    assert store.add(render_region(page, r1), r1, page.rect) == "m_img_1.png"
    assert store.add(render_region(page, r2), r2, page.rect) == "m_img_2.png"


def test_clear_stale_remove_so_figuras_da_secao(tmp_path):
    d = tmp_path / "m_img"
    d.mkdir()
    (d / "m_img_9.png").write_bytes(b"x")
    (d / "outro.txt").write_text("manter")
    FigureStore(d, "m").clear_stale()
    assert [p.name for p in d.iterdir()] == ["outro.txt"]
