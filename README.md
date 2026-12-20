# pdf2md

Converte arquivos `.pdf` em `.md` com o [Docling](https://github.com/docling-project/docling), extraindo as figuras e ligando cada uma ao seu lugar no texto. Divide documentos longos em capítulos, com um índice. Roda localmente, sem internet depois de instalado, pela linha de comando ou por um agente de IA via [MCP](https://modelcontextprotocol.io).

## Instalação

Um comando instala tudo: o [uv](https://docs.astral.sh/uv/) (se faltar), o Python 3.12 (se faltar), o pdf2md com todas as dependências num ambiente isolado e os modelos do Docling (cerca de 500 MB).

**Linux**

```bash
curl -LsSf https://raw.githubusercontent.com/renatotralmeida/pdf2md/main/install.sh | bash
```

**Windows 11** (PowerShell)

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://raw.githubusercontent.com/renatotralmeida/pdf2md/main/install.ps1 | iex"
```

Os comandos `pdf2md`, `pdf2md-split-md`, `pdf2md-mcp` e `pdf2md-models` ficam no PATH (abra um novo terminal depois de instalar). No Linux, o PyTorch instalado é a versão só para CPU, sem os vários GB de bibliotecas CUDA; no Windows, a versão padrão já é só para CPU. No Linux, o script também instala a `libglib2.0-0` pelo `apt`, se faltar.

Sem os scripts, com o uv já instalado:

```bash
uv tool install --python 3.12 git+https://github.com/renatotralmeida/pdf2md
pdf2md-models
```

Atualizar: `uv tool upgrade pdf2md`. Remover: `uv tool uninstall pdf2md`.

### Sem internet

Depois de instalado, o pdf2md não acessa a rede: com os modelos no disco, ele liga sozinho o modo offline do Hugging Face. Os modelos ficam em `~/.cache/huggingface/hub` (ou na pasta de `HF_HOME`) e podem ser copiados para uma máquina sem rede. Para instalar numa máquina que nunca tem internet, baixe os pacotes numa máquina com rede (`uv pip download` ou `pip download`) e instale a partir dessa pasta.

## Uso com agentes de IA (MCP)

Registre o servidor no harness:

| Harness | Configuração |
|---|---|
| Claude Code | `claude mcp add pdf2md -- pdf2md-mcp` |
| Claude Desktop e outros clientes com arquivo JSON | `{"mcpServers": {"pdf2md": {"command": "pdf2md-mcp"}}}` |

O servidor usa o transporte stdio: o harness o inicia como processo local e nada fica exposto na rede.

| Ferramenta | O que faz |
|---|---|
| `inspect_pdf(pdf_path, page_range?, toc_pages?)` | Páginas, origem do sumário, capítulos e os arquivos que a divisão geraria, sem converter (segundos) |
| `start_conversion(pdf_path, split_by_chapter=false, page_range?, output_dir?, force=false, toc_pages?)` | Inicia a conversão em segundo plano e devolve um `job_id` |
| `get_conversion_status(job_id)` | Status (`queued`, `running`, `done`, `failed`, `cancelled`), seção e bloco atuais; ao fim, os `.md` gerados, figuras, avisos e erros |
| `cancel_conversion(job_id)` | Cancela; em andamento, para ao fim do bloco atual |
| `split_markdown(markdown_path, output_dir?, force=false)` | Divide um `.md` pronto em capítulos, sem apagar o original |

`pdf_path` aceita um arquivo ou uma pasta (busca `.pdf` nas subpastas). As conversões rodam uma por vez, porque o Docling usa toda a CPU; a conversão leva de 2 a 4 s por página. O tamanho do bloco é escolhido pela memória livre, e o sumário impresso de PDFs sem marcadores é encontrado sozinho (`toc_pages` só é preciso se essa busca falhar). O log do servidor fica em `~/.pdf2md/pdf2md-mcp.log`.

## `pdf2md`: linha de comando

```bash
pdf2md <pasta-ou-arquivo.pdf> [opções]
```

| Opção | Padrão | Descrição |
|---|---|---|
| `root_dir` | — | Pasta (busca `.pdf` recursivamente) ou um arquivo `.pdf` |
| `--split-level {none,chapter}` | `none` | `chapter`: um `.md` por capítulo + índice |
| `--crop S-E` | — | Processa só as páginas S a E (a partir de 1) |
| `--output-dir DIR` | pasta do PDF | Pasta de saída; com uma pasta de entrada, as subpastas são reproduzidas |
| `--force` | off | Reconverte mesmo que a saída esteja atualizada |
| `--toc-crop S-E` | automático | Páginas do sumário impresso, para PDFs sem bookmarks, se a busca automática falhar |
| `--max-pages N` | pela memória | Páginas por bloco enviado ao Docling (2 a 10 conforme a RAM livre) |
| `--expected-chapters N` | — | Avisa se o nº de capítulos detectados for diferente de N |
| `--log-level` | `INFO` | `DEBUG`, `INFO`, `WARNING` ou `ERROR` |

As opções são as mesmas do antigo `pdf_to_md_pipeline_v12.py`, com os mesmos nomes de saída.

### Saída

Com `--split-level none`:

```
manual.pdf
manual_final.md        ← frontmatter YAML + texto
manual_img/manual_img_1.png …
```

Com `--split-level chapter`:

```
manual_ch00_summary.md        ← índice: Nº | Capítulo | Assunto Principal | Link
manual_front_final.md         ← páginas antes do 1º capítulo (se houver)
manual_ch01_final.md + manual_ch01_img/
…
manual_appendix_final.md + manual_appendix_img/   ← se houver Part "Appendix"
```

- **Capítulos:** vêm dos bookmarks do PDF (títulos `N Título`, N de 1 a 99). Sem bookmarks, vêm do sumário impresso, encontrado nas primeiras páginas ou indicado em `--toc-crop`; o deslocamento entre a página impressa e a página real é calculado sozinho.
- **Capítulo no meio da página:** a página é dividida entre os dois capítulos no título, seguindo a ordem de leitura do Docling, o que funciona em páginas de duas colunas. Páginas giradas (ex.: esquemas em paisagem) não são divididas.
- **Intervalo:** com `--crop`, todas as páginas do intervalo são convertidas. Um capítulo que começa antes do intervalo entra recortado.
- **Cache:** cada `_final.md` guarda um `cache_key` no frontmatter. Uma nova execução só reconverte a seção se o PDF, o intervalo de páginas ou as versões do pdf2md e do Docling mudarem.
- **Figuras:** recortadas do PDF a 200 DPI. Figuras menores que 10 pt, cópias idênticas e figuras repetidas no cabeçalho ou rodapé (ex.: logotipo) são descartadas, sem deslocar as outras.

## `pdf2md-split-md`: dividir um `.md` pronto em capítulos

```bash
pdf2md-split-md manual_final.md [--img-dir DIR] [--output-dir DIR] [--force] [--keep-source]
```

Detecta os capítulos pelos títulos numerados (`# 1 Título`), copia as imagens de cada capítulo para `<stem>_chNN_img/` e gera o mesmo `_ch00_summary.md`. **Sem `--keep-source`, o `.md` original é apagado** (como no v1). A ferramenta MCP `split_markdown` nunca apaga o original.

## Desenvolvimento

```bash
git clone https://github.com/renatotralmeida/pdf2md
cd pdf2md
uv sync --extra dev
uv run pytest
```

Os testes usam PDFs sintéticos e um conversor falso, então rodam em segundos e não precisam dos modelos do Docling. O GitHub Actions roda os testes no Ubuntu e no Windows a cada push.

## Licença

GNU Affero General Public License v3.0 (AGPL-3.0). Veja [LICENSE](LICENSE). A licença acompanha a do PyMuPDF, uma das dependências.
