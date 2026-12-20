# Instala o pdf2md no Windows: uv, pdf2md e os modelos do Docling.
# Uso: powershell -ExecutionPolicy ByPass -c "irm https://raw.githubusercontent.com/renatotralmeida/pdf2md/main/install.ps1 | iex"
#      ou, dentro de um clone do repositório: .\install.ps1
$ErrorActionPreference = "Stop"

$repo = if ($env:PDF2MD_REPO) { $env:PDF2MD_REPO } else { "git+https://github.com/renatotralmeida/pdf2md" }
if ($PSScriptRoot -and (Test-Path (Join-Path $PSScriptRoot "pyproject.toml"))) {
    if (Select-String -Path (Join-Path $PSScriptRoot "pyproject.toml") -Pattern '^name = "pdf2md"' -Quiet) {
        $repo = $PSScriptRoot   # rodando de dentro de um clone
    }
}

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Host "Instalando o uv..."
    powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
    $env:Path = "$HOME\.local\bin;$env:Path"
}

Write-Host "Instalando o pdf2md de $repo ..."
uv tool install --force --python 3.12 $repo
if ($LASTEXITCODE -ne 0) { throw "Falha ao instalar o pdf2md." }
uv tool update-shell | Out-Null
$env:Path = "$(uv tool dir --bin);$env:Path"

Write-Host "Baixando os modelos do Docling (cerca de 500 MB)..."
pdf2md-models
if ($LASTEXITCODE -ne 0) { throw "Falha ao baixar os modelos." }

Write-Host @'

Pronto. Comandos instalados: pdf2md, pdf2md-split-md, pdf2md-mcp e pdf2md-models.
Abra um novo terminal para que eles entrem no PATH.

Para usar com um agente de IA via MCP:
  Claude Code:     claude mcp add pdf2md -- pdf2md-mcp
  Outros clientes: {"mcpServers": {"pdf2md": {"command": "pdf2md-mcp"}}}
'@
