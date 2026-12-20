"""Modelos do Docling: download (``pdf2md-models``) e modo offline automático."""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

logger = logging.getLogger(__name__)

# Repositórios do Hugging Face usados com as opções do pdf2md (sem OCR).
MODEL_REPOS = ("docling-project/docling-layout-heron", "docling-project/docling-models")


def hf_cache_dir() -> Path:
    """Pasta de cache do Hugging Face, sem importar o huggingface_hub."""
    if os.environ.get("HF_HUB_CACHE"):
        return Path(os.environ["HF_HUB_CACHE"])
    home = os.environ.get("HF_HOME") or os.path.join(
        os.environ.get("XDG_CACHE_HOME") or os.path.join(Path.home(), ".cache"), "huggingface")
    return Path(home) / "hub"


def models_present() -> bool:
    cache = hf_cache_dir()
    return all((cache / f"models--{repo.replace('/', '--')}" / "snapshots").is_dir()
               for repo in MODEL_REPOS)


def enable_offline_if_ready() -> bool:
    """Liga o modo offline do Hugging Face quando os modelos já estão no disco,
    para nenhuma execução tentar a internet. Precisa rodar antes de importar o
    Docling. Respeita um HF_HUB_OFFLINE já definido."""
    if "HF_HUB_OFFLINE" in os.environ:
        return os.environ["HF_HUB_OFFLINE"] not in ("", "0")
    if models_present():
        os.environ["HF_HUB_OFFLINE"] = "1"
        return True
    return False


def download_models() -> None:
    """Baixa os modelos carregando o pipeline do Docling uma vez, com as mesmas
    opções da conversão: assim vêm exatamente as versões que ela usa."""
    from docling.datamodel.base_models import InputFormat

    from .convert import DoclingConverter

    DoclingConverter()._get().initialize_pipeline(InputFormat.PDF)


def main(argv: list[str] | None = None) -> int:
    from .cli import setup_logging

    setup_logging("INFO")
    os.environ.pop("HF_HUB_OFFLINE", None)  # o download precisa da internet
    logger.info("Baixando os modelos do Docling para %s (cerca de 500 MB)...", hf_cache_dir())
    try:
        download_models()
    except Exception as exc:  # rede, disco, permissão
        logger.error("Falha ao baixar os modelos: %s: %s", type(exc).__name__, exc)
        return 1
    logger.info("Modelos prontos. O pdf2md passa a rodar sem internet.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
