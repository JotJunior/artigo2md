"""Motores de conversão PDF → Markdown.

- docling    (MIT)  — principal; layout, 2 colunas, tabelas, OCR quando preciso.
- markitdown (MIT)  — simples; último recurso para PDFs de texto corrido.
- pymupdf    (AGPL) — opcional (`uv sync --extra pymupdf`): pymupdf4llm, reserva muito rápida.
- mineru     (AGPL) — opcional, instalado à parte: usado se o comando `mineru` existir
                      (ou se ARTIGO2MD_MINERU apontar para ele). Bom para fórmulas.

Os motores AGPL nunca são dependência obrigatória: assim o projeto continua MIT.
"""
from __future__ import annotations

import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from .pagemap import PageSignals

# Nada sai da máquina: desliga a telemetria do Hugging Face Hub, que o Docling usa para
# baixar modelos. O hub lê a variável ao ser importado, por isso ela é definida aqui,
# antes de qualquer import do Docling.
os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"


@dataclass
class EngineOutput:
    engine: str
    markdown: str
    tables: int | None = None  # tabelas estruturadas pelo motor (None = não informado)
    extra: dict = field(default_factory=dict)
    # Páginas que o motor informa para trechos do Markdown (None = não informou; o mapa sai da reserva).
    pages: PageSignals | None = None


class EngineUnavailable(RuntimeError):
    pass


def install_hint(engine_id: str) -> str:
    """Comando que instala o motor: o da ficha, para os opcionais; `uv sync`, para os incluídos."""
    for info in ENGINE_INFO:
        if info["id"] == engine_id:
            return info["install"] or "uv sync"
    raise ValueError(f"Motor desconhecido: {engine_id}")


# ── Docling ──────────────────────────────────────────────────────────────────
_docling_lock = threading.Lock()
_docling_cache: dict[tuple[bool, bool], object] = {}


def _docling_pipeline_options(ocr: bool, cpu: bool = False):
    """Opções do pipeline de PDF: tabelas no modo preciso, OCR sob demanda, nada remoto.

    Com `cpu`, os modelos rodam no processador em vez da placa de vídeo.
    """
    from docling.datamodel.pipeline_options import PdfPipelineOptions, TableFormerMode

    opts = PdfPipelineOptions()
    opts.do_table_structure = True
    opts.table_structure_options.mode = TableFormerMode.ACCURATE
    opts.table_structure_options.do_cell_matching = True
    opts.do_ocr = ocr
    if ocr:
        opts.ocr_options = _ocr_options()
    if cpu:
        try:
            from docling.datamodel.accelerator_options import AcceleratorDevice, AcceleratorOptions
        except ImportError:  # versões antigas do Docling
            from docling.datamodel.pipeline_options import AcceleratorDevice, AcceleratorOptions
        opts.accelerator_options = AcceleratorOptions(device=AcceleratorDevice.CPU)
    # Serviços remotos desligados de forma explícita, sem depender do padrão do Docling.
    # Versões antigas do Docling não têm o campo.
    if hasattr(opts, "enable_remote_services"):
        opts.enable_remote_services = False
    return opts


def is_gpu_oom(exc_or_text) -> bool:
    """Falta de memória na placa de vídeo (CUDA/MPS). Comum quando outro programa usa a GPU."""
    text = str(exc_or_text).lower()
    return "out of memory" in text and ("cuda" in text or "mps" in text or "gpu" in text)


def release_gpu_memory() -> None:
    """Descarta os modelos do Docling e devolve a memória da placa (antes do MinerU,
    que roda em outro processo e precisa da GPU livre)."""
    with _docling_lock:
        _docling_cache.clear()
    import gc

    gc.collect()
    torch = sys.modules.get("torch")  # só se já foi carregado; nunca importar aqui
    if torch is not None:
        try:
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:
            pass


def _docling_converter(ocr: bool, cpu: bool = False):
    """Cria (uma vez) o conversor; carregar os modelos é a parte cara."""
    key = (ocr, cpu)
    with _docling_lock:
        if key in _docling_cache:
            return _docling_cache[key]
        from docling.datamodel.base_models import InputFormat
        from docling.document_converter import DocumentConverter, PdfFormatOption

        converter = DocumentConverter(
            format_options={
                InputFormat.PDF: PdfFormatOption(pipeline_options=_docling_pipeline_options(ocr, cpu))
            }
        )
        _docling_cache[key] = converter
        return converter


def _ocr_options():
    """No Mac usa o OCR nativo da Apple (rápido, sem GPU); nos demais, o automático do Docling."""
    from docling.datamodel import pipeline_options as po

    if sys.platform == "darwin" and hasattr(po, "OcrMacOptions"):
        return po.OcrMacOptions(lang=["pt-BR", "en-US"])
    if hasattr(po, "OcrAutoOptions"):
        return po.OcrAutoOptions()
    return po.EasyOcrOptions(lang=["pt", "en"])


def _set_hub_offline(offline: bool) -> None:
    """Liga ou desliga o modo offline do hub de modelos só neste processo.

    Mexe no valor em memória, e não na variável de ambiente, para não valer também para o
    MinerU, que roda como processo externo e baixa os próprios modelos.
    """
    import huggingface_hub.constants as hub_constants

    hub_constants.HF_HUB_OFFLINE = offline


def _is_missing_model(exc: BaseException) -> bool:
    """O erro, ou algum erro que o causou, é o do hub para modelo ausente do cache?"""
    from huggingface_hub.errors import LocalEntryNotFoundError

    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        if isinstance(current, LocalEntryNotFoundError):
            return True
        seen.add(id(current))
        current = current.__cause__ or current.__context__
    return False


def _convert_with_docling(converter, path: Path):
    """Converte sem contatar o hub de modelos quando eles já estão em cache.

    Mesmo com tudo em cache, o hub é consultado a cada primeira conversão do processo. Por
    isso a conversão começa com o hub em modo offline; só quando falta modelo (primeira
    conversão da máquina) ela é repetida com a rede liberada, para baixar.

    Falha de página não vira exceção (`raises_on_error=False`): quem chama confere o
    estado do resultado. A falta de modelo acontece ao montar o pipeline e continua
    chegando aqui como exceção.
    """
    user_wants_offline = any(
        os.environ.get(name, "").strip().lower() in ("1", "true", "yes", "on")
        for name in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE")
    )
    _set_hub_offline(True)
    try:
        return converter.convert(str(path), raises_on_error=False)
    except Exception as exc:
        if not _is_missing_model(exc):
            raise
        if user_wants_offline:
            raise EngineUnavailable(
                "Os modelos do Docling ainda não foram baixados e o modo offline do hub "
                "(HF_HUB_OFFLINE) está ativo. Desative-o para a primeira conversão."
            ) from exc
    _set_hub_offline(False)
    try:
        return converter.convert(str(path), raises_on_error=False)
    except Exception as exc:
        if not _is_missing_model(exc):
            raise
        raise EngineUnavailable(
            "Não foi possível baixar os modelos do Docling. Verifique a conexão com a "
            "internet: ela só é necessária na primeira conversão."
        ) from exc


def _docling_ok(result) -> bool:
    status = getattr(result.status, "value", str(result.status))
    return str(status).lower() == "success"


def run_docling(path: Path, ocr: bool = False) -> EngineOutput:
    cpu = False
    try:
        converter = _docling_converter(ocr)
    except ImportError as exc:
        raise EngineUnavailable(
            f"Docling não está instalado. Rode: {install_hint('docling')}"
        ) from exc
    try:
        result = _convert_with_docling(converter, path)
        # O Docling engole a falta de memória da GPU página a página e devolve um
        # resultado parcial (sem tabelas, com texto faltando). Parcial → refaz na CPU.
        retry = not _docling_ok(result)
    except Exception as exc:
        if not is_gpu_oom(exc):
            raise
        result, retry = None, True
    if retry:
        release_gpu_memory()
        cpu_result = _convert_with_docling(_docling_converter(ocr, cpu=True), path)
        # Se os dois saírem parciais (PDF com páginas defeituosas), fica o de mais texto.
        if (result is None or _docling_ok(cpu_result)
                or len(cpu_result.document.export_to_markdown())
                >= len(result.document.export_to_markdown())):
            result, cpu = cpu_result, True
    doc = result.document
    markdown, pages = docling_markdown_with_pages(doc)
    return EngineOutput(
        engine="docling" + ("+ocr" if ocr else "") + ("+cpu" if cpu else ""),
        markdown=markdown,
        tables=len(doc.tables),
        extra={"status": str(result.status), "gpu_fallback": cpu},
        pages=pages,
    )


_PAGE_BREAK_JOIN = "\n\n"


def docling_markdown_with_pages(doc) -> tuple[str, PageSignals | None]:
    """Markdown do Docling (idêntico ao de `export_to_markdown()`) e as páginas de cada segmento.

    O Markdown sai uma vez com uma sentinela aleatória no lugar da quebra de página: o texto entre duas
    sentinelas é um segmento, e as páginas dele são a união dos `prov[].page_no` dos itens daquele trecho
    (um item que atravessa páginas liga o segmento a todas). Qualquer inconsistência (contagem de quebras,
    Markdown diferente do original) descarta o sinal: o documento vai inteiro para a reserva.
    """
    plain = doc.export_to_markdown()
    try:
        return plain, _docling_signals(doc, plain)
    except Exception:  # noqa: BLE001 - sem sinal confiável, vale a reserva (research, Decision 1)
        return plain, None


def _docling_signals(doc, plain: str) -> PageSignals | None:
    # Transições: mesma regra pública do serializador (maior `prov[0].page_no` visto até ali).
    segments_pages: list[set[int]] = [set()]
    prev_page: int | None = None
    for item, _level in doc.iterate_items():
        prov = getattr(item, "prov", None)
        if not prov:
            continue
        first = prov[0].page_no
        if prev_page is not None and first > prev_page:
            segments_pages.append(set())
        if prev_page is None or first > prev_page:
            prev_page = first
        segments_pages[-1].update(p.page_no for p in prov)
    sentinel = uuid.uuid4().hex
    if sentinel in plain:
        return None
    marked = doc.export_to_markdown(page_break_placeholder=sentinel)
    joiner = _PAGE_BREAK_JOIN + sentinel + _PAGE_BREAK_JOIN
    parts = marked.split(joiner)
    if len(parts) != len(segments_pages) or sentinel in "".join(parts):
        return None
    if _PAGE_BREAK_JOIN.join(parts) != plain:
        return None
    segments: list[tuple[int, int, list[int]]] = []
    pos = 0
    for part, pages in zip(parts, segments_pages):
        end = pos + len(part)
        if pages and part:
            segments.append((pos, end, sorted(pages)))
        pos = end + len(_PAGE_BREAK_JOIN)
    return PageSignals(segments, "docling-prov") if segments else None


# ── MarkItDown ───────────────────────────────────────────────────────────────
def run_markitdown(path: Path) -> EngineOutput:
    try:
        from markitdown import MarkItDown
    except ImportError as exc:
        raise EngineUnavailable(
            f"MarkItDown não está instalado. Rode: {install_hint('markitdown')}"
        ) from exc

    text = MarkItDown(enable_plugins=False).convert(str(path)).text_content or ""
    return EngineOutput(engine="markitdown", markdown=text, pages=markitdown_page_signals(path, text))


def markitdown_page_signals(path: Path, text: str) -> PageSignals | None:
    """Páginas pelo `\\f` que o pdfminer escreve no fim de cada página (só no caminho de prosa).

    Vale só quando o número de `\\f` é N-1 ou N (N = páginas do PDF); em qualquer outra contagem (caminho do
    pdfplumber, que não escreve `\\f`, ou página engolida pelo `rstrip()`) o sinal não é confiável e o
    documento vai para a reserva (research, Decision 2). O `\\f` permanece no texto.
    """
    try:
        import pypdfium2 as pdfium

        pdf = pdfium.PdfDocument(str(path))
        try:
            total = len(pdf)
        finally:
            pdf.close()
    except Exception:  # noqa: BLE001 - sem a contagem de páginas não há como validar o sinal
        return None
    breaks = [i for i, ch in enumerate(text) if ch == "\f"]
    if total < 1 or len(breaks) not in (total - 1, total):
        return None
    cuts = [0, *breaks, len(text)]
    if len(breaks) == total and text[breaks[-1] + 1 :].strip():
        return None  # texto depois do último `\f`: contagem enganosa
    segments: list[tuple[int, int, list[int]]] = []
    for page in range(1, total + 1):
        start, end = cuts[page - 1], cuts[page]
        if text[start:end].strip():
            segments.append((start, end, [page]))
        else:  # página sem conteúdo: o motor a informou, sem texto
            segments.append((start, start, [page]))
    return PageSignals(segments, "pdfminer-formfeed")


# ── pymupdf4llm (opcional, AGPL) ─────────────────────────────────────────────
def _installed(module: str) -> bool:
    """Verifica se o pacote existe SEM importá-lo (importar carrega centenas de MB)."""
    try:
        return importlib.util.find_spec(module) is not None
    except Exception:
        return False


def pymupdf_available() -> bool:
    return _installed("pymupdf4llm")


def run_pymupdf(path: Path) -> EngineOutput:
    try:
        import pymupdf4llm
    except ImportError as exc:
        raise EngineUnavailable(
            f"pymupdf4llm não está instalado (opcional). Rode: {install_hint('pymupdf')}"
        ) from exc
    markdown = pymupdf4llm.to_markdown(str(path))
    return EngineOutput(engine="pymupdf", markdown=markdown, pages=pymupdf_page_signals(pymupdf4llm, path, markdown))


def pymupdf_page_signals(pymupdf4llm, path: Path, markdown: str) -> PageSignals | None:
    """Páginas exatas do pymupdf4llm (`page_chunks=True`), só se a junção dos pedaços for igual ao Markdown.

    Se `join(chunks) != to_markdown()` (por exemplo no caminho antigo, sem `pymupdf_layout`) ou o formato
    dos pedaços não for o esperado, volta ao caminho de hoje, sem sinal (research, Decision 3).
    """
    try:
        chunks = pymupdf4llm.to_markdown(str(path), page_chunks=True)
        texts = [chunk["text"] for chunk in chunks]
        numbers = [int(chunk["metadata"]["page_number"]) for chunk in chunks]
    except Exception:  # noqa: BLE001 - sem o sinal, vale a reserva
        return None
    if "".join(texts) != markdown or numbers != sorted(set(numbers)):
        return None
    segments: list[tuple[int, int, list[int]]] = []
    pos = 0
    for text, number in zip(texts, numbers):
        segments.append((pos, pos + len(text), [number]))
        pos += len(text)
    return PageSignals(segments, "pymupdf-chunks") if segments else None


# ── MinerU (opcional, processo externo) ──────────────────────────────────────
def _mineru_exe() -> str | None:
    custom = os.environ.get("ARTIGO2MD_MINERU")
    if custom:
        return custom if os.access(custom, os.X_OK) else None
    return shutil.which("mineru")


_mineru_cache: dict[str, tuple[bool, str]] = {}


def mineru_status() -> tuple[bool, str]:
    """(utilizável, detalhe). Só a linha 3.x serve: a 4.x mudou a CLI para um servidor
    em segundo plano, vem com o processamento local desligado e telemetria ligada."""
    exe = _mineru_exe()
    if not exe:
        return False, "não instalado"
    if exe in _mineru_cache:
        return _mineru_cache[exe]
    try:
        out = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=60)
        text = (out.stdout + out.stderr).strip()
    except Exception as exc:
        return False, f"não respondeu: {exc}"
    match = re.search(r"(\d+)\.(\d+)\.(\d+)", text)
    if not match:
        result = (False, f"versão não reconhecida: {text[:80]}")
    elif int(match.group(1)) != 3:
        result = (False, f"versão {match.group(0)} incompatível; instale a 3.x: "
                         'uv tool install --force "mineru[core]>=3.4,<4" --with six')
    else:
        result = (True, f"versão {match.group(0)}")
    _mineru_cache[exe] = result
    return result


def mineru_available() -> bool:
    return mineru_status()[0]


def run_mineru(path: Path, timeout: int = 1800) -> EngineOutput:
    ok, detail = mineru_status()
    if not ok:
        # O detalhe de versão incompatível já traz o comando; nos outros casos, vem da ficha.
        hint = "" if "instale" in detail else f" Instale com: {install_hint('mineru')}."
        raise EngineUnavailable(f"MinerU indisponível ({detail}).{hint} Veja o README.")
    release_gpu_memory()  # o MinerU roda em outro processo e precisa da placa livre
    env = dict(os.environ, MINERU_TELEMETRY_DISABLED="1")  # nada sai da máquina

    def attempt(extra_env: dict) -> tuple[str | None, str]:
        with tempfile.TemporaryDirectory(prefix="artigo2md-mineru-") as tmp:
            proc = subprocess.run(
                [_mineru_exe(), "-p", str(path), "-o", tmp],
                capture_output=True, text=True, timeout=timeout, env=dict(env, **extra_env),
            )
            mds = sorted(Path(tmp).rglob("*.md"), key=lambda p: p.stat().st_size, reverse=True)
            if proc.returncode == 0 and mds:
                return mds[0].read_text(encoding="utf-8"), ""
            return None, proc.stderr + proc.stdout

    markdown, log = attempt({})
    cpu = False
    if markdown is None and is_gpu_oom(log) and "MINERU_DEVICE_MODE" not in os.environ:
        # A placa está cheia (outro programa usando a GPU): refaz no processador.
        cpu = True
        markdown, log = attempt({"MINERU_DEVICE_MODE": "cpu"})
    if markdown is None:
        raise RuntimeError("MinerU falhou: " + log[-600:])
    return EngineOutput(engine="mineru" + ("+cpu" if cpu else ""), markdown=markdown,
                        extra={"gpu_fallback": cpu})


def available_engines() -> dict[str, bool]:
    return {
        "docling": _installed("docling"),
        "markitdown": _installed("markitdown"),
        "pymupdf": pymupdf_available(),
        "mineru": mineru_available(),
    }


# Ficha de cada motor (mostrada na interface e no `doctor`).
ENGINE_INFO = [
    {"id": "docling", "name": "Docling", "license": "MIT", "required": True,
     "role": "Principal: 2 colunas, tabelas estruturadas, OCR em páginas escaneadas",
     "weight": "pesado (~1–2 GB de modelos)", "install": None},
    {"id": "markitdown", "name": "MarkItDown", "license": "MIT", "required": True,
     "role": "Último recurso para PDFs de texto corrido",
     "weight": "leve", "install": None},
    {"id": "pymupdf", "name": "pymupdf4llm", "license": "AGPL-3.0", "required": False,
     "role": "Reserva rápida: menos de 1 s por artigo, bom em 2 colunas",
     "weight": "leve (~30 MB)", "install": "uv sync --extra pymupdf"},
    {"id": "mineru", "name": "MinerU", "license": "AGPL-3.0", "required": False,
     "role": "Fórmulas e layouts complexos",
     "weight": "pesado (vários GB)", "install": 'uv tool install "mineru[core]>=3.4,<4" --with six'},
]


def engine_table() -> list[dict]:
    status = available_engines()
    rows = [dict(info, installed=status[info["id"]], detail=None) for info in ENGINE_INFO]
    for row in rows:
        if row["id"] == "mineru":
            ok, detail = mineru_status()
            if not ok and detail != "não instalado":
                row["detail"] = detail  # instalado, mas versão errada
    return rows
