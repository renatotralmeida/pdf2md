"""Linha de comando ``pdf2md`` (mesmas opções do pdf_to_md_pipeline_v12.py)."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from .plan import parse_range

logger = logging.getLogger("pdf2md")


def setup_logging(level: str) -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")  # console do Windows
    logging.basicConfig(level=getattr(logging, level),
                        format="%(asctime)s [%(levelname)s] %(message)s",
                        datefmt="%Y-%m-%d %H:%M:%S")
    if level != "DEBUG":  # o Docling é muito verboso em INFO
        for name in ("docling", "docling_core", "docling_ibm_models", "httpx", "huggingface_hub"):
            logging.getLogger(name).setLevel(logging.WARNING)


def find_pdfs(root: Path) -> list[Path]:
    if root.is_file():
        return [root] if root.suffix.lower() == ".pdf" else []
    return sorted(p for p in root.rglob("*") if p.is_file() and p.suffix.lower() == ".pdf")


def output_dir_for(pdf: Path, root: Path, output_dir: str | None) -> Path | None:
    """Pasta de saída de um PDF: ``output_dir`` + a subpasta dele dentro de ``root``."""
    if not output_dir:
        return None
    base = Path(output_dir)
    return base / pdf.parent.relative_to(root) if root.is_dir() else base


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="pdf2md", description="Converte PDF em Markdown com "
                                "capítulos, índice e figuras extraídas.")
    p.add_argument("root_dir", help="Pasta (busca .pdf recursivamente) ou um arquivo .pdf")
    p.add_argument("--force", action="store_true",
                   help="Reconverte mesmo que a saída esteja atualizada")
    p.add_argument("--max-pages", type=int, default=None,
                   help="Páginas por bloco enviado ao Docling (padrão: escolhido pela memória livre)")
    p.add_argument("--split-level", default="none", choices=["none", "chapter"],
                   help="none: um .md por PDF; chapter: um .md por capítulo + índice")
    p.add_argument("--toc-crop", help="Páginas do sumário impresso (INÍCIO-FIM), para PDFs sem "
                   "bookmarks; sem ele, o sumário é procurado nas primeiras páginas")
    p.add_argument("--crop", help="Processa só as páginas INÍCIO-FIM (1-based)")
    p.add_argument("--expected-chapters", type=int, default=None,
                   help="Avisa se o nº de capítulos detectados for diferente de N")
    p.add_argument("--output-dir", help="Pasta de saída (padrão: a pasta de cada PDF); com uma "
                   "pasta de entrada, as subpastas são reproduzidas")
    p.add_argument("--log-level", default="INFO", choices=["DEBUG", "INFO", "WARNING", "ERROR"])
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    setup_logging(args.log_level)

    from .models import enable_offline_if_ready
    if enable_offline_if_ready():
        logger.debug("Modelos do Docling no disco: modo offline ligado.")
    from .convert import DoclingConverter
    from .pipeline import Options, process_pdf

    try:
        opts = Options(
            force=args.force,
            max_pages=args.max_pages,
            split_level=args.split_level,
            toc_crop=parse_range(args.toc_crop, "--toc-crop") if args.toc_crop else None,
            crop=parse_range(args.crop, "--crop") if args.crop else None,
            expected_chapters=args.expected_chapters,
        )
        if opts.max_pages is not None and opts.max_pages < 1:
            raise ValueError("--max-pages deve ser >= 1")
    except ValueError as exc:
        logger.error("%s", exc)
        return 2

    root = Path(args.root_dir)
    if not root.exists():
        logger.error("Caminho inválido: %s", root)
        return 2
    pdfs = find_pdfs(root)
    logger.info("Encontrados %d PDF(s).", len(pdfs))
    if len(pdfs) > 1 and (opts.crop or opts.toc_crop):
        logger.warning("--crop/--toc-crop serão aplicados a TODOS os %d PDFs.", len(pdfs))

    converter = DoclingConverter()
    failed = []
    for pdf in pdfs:
        logger.info("Processando: %s", pdf.name)
        try:
            ok = process_pdf(pdf, opts, converter, out_dir=output_dir_for(pdf, root, args.output_dir))
        except Exception as exc:
            logger.error("Exceção em %s: %s: %s", pdf.name, type(exc).__name__, exc)
            ok = False
        if not ok:
            failed.append(pdf.name)
        logger.info("Concluído: %s [%s]", pdf.name, "OK" if ok else "FALHA")
    if failed:
        logger.warning("%d PDF(s) com falha: %s", len(failed), ", ".join(failed))
    logger.info("Pipeline finalizado.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
