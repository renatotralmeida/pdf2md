#!/usr/bin/env bash
# Instala o pdf2md no Linux: uv, pdf2md (com PyTorch só para CPU) e os modelos do Docling.
# Uso: curl -LsSf https://raw.githubusercontent.com/renatotralmeida/pdf2md/main/install.sh | bash
#      ou, dentro de um clone do repositório: ./install.sh
set -euo pipefail

REPO="${PDF2MD_REPO:-git+https://github.com/renatotralmeida/pdf2md}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" 2>/dev/null && pwd || true)"
if [ -n "$HERE" ] && [ -f "$HERE/pyproject.toml" ] && grep -q '^name = "pdf2md"' "$HERE/pyproject.toml"; then
    REPO="$HERE"   # rodando de dentro de um clone
fi

# Biblioteca de sistema usada pelo Docling (OpenCV)
if command -v ldconfig >/dev/null 2>&1 && ! ldconfig -p | grep -q libgthread-2.0; then
    if command -v apt-get >/dev/null 2>&1; then
        echo "Instalando libglib2.0-0 (pede a senha do sudo)..."
        sudo apt-get install -y libglib2.0-0
    else
        echo "Aviso: instale a GLib 2.0 (libgthread-2.0) pelo gerenciador de pacotes." >&2
    fi
fi

if ! command -v uv >/dev/null 2>&1; then
    echo "Instalando o uv..."
    curl -LsSf https://astral.sh/uv/install.sh | sh
    export PATH="$HOME/.local/bin:$PATH"
fi

echo "Instalando o pdf2md de $REPO ..."
uv tool install --force --python 3.12 "$REPO"
uv tool update-shell >/dev/null 2>&1 || true
export PATH="$(uv tool dir --bin):$PATH"

echo "Baixando os modelos do Docling (cerca de 500 MB)..."
pdf2md-models

cat <<'EOF'

Pronto. Comandos instalados: pdf2md, pdf2md-split-md, pdf2md-mcp e pdf2md-models.
Abra um novo terminal para que eles entrem no PATH.

Para usar com um agente de IA via MCP:
  Claude Code:     claude mcp add pdf2md -- pdf2md-mcp
  Outros clientes: {"mcpServers": {"pdf2md": {"command": "pdf2md-mcp"}}}
EOF
