"""Servidor MCP ``pdf2md-mcp``: expõe a conversão como ferramentas para um agente.

As conversões rodam em segundo plano, uma por vez (o Docling usa toda a CPU),
e o agente acompanha cada uma pelo ``job_id``.
"""

from __future__ import annotations

import logging
import queue
import sys
import threading
import time
import uuid
from dataclasses import dataclass, field
from functools import wraps
from logging.handlers import RotatingFileHandler
from pathlib import Path

logger = logging.getLogger("pdf2md.mcp")

LOG_FILE = Path.home() / ".pdf2md" / "pdf2md-mcp.log"
INSTRUCTIONS = """\
Converte PDF em Markdown localmente, com figuras extraídas e divisão opcional em capítulos.
Fluxo: inspect_pdf para ver páginas e capítulos; start_conversion para iniciar (devolve um
job_id na hora); get_conversion_status até o status ser done, failed ou cancelled; depois
leia os .md pelos caminhos devolvidos. Conversões levam de 2 a 4 s por página na CPU.
Use caminhos absolutos."""


class JobCancelled(Exception):
    pass


@dataclass
class Job:
    id: str
    pdfs: list[Path]
    root: Path
    options: object                      # pipeline.Options
    output_dir: str | None
    status: str = "queued"               # queued | running | done | failed | cancelled
    created: float = field(default_factory=time.time)
    started: float | None = None
    finished: float | None = None
    pdfs_done: int = 0
    current_pdf: str | None = None
    section: dict | None = None          # {"name", "index", "total"}
    block: dict | None = None            # {"index", "total", "pages"}
    files: list[str] = field(default_factory=list)
    figures: int = 0
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    cancel_requested: bool = False

    def summary(self, queue_position: int | None = None) -> dict:
        now = self.finished or time.time()
        info = {
            "job_id": self.id,
            "status": self.status,
            "pdfs_total": len(self.pdfs),
            "pdfs_done": self.pdfs_done,
            "elapsed_seconds": round(now - self.started) if self.started else 0,
            "markdown_files": self.files,
            "figures": self.figures,
            "warnings": self.warnings[-50:],
            "errors": self.errors,
        }
        if queue_position is not None:
            info["queue_position"] = queue_position
        if self.status == "running":
            info["current_pdf"] = self.current_pdf
            info["current_section"] = self.section
            info["current_block"] = self.block
        return info


class JobManager:
    """Fila de conversões atendida por uma única thread."""

    def __init__(self, converter_factory=None):
        self._jobs: dict[str, Job] = {}
        self._queue: queue.Queue[Job] = queue.Queue()
        self._lock = threading.Lock()
        self._converter = None
        self._converter_factory = converter_factory
        self._current: Job | None = None
        self._worker = threading.Thread(target=self._run, name="pdf2md-worker", daemon=True)
        self._worker.start()
        logging.getLogger("pdf2md").addHandler(_JobLogHandler(self))

    def submit(self, job: Job) -> int:
        with self._lock:
            self._jobs[job.id] = job
            position = sum(j.status == "queued" for j in self._jobs.values())
        self._queue.put(job)
        return position

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)

    def queue_position(self, job: Job) -> int | None:
        if job.status != "queued":
            return None
        with self._lock:
            queued = sorted((j for j in self._jobs.values() if j.status == "queued"),
                            key=lambda j: j.created)
        return queued.index(job) + 1

    def cancel(self, job: Job) -> None:
        job.cancel_requested = True
        if job.status == "queued":
            job.status, job.finished = "cancelled", time.time()

    def wait(self, job: Job, timeout: float) -> bool:
        """Para testes: espera a tarefa terminar."""
        end = time.time() + timeout
        while job.status in ("queued", "running") and time.time() < end:
            time.sleep(0.05)
        return job.status not in ("queued", "running")

    def _run(self) -> None:
        while True:
            job = self._queue.get()
            if job.status == "cancelled":
                continue
            self._current = job
            try:
                self._execute(job)
            except Exception as exc:  # erro inesperado: a fila continua
                job.errors.append(f"{type(exc).__name__}: {exc}")
                job.status = "failed"
            finally:
                job.finished = time.time()
                job.section = job.block = job.current_pdf = None
                self._current = None

    def _execute(self, job: Job) -> None:
        from .cli import output_dir_for
        from .pipeline import process_pdf

        job.status, job.started = "running", time.time()
        if self._converter is None:
            if self._converter_factory:
                self._converter = self._converter_factory()
            else:
                from .convert import DoclingConverter
                self._converter = DoclingConverter()

        def progress(event: dict) -> None:
            if job.cancel_requested:
                raise JobCancelled
            if event["event"] == "section":
                job.section = {"name": event["section"], "index": event["index"],
                               "total": event["total"]}
                job.block = None
            else:
                job.block = {"index": event["index"], "total": event["total"],
                             "pages": f"{event['pages'][0]}-{event['pages'][1]}"}

        failed = False
        for pdf in job.pdfs:
            job.current_pdf = str(pdf)
            try:
                result = process_pdf(pdf, job.options, self._converter,
                                     out_dir=output_dir_for(pdf, job.root, job.output_dir),
                                     progress=progress)
            except JobCancelled:
                job.status = "cancelled"
                return
            except Exception as exc:
                job.errors.append(f"{pdf.name}: {type(exc).__name__}: {exc}")
                failed = True
            else:
                job.files += [str(p.resolve()) for p in result.files]
                job.figures += result.figures
                if not result.ok:
                    job.errors.append(f"{pdf.name}: um ou mais blocos falharam (veja warnings)")
                    failed = True
            job.pdfs_done += 1
        job.status = "failed" if failed else "done"


class _JobLogHandler(logging.Handler):
    """Copia avisos e erros do pdf2md para a tarefa em andamento."""

    def __init__(self, manager: JobManager):
        super().__init__(level=logging.WARNING)
        self.manager = manager

    def emit(self, record: logging.LogRecord) -> None:
        job = self.manager._current
        if job is not None and record.thread == self.manager._worker.ident:
            job.warnings.append(record.getMessage().strip())


# ---------------------------------------------------------------------------
# Ferramentas
# ---------------------------------------------------------------------------
def _user_errors(fn):
    """Erros de entrada (ValueError) chegam ao agente com a mensagem, como ToolError."""
    from mcp.server.mcpserver.exceptions import ToolError

    @wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except ValueError as exc:
            raise ToolError(str(exc)) from exc
    return wrapper


def _range(text: str | None, name: str) -> tuple[int, int] | None:
    from .plan import parse_range
    return parse_range(text, name) if text else None


def inspect_pdf(pdf_path: str, page_range: str | None = None,
                toc_pages: str | None = None) -> dict:
    """Mostra o que o pdf2md vê num PDF, sem converter (leva segundos).

    Devolve o número de páginas, a origem do sumário (bookmarks ou sumário impresso),
    os capítulos com a página onde começam, o apêndice e os arquivos que a conversão
    com split_by_chapter=true geraria. Use antes de start_conversion para decidir se
    vale dividir em capítulos e se precisa de page_range.

    Args:
        pdf_path: caminho absoluto de um arquivo .pdf.
        page_range: intervalo "INÍCIO-FIM" (páginas a partir de 1) a considerar.
        toc_pages: páginas "INÍCIO-FIM" do sumário impresso, só se a busca automática falhar.
    """
    import pymupdf

    from .models import models_present
    from .plan import page_window, plan_chapters
    from .toc import extract_toc

    path = Path(pdf_path)
    if not path.is_file() or path.suffix.lower() != ".pdf":
        raise ValueError(f"Não é um arquivo .pdf: {pdf_path}")
    with pymupdf.open(path) as pdf:
        window = page_window(len(pdf), _range(page_range, "page_range"))
        has_bookmarks = bool(pdf.get_toc())
        toc = extract_toc(pdf, _range(toc_pages, "toc_pages"))
        info = {
            "pdf": str(path.resolve()),
            "pages": len(pdf),
            "has_bookmarks": has_bookmarks,
            "toc_source": ("bookmarks" if has_bookmarks else "sumário impresso") if toc else None,
            "chapters": [],
            "models_ready": models_present(),
        }
        if not toc or not toc.chapters():
            info["note"] = ("Nenhum capítulo numerado encontrado: a conversão gera um único .md. "
                            "Se o PDF tem sumário impresso, informe toc_pages.")
            return info
        info["chapters"] = [{"number": int(c.num), "title": c.title, "start_page": c.page + 1}
                            for c in toc.chapters()]
        if toc.appendix_page is not None:
            info["appendix_start_page"] = toc.appendix_page + 1
        info["sections_if_split"] = [
            {"file": f"{s.stem}_final.md", "title": s.title, "pages": f"{s.start + 1}-{s.end + 1}"}
            for s in plan_chapters(toc, path.stem, window)]
    return info


def make_server(manager: JobManager | None = None):
    from mcp.server.mcpserver import MCPServer

    from . import __version__
    from .pipeline import Options

    jobs = manager or JobManager()
    server = MCPServer("pdf2md", version=__version__, instructions=INSTRUCTIONS)
    server.tool()(_user_errors(inspect_pdf))

    @server.tool()
    @_user_errors
    def start_conversion(pdf_path: str, split_by_chapter: bool = False,
                         page_range: str | None = None, output_dir: str | None = None,
                         force: bool = False, toc_pages: str | None = None) -> dict:
        """Inicia a conversão de PDF para Markdown em segundo plano e devolve um job_id.

        Acompanhe com get_conversion_status. Cada PDF gera <nome>_final.md e a pasta
        <nome>_img/ com as figuras; com split_by_chapter, um <nome>_chNN_final.md por
        capítulo e o índice <nome>_ch00_summary.md. Seções já convertidas e sem mudança
        são puladas.

        Args:
            pdf_path: caminho absoluto de um .pdf ou de uma pasta (busca .pdf nas subpastas).
            split_by_chapter: um .md por capítulo. Vale para documentos longos com capítulos
                numerados (veja inspect_pdf); documentos curtos ficam melhores num arquivo só.
            page_range: converte só as páginas "INÍCIO-FIM" (a partir de 1).
            output_dir: pasta de saída; padrão: a pasta de cada PDF.
            force: reconverte mesmo o que já está atualizado.
            toc_pages: páginas "INÍCIO-FIM" do sumário impresso, só se a busca automática falhar.
        """
        from .cli import find_pdfs

        root = Path(pdf_path)
        if not root.exists():
            raise ValueError(f"Caminho não encontrado: {pdf_path}")
        pdfs = find_pdfs(root)
        if not pdfs:
            raise ValueError(f"Nenhum .pdf em: {pdf_path}")
        opts = Options(force=force, split_level="chapter" if split_by_chapter else "none",
                       toc_crop=_range(toc_pages, "toc_pages"), crop=_range(page_range, "page_range"))
        job = Job(id=uuid.uuid4().hex[:8], pdfs=pdfs, root=root, options=opts, output_dir=output_dir)
        position = jobs.submit(job)
        return {"job_id": job.id, "status": job.status, "pdfs": [str(p) for p in pdfs],
                "queue_position": position}

    @server.tool()
    @_user_errors
    def get_conversion_status(job_id: str) -> dict:
        """Progresso de uma conversão: status (queued, running, done, failed, cancelled),
        PDF, seção e bloco atuais, e, ao terminar, os caminhos dos .md gerados, o total de
        figuras, avisos e erros."""
        job = jobs.get(job_id)
        if job is None:
            raise ValueError(f"job_id desconhecido: {job_id}")
        return job.summary(jobs.queue_position(job))

    @server.tool()
    @_user_errors
    def cancel_conversion(job_id: str) -> dict:
        """Cancela uma conversão. Na fila, sai na hora; em andamento, para ao fim do
        bloco atual. As seções já concluídas ficam gravadas."""
        job = jobs.get(job_id)
        if job is None:
            raise ValueError(f"job_id desconhecido: {job_id}")
        if job.status in ("queued", "running"):
            jobs.cancel(job)
        return {"job_id": job.id, "status": job.status, "cancel_requested": job.cancel_requested}

    @server.tool()
    @_user_errors
    def split_markdown(markdown_path: str, output_dir: str | None = None,
                       force: bool = False) -> dict:
        """Divide um .md já pronto em um arquivo por capítulo, com o índice
        <nome>_ch00_summary.md, pelos títulos numerados ("# 1 Título"). As figuras de cada
        capítulo vão para a pasta dele. O arquivo original não é apagado. Útil para .md
        gerados fora do pdf2md; para PDFs, prefira start_conversion com split_by_chapter.

        Args:
            markdown_path: caminho absoluto do .md.
            output_dir: pasta de saída; padrão: a pasta do .md.
            force: sobrescreve arquivos de capítulo que já existam.
        """
        from .split_md import process

        written: list[Path] = []
        messages = _capture_warnings()
        try:
            code = process(Path(markdown_path), None, Path(output_dir) if output_dir else None,
                           force=force, keep_source=True, written=written)
        finally:
            logging.getLogger("pdf2md").removeHandler(messages)
        result = {"ok": code == 0, "markdown_files": [str(p.resolve()) for p in written],
                  "messages": messages.lines}
        if code:
            raise ValueError("; ".join(messages.lines) or f"falha (código {code})")
        return result

    return server


class _ListHandler(logging.Handler):
    def __init__(self):
        super().__init__(level=logging.WARNING)
        self.lines: list[str] = []
        self.thread = threading.get_ident()

    def emit(self, record: logging.LogRecord) -> None:
        if record.thread == self.thread:
            self.lines.append(record.getMessage().strip())


def _capture_warnings() -> _ListHandler:
    handler = _ListHandler()
    logging.getLogger("pdf2md").addHandler(handler)
    return handler


def _setup_logging() -> None:
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(LOG_FILE, maxBytes=5_000_000, backupCount=2, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))
    root = logging.getLogger()
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    for name in ("docling", "docling_core", "docling_ibm_models", "httpx", "huggingface_hub"):
        logging.getLogger(name).setLevel(logging.WARNING)


def main(argv: list[str] | None = None) -> int:
    from .models import enable_offline_if_ready

    _setup_logging()
    offline = enable_offline_if_ready()
    logger.info("pdf2md-mcp iniciado (modo offline: %s).", "sim" if offline else "não")
    make_server().run("stdio")
    return 0


if __name__ == "__main__":
    sys.exit(main())
