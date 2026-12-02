#!/usr/bin/env python3
"""Medição da cobertura do mapa de páginas por motor (SC-001/SC-007 da `page-provenance`, tarefa 7.1).

Fora do pacote instalado: o pacote `artigo2md` nunca importa este script. Roda à mão (`uv run python
tools/measure_page_provenance.py ...`), sem Docker e sem rede: cada motor instalado converte os PDFs de teste e o
mapa de páginas é conferido contra a página REAL de cada trecho (a verdade vem da construção do PDF: cada token
`ZQ<página>K<n>` é escrito na página que o nome diz). Subcomandos:

    make-batch --dir PASTA              gera os PDFs de teste e o manifesto (token -> página)
    run --batch-dir PASTA --out BRUTO   converte com cada motor, anota e grava a saída bruta (JSON)
    report BRUTO.json --out RELATORIO   gera o relatório Markdown (nenhum número digitado à mão)

Classificação de cada token (trecho de verdade conhecida), pelo mapa do Markdown gravado:

- `exact`: o trecho está ligado a uma única página, a correta;
- `interval`: ligado a `pages=A-B` que contém a página correta (acerto em intervalo, dec-024);
- `wrong`: ligado a páginas que NÃO contêm a correta (página inventada; SC-001 exige zero);
- `unknown`: sem página (marcador `page=unknown`, mapa indisponível ou token não coberto por entrada);
- `missing`: o token não aparece exatamente uma vez no Markdown do motor (o motor o perdeu ou o duplicou).

Motor ausente (por exemplo o MinerU) é registrado como "não medido", sem valor numérico (dec-025); motor presente
cuja conversão falha é registrado como "falhou", também sem número.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
import sys
import time
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path

SCHEMA = 1
ENGINE_IDS = ("docling", "markitdown", "pymupdf", "mineru")
CLASSES = ("exact", "interval", "wrong", "unknown", "missing")
TOKENS_PER_PAGE = 3
ERROR_CHARS = 200

VOCABULARY = (
    "river stone lantern harbor copper window meadow anchor velvet orchard canyon ribbon timber falcon pebble "
    "marble thistle cobalt saffron glacier ember willow quartz lagoon cedar mosaic nectar prairie summit tundra "
    "violet walnut zephyr bramble citadel dolphin fjord garnet hollow island jasmine kettle lichen monsoon nutmeg "
    "obsidian pavilion quiver rampart sparrow trellis umbra vortex wicker yarrow zenith"
).split()


# ══ funções puras (cobertas por tests/test_measure_page_provenance.py) ════════════════════════════
def token_for(page: int, index: int) -> str:
    """Token único e estável de uma posição do PDF de teste; sobrevive a qualquer conversor de texto."""
    return f"ZQ{page:02d}K{index}"


def filler(page: int, index: int, words: int = 40) -> str:
    """Texto determinístico, diferente em cada (página, índice): dá evidência de texto à reserva por n-gramas."""
    state = page * 7919 + index * 104729 + 17
    out: list[str] = []
    for _ in range(words):
        state = (state * 1103515245 + 12345) % (2**31)
        out.append(VOCABULARY[state % len(VOCABULARY)])
    return " ".join(out)


def page_paragraphs(page: int) -> list[str]:
    return [f"{token_for(page, k)} {filler(page, k)}" for k in range(1, TOKENS_PER_PAGE + 1)]


def locate_token(markdown: str, token: str) -> int | None:
    """Posição, em code points, da única ocorrência do token; `None` se ausente ou repetido."""
    if markdown.count(token) != 1:
        return None
    return markdown.index(token)


def entry_for(entries: list[dict], position: int) -> dict | None:
    for entry in entries:
        if entry.get("kind") == "content" and entry["start"] <= position < entry["end"]:
            return entry
    return None


def classify(pages: list[int], truth: int) -> str:
    """Classe de um trecho cujo mapa informa `pages` e cuja página real é `truth`."""
    if not pages:
        return "unknown"
    if truth not in pages:
        return "wrong"
    return "exact" if len(pages) == 1 else "interval"


def score_markdown(markdown: str, page_map: dict, truths: dict[str, int]) -> dict:
    """Confere cada token de `truths` (token -> página real) contra o mapa; devolve contagens e detalhe."""
    entries = page_map.get("entries", []) if page_map.get("status") == "present" else []
    counts = {name: 0 for name in CLASSES}
    by_source = {"engine": 0, "fallback": 0, "unknown": 0, "none": 0}
    wrong_tokens: list[str] = []
    for token, truth in truths.items():
        position = locate_token(markdown, token)
        if position is None:
            counts["missing"] += 1
            continue
        entry = entry_for(entries, position)
        if entry is None:
            counts["unknown"] += 1
            by_source["none"] += 1
            continue
        result = classify(entry["pages"], truth)
        counts[result] += 1
        by_source[entry["source"]] = by_source.get(entry["source"], 0) + 1
        if result == "wrong":
            wrong_tokens.append(token)
    return {
        "total": len(truths),
        "counts": counts,
        "by_source": by_source,
        "wrong_tokens": wrong_tokens,
        "map_status": page_map.get("status"),
        "warnings": list(page_map.get("warnings", [])),
        "unlocated_pages": list(page_map.get("unlocated_pages", [])),
    }


def fractions(counts: dict, total: int) -> dict:
    """Frações sobre os tokens medidos; `None` quando não há token (nunca um zero que pareça medido)."""
    if total <= 0:
        return {name: None for name in (*CLASSES, "covered")}
    out = {name: counts.get(name, 0) / total for name in CLASSES}
    out["covered"] = (counts.get("exact", 0) + counts.get("interval", 0) + counts.get("wrong", 0)) / total
    return out


def aggregate_engine(results: list[dict]) -> dict:
    """Soma as medições de um motor sobre vários PDFs (só PDFs com status `measured`)."""
    measured = [r for r in results if r["status"] == "measured"]
    counts = {name: 0 for name in CLASSES}
    by_source: dict[str, int] = {}
    total = 0
    for r in measured:
        total += r["score"]["total"]
        for name in CLASSES:
            counts[name] += r["score"]["counts"][name]
        for source, value in r["score"]["by_source"].items():
            by_source[source] = by_source.get(source, 0) + value
    return {"pdfs_measured": len(measured), "pdfs_failed": sum(r["status"] == "failed" for r in results),
            "total": total, "counts": counts, "by_source": by_source, "fractions": fractions(counts, total)}


# ══ geração dos PDFs de teste ═════════════════════════════════════════════════════════════════════
def _fixed_pdf():
    from fpdf import FPDF

    pdf = FPDF()
    pdf.set_creation_date(datetime(2026, 1, 1, tzinfo=timezone.utc))  # saída reproduzível: mesmo SHA-256
    pdf.set_font("Helvetica", size=11)
    return pdf


def _write_page(pdf, page: int) -> None:
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 16)
    pdf.cell(0, 10, f"Section {page}", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", size=11)
    for paragraph in page_paragraphs(page):
        pdf.multi_cell(0, 6, paragraph)
        pdf.ln(3)


def make_prose(path: Path, pages: int = 8) -> dict[str, int]:
    pdf = _fixed_pdf()
    for page in range(1, pages + 1):
        _write_page(pdf, page)
    pdf.output(str(path))
    return {token_for(p, k): p for p in range(1, pages + 1) for k in range(1, TOKENS_PER_PAGE + 1)}


def make_tables(path: Path, pages: int = 5) -> dict[str, int]:
    pdf = _fixed_pdf()
    for page in range(1, pages + 1):
        pdf.add_page()
        pdf.set_font("Helvetica", size=11)
        pdf.cell(0, 8, f"Table {page}. Baseline characteristics", new_x="LMARGIN", new_y="NEXT")
        with pdf.table() as table:
            for r in range(8):
                row = table.row()
                for cell in (("Group", "N", "Age", "Score") if r == 0 else
                             (f"Group {r}", str(60 + r), f"{30 + r / 10:.1f}", f"{r * 3 % 17}")):
                    row.cell(cell)
        pdf.ln(4)
        for paragraph in page_paragraphs(page):
            pdf.multi_cell(0, 6, paragraph)
            pdf.ln(3)
    pdf.output(str(path))
    return {token_for(p, k): p for p in range(1, pages + 1) for k in range(1, TOKENS_PER_PAGE + 1)}


def make_with_blank(path: Path, pages: int = 6, blank: int = 3) -> dict[str, int]:
    pdf = _fixed_pdf()
    truths: dict[str, int] = {}
    for page in range(1, pages + 1):
        if page == blank:
            pdf.add_page()
            continue
        _write_page(pdf, page)
        truths.update({token_for(page, k): page for k in range(1, TOKENS_PER_PAGE + 1)})
    pdf.output(str(path))
    return truths


PROFILES = {"prose": make_prose, "tables": make_tables, "blank-page": make_with_blank}


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make_batch(directory: Path) -> list[dict]:
    directory.mkdir(parents=True, exist_ok=True)
    manifest = []
    for profile, maker in PROFILES.items():
        path = directory / f"{profile}.pdf"
        truths = maker(path)
        manifest.append({"name": path.name, "profile": profile, "sha256": sha256_of(path),
                         "pages": max(truths.values()) if profile != "blank-page" else 6, "truths": truths})
    (directory / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


# ══ medição (usa os motores reais; só a ferramenta importa docling etc., nunca o pacote no worker) ═══
def engine_versions() -> dict:
    out = {}
    for dist in ("docling", "markitdown", "pymupdf4llm", "pypdfium2", "pdfminer.six"):
        try:
            out[dist] = metadata.version(dist)
        except metadata.PackageNotFoundError:
            out[dist] = None
    return out


def measure_one(engine: str, pdf: Path, truths: dict[str, int]) -> dict:
    from artigo2md import engines, pagemap, pdfscan

    runners = {"docling": engines.run_docling, "markitdown": engines.run_markitdown,
               "pymupdf": engines.run_pymupdf, "mineru": engines.run_mineru}
    started = time.monotonic()
    try:
        analysis = pdfscan.analyze(pdf)
        output = runners[engine](pdf)
        annotated = pagemap.annotate(pdf, analysis, output)
    except Exception as exc:  # noqa: BLE001 - falha de um motor vira registro, nunca aborta a medição
        return {"status": "failed", "error": f"{type(exc).__name__}: {str(exc)[:ERROR_CHARS]}"}
    page_map = annotated.page_map.to_dict()
    return {"status": "measured", "seconds": round(time.monotonic() - started, 2),
            "engine_signal": output.pages.origin if output.pages is not None else None,
            "score": score_markdown(annotated.markdown, page_map, truths)}


def command_make_batch(args: argparse.Namespace) -> int:
    for item in make_batch(Path(args.dir)):
        print(f"{item['name']}: {item['pages']} páginas, perfil {item['profile']}, sha256 {item['sha256']}")
    return 0


def command_run(args: argparse.Namespace) -> int:
    from artigo2md import engines

    batch_dir = Path(args.batch_dir)
    manifest = json.loads((batch_dir / "manifest.json").read_text(encoding="utf-8"))
    available = engines.available_engines()
    wanted = [e for e in ENGINE_IDS if args.engine in (None, e)]
    raw = {"schema": SCHEMA, "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "platform": platform.platform(), "python": sys.version.split()[0], "versions": engine_versions(),
           "pdfs": [{k: v for k, v in item.items() if k != "truths"} | {"tokens": len(item["truths"])}
                    for item in manifest],
           "engines": {}}
    for engine in wanted:
        if not available.get(engine):
            raw["engines"][engine] = {"status": "not_measured", "reason": "motor não instalado no ambiente"}
            continue
        results = []
        for item in manifest:
            result = measure_one(engine, batch_dir / item["name"], item["truths"])
            results.append({"pdf": item["name"], "profile": item["profile"]} | result)
            print(f"{engine} {item['name']}: {result['status']}", file=sys.stderr)
        raw["engines"][engine] = {"status": "measured", "results": results, "aggregate": aggregate_engine(results)}
    Path(args.out).write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


# ══ relatório ═════════════════════════════════════════════════════════════════════════════════════
def _pct(value: float | None) -> str:
    return "—" if value is None else f"{value * 100:.1f}%"


def render_report(raw: dict) -> str:
    lines = ["# Cobertura do mapa de páginas por motor (SC-001/SC-007)", "",
             f"Gerado por `tools/measure_page_provenance.py` em {raw['generated_at']} (UTC), {raw['platform']}, "
             f"Python {raw['python']}.", "",
             "Versões: " + ", ".join(f"{k} {v}" for k, v in raw["versions"].items() if v) + ".", "",
             "PDFs de teste (verdade conhecida por construção; cada token `ZQ<página>K<n>` está na página do nome):", ""]
    for pdf in raw["pdfs"]:
        lines.append(f"- `{pdf['name']}` — perfil {pdf['profile']}, {pdf['pages']} páginas, {pdf['tokens']} tokens, "
                     f"sha256 `{pdf['sha256'][:16]}…`")
    lines += ["", "## Resultado por motor", "",
              "| Motor | PDFs medidos | Trechos | Exato | Intervalo | Errado | Desconhecido | Ausente | Cobertura |",
              "|-------|--------------|---------|-------|-----------|--------|--------------|---------|-----------|"]
    for engine in ENGINE_IDS:
        data = raw["engines"].get(engine)
        if data is None:
            continue
        if data["status"] == "not_measured":
            lines.append(f"| {engine} | não medido ({data['reason']}) | — | — | — | — | — | — | — |")
            continue
        agg = data["aggregate"]
        if agg["pdfs_measured"] == 0:
            lines.append(f"| {engine} | falhou em todos os PDFs | — | — | — | — | — | — | — |")
            continue
        fr, c = agg["fractions"], agg["counts"]
        lines.append(f"| {engine} | {agg['pdfs_measured']} de {len(data['results'])} | {agg['total']} | "
                     f"{c['exact']} ({_pct(fr['exact'])}) | {c['interval']} ({_pct(fr['interval'])}) | "
                     f"{c['wrong']} ({_pct(fr['wrong'])}) | {c['unknown']} ({_pct(fr['unknown'])}) | "
                     f"{c['missing']} ({_pct(fr['missing'])}) | {_pct(fr['covered'])} |")
    lines += ["", "Cobertura = trechos com página informada ou reconstruída (exato + intervalo + errado) sobre o total. "
              "Errado = página inventada; SC-001 exige zero. Intervalo conta como acerto (dec-024); a fração de "
              "acertos exatos está na coluna Exato.", "", "## Detalhe por PDF", ""]
    for engine in ENGINE_IDS:
        data = raw["engines"].get(engine)
        if not data or data["status"] != "measured":
            continue
        lines += [f"### {engine}", "",
                  "| PDF | Status | Sinal do motor | Mapa | Exato | Intervalo | Errado | Desconhecido | Ausente | Origem (motor/reserva/desconhecida) |",
                  "|-----|--------|----------------|------|-------|-----------|--------|--------------|---------|-------------------------------------|"]
        for r in data["results"]:
            if r["status"] != "measured":
                lines.append(f"| {r['pdf']} | falhou: {r['error']} | — | — | — | — | — | — | — | — |")
                continue
            s, c, src = r["score"], r["score"]["counts"], r["score"]["by_source"]
            lines.append(f"| {r['pdf']} | medido | {r['engine_signal'] or 'nenhum'} | {s['map_status']} | "
                         f"{c['exact']} | {c['interval']} | {c['wrong']} | {c['unknown']} | {c['missing']} | "
                         f"{src.get('engine', 0)}/{src.get('fallback', 0)}/{src.get('unknown', 0) + src.get('none', 0)} |")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def command_report(args: argparse.Namespace) -> int:
    raw = json.loads(Path(args.raw).read_text(encoding="utf-8"))
    text = render_report(raw)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    sub = parser.add_subparsers(dest="command", required=True)
    mk = sub.add_parser("make-batch", help="gera os PDFs de teste e o manifesto")
    mk.add_argument("--dir", required=True)
    mk.set_defaults(func=command_make_batch)
    rn = sub.add_parser("run", help="mede cada motor e grava a saída bruta (JSON)")
    rn.add_argument("--batch-dir", required=True)
    rn.add_argument("--out", required=True)
    rn.add_argument("--engine", choices=ENGINE_IDS, default=None, help="mede só este motor (padrão: todos)")
    rn.set_defaults(func=command_run)
    rp = sub.add_parser("report", help="gera o relatório Markdown a partir da saída bruta")
    rp.add_argument("raw")
    rp.add_argument("--out")
    rp.set_defaults(func=command_report)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
