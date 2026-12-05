#!/usr/bin/env python3
"""Gerador do acervo de referência da medição do índice (tarefas 12.2 a 12.5 de `document-index`).

Fora do pacote instalado. Gera PDFs SINTÉTICOS e DETERMINÍSTICOS (nenhum PDF de usuário; nada é presumido sobre o
acervo real) com texto DISTINTO por página, e o manifesto com a resposta (documento e página) conhecida por
construção de cada consulta (`research.md`, Decision 8, "Projeto e computador de referência"; os PDFs de
`tests/make_e2e_pdfs.py` e de `tools/measure_worker_ram.py make-batch` repetem o mesmo texto em todas as páginas e por
isso não permitem saber a página certa).

    make --dir PASTA [--docs N] [--pages P]    gera os PDFs e `manifesto.json`

Páginas de enchimento: texto sem sentido (sílabas e palavras genéricas, semente por página). Páginas-agulha, uma
consulta cada, em posições determinísticas e distintas:

- `paraphrase`: parágrafo temático (uma só página do acervo o contém) e consulta que o parafraseia sem repetir as
  palavras raras do parágrafo (mede a busca por sentido), em português ou inglês;
- `acronym`, `table`, `name`: um termo exato inventado (sigla, número de tabela, nome próprio) que só existe naquela
  página (mede a busca por palavra exata, SC-002).

O manifesto é gravado com o SHA-256 de cada PDF; `verify` confere o lote contra ele.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = 1
DEFAULT_DOCS = 60
DEFAULT_PAGES = 12
CONSONANTS = "bcdfghjlmnprstvz"
VOWELS = "aeiou"
GENERIC_WORDS = (
    "processo etapa registro grupo conjunto medida valor sistema caso parte tempo fase ordem limite nível critério "
    "campo ponto linha área tipo forma lista item base série ciclo regra faixa quadro fluxo marco canal rota "
    "process stage record group set measure value system case part time phase order limit level criterion field "
    "point line area type form list item base series cycle rule range frame flow mark channel route"
).split()

# (pt, en, pergunta pt, pergunta en): cada tema aparece em UMA só página do acervo. As perguntas parafraseiam o tema
# sem repetir as palavras raras do parágrafo.
TOPICS: tuple[tuple[str, str, str, str], ...] = (
    ("As sementes de feijão submetidas a luz azul germinaram em média dois dias antes das mantidas no escuro. O ensaio "
     "acompanhou quatrocentas sementes em câmara com temperatura constante e registrou o brotamento a cada seis horas.",
     "Bean seeds exposed to blue light sprouted on average two days earlier than those kept in the dark. The trial "
     "followed four hundred seeds in a constant-temperature chamber and logged sprouting every six hours.",
     "Com que rapidez as leguminosas começam a crescer quando recebem iluminação de comprimento de onda curto?",
     "How quickly do legumes start growing when they receive short-wavelength illumination?"),
    ("A capacidade das baterias de íons de lítio caiu doze por cento após mil ciclos de carga rápida. A degradação foi "
     "maior nas células mantidas acima de quarenta graus durante o carregamento.",
     "The capacity of lithium-ion batteries dropped twelve percent after one thousand fast-charging cycles. Wear was "
     "larger in cells kept above forty degrees during charging.",
     "Quanto uma pilha recarregável perde de autonomia depois de muitas recargas aceleradas e calor?",
     "How much runtime does a rechargeable cell lose after many accelerated recharges and heat?"),
    ("A erosão do solo em encostas desmatadas foi quatro vezes maior que em encostas com cobertura de gramíneas. As "
     "parcelas receberam chuva simulada de intensidade igual durante uma hora.",
     "Soil erosion on cleared hillsides was four times larger than on slopes covered with grasses. The plots "
     "received simulated rainfall of equal intensity for one hour.",
     "Por que terrenos inclinados sem vegetação perdem mais terra quando chove forte?",
     "Why do bare steep terrains lose more earth during heavy rain?"),
    ("Trincas por fadiga surgiram nas vigas de aço da ponte após cerca de dois milhões de passagens de caminhões. A "
     "inspeção por ultrassom localizou as falhas junto às soldas dos apoios.",
     "Fatigue cracks appeared in the steel girders of the bridge after about two million truck crossings. Ultrasound "
     "inspection located the flaws next to the welds of the supports.",
     "Onde apareceram as rachaduras causadas pelo uso repetido nas estruturas metálicas da travessia?",
     "Where did the cracks caused by repeated loading show up in the metal structure of the crossing?"),
    ("O branqueamento dos corais ocorreu quando a água permaneceu três graus acima da média por seis semanas. As "
     "colônias de águas mais fundas se recuperaram mais depressa que as de recifes rasos.",
     "Coral bleaching occurred when the water stayed three degrees above average for six weeks. Colonies in deeper "
     "waters recovered faster than those on shallow reefs.",
     "Quando os animais marinhos de recife perdem a cor por causa do aquecimento do mar e quem se refaz primeiro?",
     "When do reef animals lose their colour because of warming seas, and which ones recover first?"),
    ("A pesquisa com trezentos moradores mostrou que o tempo de deslocamento diário até o trabalho reduziu o sono em "
     "quarenta minutos. O efeito foi maior entre quem usava dois ou mais meios de transporte.",
     "The survey of three hundred residents showed that the daily commute shortened sleep by forty minutes. The "
     "effect was larger among those using two or more means of transport.",
     "De que modo a viagem diária para o emprego afeta as horas de descanso noturno das pessoas?",
     "In what way does the daily trip to the job affect people's hours of night rest?"),
    ("O novo algoritmo de compressão reduziu o tamanho das imagens médicas em sessenta por cento sem perda visível. O "
     "teste comparou mil exames de tomografia reconstruídos antes e depois da compressão.",
     "The new compression algorithm cut the size of medical images by sixty percent with no visible loss. The test "
     "compared one thousand tomography scans rebuilt before and after compression.",
     "Como diminuir o espaço ocupado por exames de imagem hospitalares mantendo a qualidade?",
     "How can the storage taken by hospital scan images be reduced while keeping quality?"),
    ("A adubação com esterco curtido aumentou em dezoito por cento a produtividade do milho em solos arenosos. A "
     "diferença desapareceu nos solos argilosos, que já retinham mais água.",
     "Fertilising with composted manure raised maize yield by eighteen percent on sandy soils. The difference "
     "vanished on clay soils, which already held more water.",
     "Adubo de origem animal ajuda a colheita de cereais em terra com muita areia?",
     "Does animal-based fertiliser help cereal harvests on very sandy land?"),
    ("O ruído de tráfego acima de setenta decibéis nas escolas do centro prejudicou a atenção dos alunos durante as "
     "aulas de leitura. Janelas com vidro duplo reduziram o problema pela metade.",
     "Traffic noise above seventy decibels at downtown schools hurt pupils' attention during reading lessons. Double "
     "glazed windows cut the problem by half.",
     "A barulheira da rua atrapalha a concentração das crianças nas salas de aula?",
     "Does street racket disturb children's concentration in classrooms?"),
    ("A vacina experimental produziu anticorpos em noventa e cinco por cento dos voluntários adultos depois de duas "
     "doses. Os efeitos colaterais foram leves e passaram em até dois dias.",
     "The experimental vaccine produced antibodies in ninety-five percent of adult volunteers after two doses. Side "
     "effects were mild and passed within two days.",
     "Qual a proporção de adultos que desenvolveu defesas imunológicas após receber a imunização de teste?",
     "What share of grown-ups developed immune defences after receiving the trial immunisation?"),
    ("A irrigação por gotejamento economizou quarenta por cento da água em pomares de laranja comparada à irrigação "
     "por aspersão. A produção de frutos permaneceu estável durante as três safras avaliadas.",
     "Drip irrigation saved forty percent of the water in orange orchards compared with sprinkler irrigation. Fruit "
     "output stayed stable over the three harvests assessed.",
     "É possível gastar menos água regando plantações de citros sem perder frutas?",
     "Is it possible to use less water watering citrus plantations without losing fruit?"),
    ("O telhado verde reduziu a temperatura interna do prédio em cinco graus nos dias mais quentes do verão. A camada "
     "de substrato com dez centímetros foi suficiente para o efeito.",
     "The green roof lowered the indoor temperature of the building by five degrees on the hottest summer days. A "
     "ten-centimetre substrate layer was enough for the effect.",
     "Cobrir a laje com plantas deixa o edifício mais fresco nas ondas de calor?",
     "Does covering the slab with plants keep the building cooler during heat waves?"),
    ("Os morcegos frugívoros dispersaram sementes a distâncias de até dois quilômetros da árvore de origem. A "
     "regeneração da floresta foi mais rápida nas clareiras visitadas por eles à noite.",
     "Fruit-eating bats scattered seeds up to two kilometres from the parent tree. Forest regrowth was faster in "
     "clearings visited by them at night.",
     "Qual o papel dos mamíferos voadores noturnos na renovação da mata?",
     "What role do nocturnal flying mammals play in renewing the woodland?"),
    ("A manutenção preditiva baseada em vibração antecipou em média onze dias as falhas dos rolamentos da linha de "
     "produção. As paradas não planejadas caíram de nove para três por trimestre.",
     "Vibration-based predictive maintenance anticipated bearing failures on the production line by eleven days on "
     "average. Unplanned stops fell from nine to three per quarter.",
     "Dá para prever quebra de peças giratórias numa fábrica medindo tremores das máquinas?",
     "Can breakdowns of rotating parts in a factory be foreseen by measuring machine shaking?"),
    ("O cultivo de algas em tanques ao ar livre rendeu vinte toneladas de biomassa por hectare ao ano. O custo de "
     "colheita foi o principal obstáculo para tornar o processo viável.",
     "Open-air tank algae farming yielded twenty tonnes of biomass per hectare per year. Harvesting cost was the main "
     "obstacle to making the process viable.",
     "Quanto material orgânico se obtém criando plantas aquáticas microscópicas em reservatórios abertos?",
     "How much organic material is obtained by raising microscopic water plants in open reservoirs?"),
    ("A leitura em voz alta por quinze minutos diários aumentou o vocabulário das crianças de cinco anos em oitenta "
     "palavras ao fim do semestre. O grupo de controle ampliou apenas trinta.",
     "Reading aloud for fifteen minutes a day increased five-year-olds' vocabulary by eighty words by the end of the "
     "term. The control group grew only thirty.",
     "Ler histórias para os pequenos todos os dias os ajuda a aprender mais termos?",
     "Does reading stories to little ones every day help them learn more words?"),
    ("O desempenho do motor elétrico caiu oito por cento quando a tensão da rede variou além de dez por cento do "
     "nominal. Um estabilizador simples recuperou quase todo o rendimento.",
     "Electric motor performance dropped eight percent when mains voltage varied beyond ten percent of nominal. A "
     "simple stabiliser recovered almost all the efficiency.",
     "O que acontece com a eficiência de máquinas elétricas quando a energia da tomada oscila muito?",
     "What happens to the efficiency of electrical machines when wall power fluctuates a lot?"),
    ("A análise de sedimentos do lago indicou que a concentração de fósforo triplicou em trinta anos. A principal "
     "fonte identificada foi o escoamento de áreas agrícolas vizinhas.",
     "Analysis of the lake sediments indicated that phosphorus concentration tripled in thirty years. The main "
     "source identified was runoff from neighbouring farmland.",
     "De onde vêm os nutrientes que se acumularam no fundo do reservatório natural ao longo das décadas?",
     "Where do the nutrients that piled up on the bed of the natural reservoir over the decades come from?"),
    ("O treinamento intervalado de alta intensidade melhorou o consumo máximo de oxigênio em doze por cento após oito "
     "semanas. Os participantes treinaram três vezes por semana em sessões de vinte minutos.",
     "High-intensity interval training improved maximal oxygen uptake by twelve percent after eight weeks. "
     "Participants trained three times a week in twenty-minute sessions.",
     "Exercícios curtos e intensos alternados com pausas elevam a capacidade respiratória?",
     "Do short intense exercises alternated with rests raise breathing capacity?"),
    ("O índice de reciclagem do município subiu de vinte para trinta e cinco por cento depois da coleta seletiva "
     "porta a porta. A participação foi maior nos bairros que receberam folhetos explicativos.",
     "The municipal recycling rate rose from twenty to thirty-five percent after door-to-door separate collection. "
     "Participation was higher in neighbourhoods that received explanatory leaflets.",
     "A cidade passou a aproveitar mais lixo depois que os caminhões começaram a recolher material separado nas casas?",
     "Did the city start reusing more waste once trucks began picking up sorted material at homes?"),
)

PT_FIRST = ("Marlene", "Ottavio", "Ilvanete", "Cassiano", "Dolores", "Everaldo", "Fabrício", "Gisele", "Hermínio",
            "Jaqueline", "Leopoldo", "Nadir", "Osvaldo", "Querino", "Rosália", "Telmo")
PT_LAST = ("Quaresmini", "Valdemarin", "Pescarolo", "Brandalise", "Tedeschi", "Marquardt", "Zanotelli", "Ferrabuto",
           "Gorgulho", "Hallmann", "Ibiapina", "Junqueirão", "Kowarick", "Lamounier", "Nogaretti", "Orsolini")


# ══ funções puras (cobertas por tests/test_measure_index_corpus.py) ═══════════════════════════════
def _rng(seed: int):
    state = (seed * 2654435761 + 12345) % (1 << 32) or 1

    def next_int(bound: int) -> int:
        nonlocal state
        state = (state * 1664525 + 1013904223) % (1 << 32)
        return (state >> 8) % bound

    return next_int


def gibberish_word(rand) -> str:
    return "".join(CONSONANTS[rand(len(CONSONANTS))] + VOWELS[rand(len(VOWELS))] for _ in range(2 + rand(3)))


def filler_text(seed: int, target_chars: int = 1700) -> str:
    """Texto de enchimento determinístico (palavras genéricas e sílabas sem sentido), `target_chars` aproximados."""
    rand = _rng(seed)
    words: list[str] = []
    size = 0
    while size < target_chars:
        word = GENERIC_WORDS[rand(len(GENERIC_WORDS))] if rand(3) == 0 else gibberish_word(rand)
        words.append(word)
        size += len(word) + 1
        if rand(14) == 0:
            words[-1] += "."
    return " ".join(words).strip() + "."


def acronym_for(index: int) -> str:
    rand = _rng(9000 + index)
    letters = "".join(chr(ord("A") + rand(26)) for _ in range(3))
    return f"{letters}-{100 + index * 7 + rand(5)}"


def table_number_for(index: int) -> str:
    return f"{20 + index // 4}.{index % 4 + 1}"


def person_for(index: int) -> str:
    return f"{PT_FIRST[index % len(PT_FIRST)]} {PT_LAST[(index * 5 + 3) % len(PT_LAST)]}"


def needle_sentence(kind: str, term: str, lang: str) -> str:
    if kind == "acronym":
        return ("Neste relatório, a sigla %s designa o procedimento de calibração descrito na seção anterior."
                if lang == "pt" else "In this report, the acronym %s names the calibration procedure described in the "
                                      "previous section.") % term
    if kind == "table":
        return ("Tabela %s - Distribuição das amostras por lote de coleta." if lang == "pt"
                else "Table %s - Distribution of samples by collection batch.") % term
    if kind == "name":
        return ("A coordenação da etapa ficou a cargo de %s, responsável pelo registro dos resultados."
                if lang == "pt" else "The stage was coordinated by %s, who was responsible for recording the "
                                      "results.") % term
    raise ValueError(f"tipo de agulha desconhecido: {kind}")


def exact_query(kind: str, term: str, lang: str) -> str:
    if kind == "table":
        return ("Tabela " if lang == "pt" else "Table ") + term
    return term


def plan_corpus(docs: int, pages: int, exact_per_kind: int = 8) -> dict:
    """Plano determinístico: documentos, páginas-agulha e consultas com a resposta conhecida por construção."""
    if docs < 1 or pages < 2:
        raise ValueError("docs >= 1 e pages >= 2")
    needle_count = len(TOPICS) + 3 * exact_per_kind
    total = docs * pages
    if needle_count > total:
        raise ValueError("o acervo é pequeno demais para as agulhas pedidas")
    stride = max(1, total // needle_count)
    positions = [(i * stride + (i * 7) % max(1, stride)) % total for i in range(needle_count)]
    if len(set(positions)) != needle_count:  # colisão: cai para posições sequenciais espaçadas
        positions = [i * stride for i in range(needle_count)]
    queries = []
    kinds = ["paraphrase"] * len(TOPICS) + [k for k in ("acronym", "table", "name") for _ in range(exact_per_kind)]
    counters = {"acronym": 0, "table": 0, "name": 0}
    for n, (kind, pos) in enumerate(zip(kinds, positions)):
        doc, page = divmod(pos, pages)
        item = {"id": f"q{n + 1:03d}", "kind": kind, "document": f"doc-{doc + 1:03d}.pdf", "page": page + 1}
        if kind == "paraphrase":
            pt, en, qpt, qen = TOPICS[n]
            lang = "pt" if n % 2 == 0 else "en"
            item.update(lang=lang, text=pt if lang == "pt" else en, query=qpt if lang == "pt" else qen)
        else:
            idx = counters[kind]
            counters[kind] += 1
            lang = "pt" if idx % 2 == 0 else "en"
            term = {"acronym": acronym_for, "table": table_number_for, "name": person_for}[kind](idx)
            item.update(lang=lang, term=term, text=needle_sentence(kind, term, lang),
                        query=exact_query(kind, term, lang))
        queries.append(item)
    return {"documents": [f"doc-{d + 1:03d}.pdf" for d in range(docs)], "pages_per_document": pages,
            "queries": queries}


def page_text(plan: dict, doc_index: int, page: int) -> str:
    """Texto de uma página (1-based): enchimento + agulha, se houver."""
    name = plan["documents"][doc_index]
    parts = [filler_text(doc_index * 1000 + page, 900)]
    for q in plan["queries"]:
        if q["document"] == name and q["page"] == page:
            parts.append(q["text"])
    parts.append(filler_text(doc_index * 1000 + page + 500, 800))
    return "\n\n".join(parts)


STUFFED_NAME = "doc-recheado.pdf"
STUFFED_REPEATS = 60


def stuffed_cases(plan: dict) -> list[dict]:
    """Caso observacional de documento recheado de palavras-chave (tarefa 12.4.5): uma página que repete o termo
    exato de duas consultas-agulha (uma sigla e um nome) muitas vezes. Só medição, sem requisito de mitigação."""
    cases = []
    for page, kind in enumerate(("acronym", "name"), start=1):
        target = next(q for q in plan["queries"] if q["kind"] == kind)
        cases.append({"document": STUFFED_NAME, "page": page, "term": target["term"], "kind": kind,
                      "repeats": STUFFED_REPEATS, "true_query_id": target["id"]})
    return cases


def stuffed_page_text(case: dict) -> str:
    return " ".join([case["term"]] * case["repeats"]) + "\n\n" + filler_text(777 + case["page"], 400)


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


# ══ geração dos PDFs (fpdf2) ══════════════════════════════════════════════════════════════════════
def _latin1(text: str) -> str:
    return text.encode("latin-1", errors="replace").decode("latin-1")


def write_pdf(path: Path, plan: dict, doc_index: int) -> None:
    from fpdf import FPDF

    pdf = FPDF()
    pdf.set_creation_date(datetime(2026, 1, 1, tzinfo=timezone.utc))  # saída reproduzível: mesmo SHA-256
    for page in range(1, plan["pages_per_document"] + 1):
        pdf.add_page()
        pdf.set_font("Helvetica", "B", 15)
        pdf.cell(0, 10, f"Section {doc_index + 1}.{page}", new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", size=11)
        for paragraph in page_text(plan, doc_index, page).split("\n\n"):
            pdf.multi_cell(0, 6, _latin1(paragraph))
            pdf.ln(2)
    pdf.output(str(path))


def write_stuffed_pdf(path: Path, cases: list[dict]) -> None:
    from fpdf import FPDF

    pdf = FPDF()
    pdf.set_creation_date(datetime(2026, 1, 1, tzinfo=timezone.utc))
    for case in cases:
        pdf.add_page()
        pdf.set_font("Helvetica", size=11)
        for paragraph in stuffed_page_text(case).split("\n\n"):
            pdf.multi_cell(0, 6, _latin1(paragraph))
            pdf.ln(2)
    pdf.output(str(path))


def make_corpus(directory: Path, docs: int, pages: int) -> dict:
    import pypdfium2 as pdfium

    directory.mkdir(parents=True, exist_ok=True)
    plan = plan_corpus(docs, pages)
    entries = []
    for index, name in enumerate(plan["documents"]):
        path = directory / name
        write_pdf(path, plan, index)
        document = pdfium.PdfDocument(str(path))
        count = len(document)
        document.close()
        if count != pages:
            raise RuntimeError(f"{name}: {count} páginas no PDF, esperadas {pages} (texto de página longo demais)")
        entries.append({"name": name, "pages": count, "bytes": path.stat().st_size, "sha256": sha256_of(path)})
    cases = stuffed_cases(plan)
    stuffed_path = directory / STUFFED_NAME
    write_stuffed_pdf(stuffed_path, cases)
    stuffed = {"name": STUFFED_NAME, "pages": len(cases), "bytes": stuffed_path.stat().st_size,
               "sha256": sha256_of(stuffed_path)}
    manifest = {"schema": SCHEMA, "generator": "tools/measure_index_corpus.py", "docs": docs, "pages": pages,
                "documents": entries, "stuffed_document": stuffed, "stuffed_cases": cases,
                "queries": plan["queries"]}
    (directory / "manifesto.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1) + "\n",
                                             encoding="utf-8")
    return manifest


def verify_corpus(directory: Path) -> list[str]:
    """Problemas do lote em relação ao manifesto (vazio = íntegro)."""
    manifest = json.loads((directory / "manifesto.json").read_text(encoding="utf-8"))
    problems = []
    for entry in [*manifest["documents"], manifest["stuffed_document"]]:
        path = directory / entry["name"]
        if not path.is_file():
            problems.append(f"{entry['name']}: ausente")
        elif sha256_of(path) != entry["sha256"]:
            problems.append(f"{entry['name']}: SHA-256 diferente do manifesto")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    sub = parser.add_subparsers(dest="command", required=True)
    mk = sub.add_parser("make", help="gera os PDFs e o manifesto")
    mk.add_argument("--dir", required=True)
    mk.add_argument("--docs", type=int, default=DEFAULT_DOCS)
    mk.add_argument("--pages", type=int, default=DEFAULT_PAGES)
    vf = sub.add_parser("verify", help="confere o lote contra o manifesto")
    vf.add_argument("--dir", required=True)
    args = parser.parse_args(argv)
    if args.command == "make":
        manifest = make_corpus(Path(args.dir), args.docs, args.pages)
        print(f"{len(manifest['documents'])} PDFs, {manifest['pages']} páginas cada, {len(manifest['queries'])} consultas")
        return 0
    problems = verify_corpus(Path(args.dir))
    for problem in problems:
        print(problem, file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
