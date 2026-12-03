"""Resumo da Folha de Pagamento (relatório mensal da folha, em Courier) em planilha organizada.

O relatório tem, por empresa/CNPJ e competência ("Processamento: 07/2026"):
- seções "VALORES DA FOLHA", "VALORES DE FERIAS", "VALORES DE RESCISAO" (e outras "VALORES DE …"),
  com os eventos em duas colunas lado a lado ("código  descrição  referência  valor"): primeiro os
  vencimentos, depois de uma linha em branco os descontos, e a linha "TOTAL VENCIMENTOS … TOTAL
  DESCONTOS … LIQUIDO …";
- o "RESUMO GERAL" com os blocos I.N.S.S., F.G.T.S. e I.R.R.F., os totais gerais, a quantidade de
  funcionários e as provisões de férias e 13º, em pares "rótulo  valor".

Como a fonte é de largura fixa, cada linha é remontada pela posição dos caracteres, igual ao papel.
"""
import re
from dataclasses import dataclass, field
from decimal import Decimal
from io import BytesIO

from .extrato_planilha import sem_acento

_NUM = r"\d{1,3}(?:\.\d{3})*,\d{2,4}"
_EVENTO = re.compile(rf"(?<![\d.,/])(?P<cod>\d{{1,4}})\s+(?P<desc>\S.*?)(?:\s+(?P<ref>{_NUM}))?\s+(?P<valor>\d{{1,3}}(?:\.\d{{3}})*,\d{{2}})(?=\s|$)")
_TOTAIS = re.compile(rf"TOTAL VENCIMENTOS\s+(?P<v>{_NUM})\s+TOTAL DESCONTOS\s+(?P<d>{_NUM})\s+(?P<rot>\S.*?)\s+(?P<l>-?{_NUM})\s*$")
_SECAO = re.compile(r"^_+\s*VALORES\s+D[AEO]S?\s+(?P<nome>[^_]+?)\s*_+$")
_GRUPO = re.compile(r"^_+\s*(?P<nome>[^_]+?)\s*_+$")
_PAR = re.compile(rf"(?P<rot>\S.*?)(?:\s*:\s*(?P<int>\d+)|\s+(?P<num>-?{_NUM}))(?=\s{{2,}}|\s*$)")

NOMES_SECAO = {"FOLHA": "Folha", "FERIAS": "Férias", "RESCISAO": "Rescisão", "ADIANTAMENTO": "Adiantamento",
               "DECIMO TERCEIRO": "13º salário", "13O. SALARIO": "13º salário"}


def _dec(t):
    return Decimal(t.replace(".", "").replace(",", "."))


@dataclass
class Evento:
    secao: str
    codigo: int
    descricao: str
    referencia: Decimal | None
    valor: Decimal
    tipo: str = ""  # "Vencimento" / "Desconto"
    bloco: int = 0  # blocos separados por linha em branco dentro da seção


@dataclass
class Secao:
    nome: str
    eventos: list = field(default_factory=list)
    vencimentos: Decimal | None = None  # totais impressos no relatório
    descontos: Decimal | None = None
    rotulo_liquido: str = "Líquido"
    liquido: Decimal | None = None


@dataclass
class ResumoFolha:
    empresa: str = ""
    cnpj: str = ""
    competencia: str = ""
    pagamento: str = ""
    secoes: list = field(default_factory=list)
    geral: list = field(default_factory=list)  # [(grupo, rótulo, valor)]

    @property
    def eventos(self):
        return [e for s in self.secoes for e in s.eventos]


def _linhas(page):
    """Linhas da página como no papel: [(topo, texto)], cada caractere na sua coluna."""
    chars = [c for c in page.chars if c["text"].strip()]
    if not chars:
        return []
    larguras = sorted(c["x1"] - c["x0"] for c in chars)
    passo = larguras[len(larguras) // 2] or 6.0
    por_linha = {}
    for c in chars:
        topo = round(c["top"])
        chave = next((k for k in (topo, topo - 1, topo + 1) if k in por_linha), topo)
        por_linha.setdefault(chave, []).append(c)
    linhas = []
    for topo in sorted(por_linha):
        buf = []
        for c in sorted(por_linha[topo], key=lambda c: c["x0"]):
            col = int(round(c["x0"] / passo))
            if col < len(buf):
                col = len(buf)
            buf.extend(" " * (col - len(buf)))
            buf.append(c["text"])
        linhas.append((topo, "".join(buf).rstrip()))
    return linhas


def e_resumo_folha(pdf):
    if not pdf.pages:
        return False
    texto = sem_acento(pdf.pages[0].extract_text() or "")
    return "RESUMO DA FOLHA DE PAGAMENTO" in texto and "VALORES D" in texto and "PROCESSAMENTO" in texto


def _cabecalho(res, linha):
    if "RESUMO DA FOLHA DE PAGAMENTO" in linha:
        res.empresa = res.empresa or linha.split("RESUMO DA FOLHA DE PAGAMENTO")[0].strip()
        return True
    if "Processamento" in linha or re.search(r"\bPag:\s*\d+", linha):
        if not res.cnpj and (m := re.search(r"\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}|\d{3}\.\d{3}\.\d{3}-\d{2}", linha)):
            res.cnpj = m[0]
        if not res.competencia and (m := re.search(r"Processamento\s*:\s*(\d{2}/\d{4})", linha)):
            res.competencia = m[1]
        if not res.pagamento and (m := re.search(r"Pagamento\s*:\s*(\d{2}/\d{2}/\d{4})", linha)):
            res.pagamento = m[1]
        return True
    return False


def _nome_secao(bruto):
    t = re.sub(r"\s+", " ", sem_acento(bruto)).strip()
    return NOMES_SECAO.get(t, t.title())


def _grupo_geral(rotulo, atual):
    t = sem_acento(rotulo).upper()
    if t.startswith(("PROVISAO", "TOTAL PROVISAO")):
        return "Provisões"
    if "FUNCIONARIOS" in t or "MOVTOS" in t or "AFASTADOS" in t:
        return "Funcionários"
    return atual


def ler(pdf):
    res = ResumoFolha()
    secao = None
    no_geral = False
    grupo = ""
    for page in pdf.pages:
        topo_anterior = None
        for topo, linha in _linhas(page):
            texto = linha.strip()
            if not texto or _cabecalho(res, texto):
                continue
            if no_geral:
                if re.fullmatch(r"_+", texto):
                    grupo = "Totais"
                    continue
                if m := _GRUPO.match(texto):
                    grupo = m["nome"].strip()
                    continue
                pares = list(_PAR.finditer(texto))
                if not pares:
                    if "RESUMOGERAL" not in re.sub(r"\s", "", texto):
                        res.geral.append((grupo, re.sub(r"\s{2,}", " ", texto), None))
                    continue
                for p in pares:
                    rotulo = re.sub(r"\s+", " ", p["rot"]).strip()
                    valor = int(p["int"]) if p["int"] is not None else _dec(p["num"].lstrip("-")) * (
                        -1 if p["num"].startswith("-") else 1)
                    res.geral.append((_grupo_geral(rotulo, grupo), rotulo, valor))
                continue
            if "RESUMOGERAL" in re.sub(r"\s", "", texto):
                no_geral, secao, grupo = True, None, ""
                continue
            if m := _SECAO.match(texto):
                secao = Secao(_nome_secao(m["nome"]))
                res.secoes.append(secao)
                topo_anterior = None
                continue
            if secao is None:
                continue
            if m := _TOTAIS.search(texto):
                secao.vencimentos, secao.descontos, secao.liquido = _dec(m["v"]), _dec(m["d"]), _dec(m["l"].lstrip("-"))
                if m["l"].startswith("-"):
                    secao.liquido = -secao.liquido
                secao.rotulo_liquido = re.sub(r"\s+", " ", m["rot"]).strip().title()
                continue
            if re.fullmatch(r"_+", texto):
                continue
            eventos = list(_EVENTO.finditer(texto))
            if not eventos:
                continue
            bloco = secao.eventos[-1].bloco if secao.eventos else 0
            if topo_anterior is not None and secao.eventos and topo - topo_anterior > _altura(page) * 1.6:
                bloco += 1  # linha em branco: dos vencimentos para os descontos
            for e in eventos:
                secao.eventos.append(Evento(
                    secao.nome, int(e["cod"]), re.sub(r"\s+", " ", e["desc"]).strip(),
                    _dec(e["ref"]) if e["ref"] else None, _dec(e["valor"]), bloco=bloco))
            topo_anterior = topo
    for s in res.secoes:
        _classificar(s)
    return res


def _altura(page):
    tamanhos = sorted(c["size"] for c in page.chars[:200]) or [10]
    return tamanhos[len(tamanhos) // 2]


def _classificar(secao):
    """Vencimentos (primeiro bloco) e descontos (os seguintes), conferidos com os totais do relatório;
    se a linha em branco não separar certo, procura o ponto em que a soma bate com o total."""
    ev = secao.eventos
    if not ev:
        return
    corte = next((i for i, e in enumerate(ev) if e.bloco > ev[0].bloco), len(ev))
    if secao.vencimentos is not None and sum((e.valor for e in ev[:corte]), Decimal(0)) != secao.vencimentos:
        soma = Decimal(0)
        for i, e in enumerate(ev):
            soma += e.valor
            if soma == secao.vencimentos and (secao.descontos is None or
                                              sum((x.valor for x in ev[i + 1:]), Decimal(0)) == secao.descontos):
                corte = i + 1
                break
    for i, e in enumerate(ev):
        e.tipo = "Vencimento" if i < corte else "Desconto"


def planilha(res, wb=None, sufixo=""):
    """Planilha do resumo da folha: Eventos, Totais (conferidos com o relatório) e Resumo geral.
    Sozinha devolve o .xlsx em bytes; com wb acrescenta as abas (com o sufixo) e devolve o wb."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    from openpyxl.workbook.properties import CalcProperties

    MOEDA = '#,##0.00;[Red]\\-#,##0.00;\\-'
    cab_fonte = Font(bold=True, color="FFFFFF", size=11)
    cab_fundo = PatternFill("solid", fgColor="1F3864")
    normal, negrito, azul = Font(size=10), Font(bold=True, size=10), Font(color="0000FF", size=10)
    cinza = PatternFill("solid", fgColor="F2F2F2")
    titulo = " — ".join(x for x in (res.empresa, f"CNPJ {res.cnpj}" if res.cnpj else "") if x)
    subtitulo = "Resumo da folha de pagamento" + (f" — competência {res.competencia}" if res.competencia else "") + (
        f" — pagamento {res.pagamento}" if res.pagamento else "")

    def nome(base):
        return (base[:31 - len(sufixo)] + sufixo) if sufixo else base[:31]

    def ref(ws):
        return ws.title if ws.title.isalnum() else "'" + ws.title.replace("'", "''") + "'"

    def topo(ws, colunas, larguras):
        ws["A1"], ws["A2"] = titulo, subtitulo
        ws["A1"].font, ws["A2"].font = Font(bold=True, size=12), normal
        for i, (t, w) in enumerate(zip(colunas, larguras), start=1):
            c = ws.cell(4, i, t)
            c.font, c.fill = cab_fonte, cab_fundo
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            ws.column_dimensions[get_column_letter(i)].width = w
        ws.row_dimensions[4].height = 30
        ws.freeze_panes = "A5"

    sozinha = wb is None
    if sozinha:
        wb = Workbook()
        ws_ev = wb.active
        ws_ev.title = nome("Eventos")
    else:
        ws_ev = wb.create_sheet(nome("Eventos"))
    ws_tot = wb.create_sheet(nome("Totais"))
    ws_ger = wb.create_sheet(nome("Resumo geral"))

    # ---- Eventos
    topo(ws_ev, ["Seção", "Tipo", "Código", "Descrição", "Referência", "Valor (R$)"], [12, 12, 9, 36, 13, 16])
    r = 4
    for e in res.eventos:
        r += 1
        for col, v in enumerate((e.secao, e.tipo, e.codigo, e.descricao, e.referencia, e.valor), start=1):
            ws_ev.cell(r, col, v).font = normal
        ws_ev.cell(r, 5).number_format = "#,##0.00##"
        ws_ev.cell(r, 6).number_format = MOEDA
    ultima = max(r, 5)
    ws_ev.auto_filter.ref = f"A4:F{ultima}"

    # ---- Totais: soma dos eventos (fórmula) x total impresso no relatório
    colunas = ["Seção", "Vencimentos (soma)", "Descontos (soma)", "Líquido (soma)",
               "Vencimentos (relatório)", "Descontos (relatório)", "Líquido (relatório)", "Confere"]
    topo(ws_tot, colunas, [14, 17, 17, 17, 17, 17, 17, 10])
    E = ref(ws_ev)
    r = 4
    for s in res.secoes:
        r += 1
        ws_tot.cell(r, 1, s.nome).font = normal
        for col, tipo in ((2, "Vencimento"), (3, "Desconto")):
            ws_tot.cell(r, col, f'=SUMIFS({E}!$F$5:$F${ultima},{E}!$A$5:$A${ultima},$A{r},'
                                f'{E}!$B$5:$B${ultima},"{tipo}")')
        ws_tot.cell(r, 4, f"=B{r}-C{r}")
        for col, v in ((5, s.vencimentos), (6, s.descontos), (7, s.liquido)):
            ws_tot.cell(r, col, v).font = azul
        ws_tot.cell(r, 8, f'=IF(AND(ROUND(B{r}-E{r},2)=0,ROUND(C{r}-F{r},2)=0),"OK","DIVERGE")')
        for col in range(2, 8):
            ws_tot.cell(r, col).number_format = MOEDA
            if col < 5:
                ws_tot.cell(r, col).font = normal
        ws_tot.cell(r, 8).font = normal
    if res.secoes:
        primeira, fim = 5, r
        r += 1
        ws_tot.cell(r, 1, "TOTAL GERAL")
        for col in range(2, 8):
            L = get_column_letter(col)
            ws_tot.cell(r, col, f"=SUM({L}{primeira}:{L}{fim})").number_format = MOEDA
        ws_tot.cell(r, 8, f'=IF(AND(ROUND(B{r}-E{r},2)=0,ROUND(C{r}-F{r},2)=0),"OK","DIVERGE")')
        for col in range(1, 9):
            ws_tot.cell(r, col).font, ws_tot.cell(r, col).fill = negrito, cinza
        # totais gerais impressos no Resumo Geral, para conferir a soma das seções
        impressos = {sem_acento(rot).upper(): v for _, rot, v in res.geral}
        for rotulo, col in (("TOTAL GERAL DE VENCIMENTOS", 2), ("TOTAL GERAL DE DESCONTOS", 3)):
            if isinstance(impressos.get(rotulo), Decimal):
                r += 2 if col == 2 else 1
                ws_tot.cell(r, 1, rotulo.capitalize() + " (resumo geral)").font = normal
                ws_tot.cell(r, 2, impressos[rotulo]).font = azul
                ws_tot.cell(r, 2).number_format = MOEDA
                ws_tot.cell(r, 3, f'=IF(ROUND(B{r}-{get_column_letter(col)}{fim + 1},2)=0,"OK","DIVERGE")').font = normal
        ws_tot.column_dimensions["A"].width = 38

    # ---- Resumo geral
    topo(ws_ger, ["Grupo", "Descrição", "Valor"], [16, 46, 17])
    r = 4
    for grupo, rotulo, valor in res.geral:
        r += 1
        ws_ger.cell(r, 1, grupo or None).font = normal
        ws_ger.cell(r, 2, rotulo).font = normal
        c = ws_ger.cell(r, 3, valor)
        c.font = normal
        if isinstance(valor, Decimal):
            c.number_format = "#,##0.00##" if "%" in rotulo else MOEDA
    ws_ger.auto_filter.ref = f"A4:C{max(r, 5)}"

    wb.calculation = CalcProperties(fullCalcOnLoad=True)
    if not sozinha:
        return wb
    saida = BytesIO()
    wb.save(saida)
    return saida.getvalue()
