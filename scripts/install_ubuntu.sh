#!/usr/bin/env bash
# Cria o .venv do pdf2md no Ubuntu e instala as dependências.
# Pré-requisito (uma vez): sudo apt-get install -y python3.12-venv libglib2.0-0
set -euo pipefail
cd "$(dirname "$0")/.."

PY="${PYTHON:-python3.12}"
"$PY" -m venv .venv
.venv/bin/python -m pip install --upgrade pip

# Sem GPU NVIDIA: torch só para CPU (evita baixar vários GB de bibliotecas CUDA).
if ! command -v nvidia-smi >/dev/null 2>&1; then
    .venv/bin/python -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu
fi

.venv/bin/python -m pip install -e ".[dev]"
.venv/bin/python -m pytest -q
echo "Pronto. Uso: .venv/bin/pdf2md <pasta-ou-arquivo.pdf> [opções]"
