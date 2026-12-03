"""Resumo da Folha de Pagamento (relatório "RESUMO DA FOLHA DE PAGAMENTO", impressão RDPrint) em Excel.

O relatório traz, para a folha do mês, as férias e as rescisões, as rubricas em duas colunas por
linha (código, descrição, referência e valor) — primeiro os vencimentos, depois os descontos,
separados por uma linha em branco — e os totais; depois o resumo geral (INSS, FGTS, IRRF,
totais, quantidade de funcionários e provisões) em pares "rótulo valor".

A planilha confere a soma das rubricas com os totais impressos de cada seção.
"""
import re
from dataclasses import dataclass, field
from decimal import Decimal

_VALOR = re.compile(r"^-?\d{1,3}(?:\.\d{3})*,\d{2,4}$")
_INTEIRO = re.compile(r"^\d+$")


def _dec(t):
    return Decimal(t.replace(".", "").replace(",", "."))


@dataclass
class Rubrica:
    secao: str
    tipo: str  # "Vencimento" ou "Desconto"
    codigo: int
    descricao: str
    referencia: Decimal | None
    valor: Decimal


@dataclass
class ResumoFolha:
    empresa: str = ""
    cnpj: str = ""
    competencia: str = ""
    pagamento: str = ""
    rubricas: list = field(default_factory=list)
    totais: dict = field(default_factory=dict)  # seção -> {"Vencimentos": v, "Descontos": v, "Líquido": v}
    geral: list = field(default_factory=list)   # (grupo, rótulo, valor)

    @property
    def secoes(self):
        return list(dict.fromkeys([r.secao for r in self.rubricas] + list(self.totais)))


def e_resumo_folha(pdf):
    if not pdf.pages:
        return False
    texto = pdf.pages[0].extract_text() or ""
    return "RESUMO DA FOLHA DE PAGAMENTO" in texto and "Processamento:" in texto and "VALORES D" in texto


def _linhas(page):
    """Palavras da página agrupadas por linha: [(topo, [palavras])]."""
    linhas = {}
    for w in page.extract_words(x_tolerance=1.5, y_tolerance=2):
        linhas.setdefault(round(w["top"] / 2), []).append(w)
    return [(min(w["top"] for w in ws), sorted(ws, key=lambda w: w["x0"])) for _, ws in sorted(linhas.items())]


def _meio(linhas, largura):
    """Onde começa a coluna da direita: posição mais comum do código da 2ª rubrica da linha."""
    posicoes = {}
    for _, ws in linhas:
        for w in ws[1:]:
            if _INTEIRO.match(w["text"]) and largura * 0.3 < w["x0"] < largura * 0.7:
                posicoes[round(w["x0"])] = posicoes.get(round(w["x0"]), 0) + 1
                break
    return (max(posicoes, key=posicoes.get) - 3) if posicoes else largura / 2


def _rubrica(ws):
    """[palavras] de meia linha -> (código, descrição, referência, valor) ou None."""
    textos = [w["text"] for w in ws]
    if len(textos) < 3 or not _INTEIRO.match(textos[0]) or not _VALOR.match(textos[-1]):
        return None
    valor = _dec(textos[-1])
    resto = textos[1:-1]
    ref = None
    if resto and _VALOR.match(resto[-1]):
        ref = _dec(resto.pop())
    return int(textos[0]), " ".join(resto), ref, valor


def _pares(ws):
    """Meia linha do resumo geral -> [(rótulo, valor)]: o valor é o último número, ou o número
    seguido de um novo rótulo "X:" (ex.: "%EMPRESA: 0,00 %FPAS: 0,00")."""
    textos = [w["text"] for w in ws]
    pares, rotulo = [], []
    for i, t in enumerate(textos):
        numero = _VALOR.match(t) or _INTEIRO.match(t)
        ultimo = i == len(textos) - 1
        if numero and rotulo and (ultimo or textos[i + 1].endswith(":")):
            nome = " ".join(rotulo).rstrip(" :").strip()
            pares.append((nome, _dec(t) if "," in t else int(t)))
            rotulo = []
        else:
            rotulo.append(t)
    return pares


_SECOES = {"FOLHA": "Folha", "FERIAS": "Férias", "RESCISAO": "Rescisão"}


def ler(pdf):
    r = ResumoFolha()
    secao = None          # seção de rubricas em andamento
    tipo = "Vencimento"
    ultimo_topo = None
    grupo = None          # grupo do resumo geral
    no_geral = False
    pendentes = {}        # seção -> [rubricas] (tipo decidido no fim, pelos totais)
    for n, page in enumerate(pdf.pages):
        linhas = _linhas(page)
        meio = _meio(linhas, page.width)
        for topo, ws in linhas:
            texto = " ".join(w["text"] for w in ws)
            if n == 0 and not r.empresa and "RESUMO DA FOLHA" in texto:
                r.empresa = texto.split("RESUMO DA FOLHA")[0].strip()
                continue
            m = re.search(r"^([\d./-]{14,18})\s+Processamento:\s*(\d{2}/\d{4})\s+Pagamento\s*:\s*(\d{2}/\d{2}/\d{4})", texto)
            if m:
                r.cnpj, r.competencia, r.pagamento = m[1], m[2], m[3]
                ultimo_topo = None
                continue
            if "RESUMO DA FOLHA" in texto:
                continue
            limpo = texto.replace("_", " ").strip()
            if set(texto) <= {"_", " "}:  # linha separadora
                if no_geral:
                    grupo = None
                continue
            sec = re.match(r"VALORES D[AE] (\w+)", limpo)
            if sec:
                secao, tipo, ultimo_topo = _SECOES.get(sec[1], sec[1].title()), "Vencimento", None
                pendentes.setdefault(secao, [])
                continue
            if re.fullmatch(r"R\s*E\s*S\s*U\s*M\s*O\s*G\s*E\s*R\s*A\s*L", limpo):
                no_geral, secao = True, None
                continue
            if secao:
                tot = re.search(r"TOTAL VENCIMENTOS\s+([\d.,]+)\s+TOTAL DESCONTOS\s+([\d.,]+)\s+(?:TOTAL )?LIQUIDO\s*\w*\s+([\d.,]+)", texto)
                if tot:
                    r.totais[secao] = {"Vencimentos": _dec(tot[1]), "Descontos": _dec(tot[2]), "Líquido": _dec(tot[3])}
                    secao = None
                    continue
                # linha em branco entre vencimentos e descontos (salto maior que uma linha)
                if ultimo_topo is not None and topo - ultimo_topo > 15 and pendentes[secao]:
                    tipo = "Desconto"
                ultimo_topo = topo
                for metade in ([w for w in ws if w["x0"] < meio], [w for w in ws if w["x0"] >= meio]):
                    item = _rubrica(metade)
                    if item:
                        pendentes[secao].append(Rubrica(secao, tipo, *item))
                continue
            if no_geral or n > 0:
                cab = re.fullmatch(r"(I\.N\.S\.S\.|F\.G\.T\.S\.|I\.R\.R\.F\.)", limpo)
                if cab:
                    grupo = {"I.N.S.S.": "INSS", "F.G.T.S.": "FGTS", "I.R.R.F.": "IRRF"}[cab[1]]
                    continue
                for metade in ([w for w in ws if w["x0"] < 270 * page.width / 481],
                               [w for w in ws if w["x0"] >= 270 * page.width / 481]):
                    for rotulo, valor in _pares(metade):
                        g = grupo or ("Provisões" if rotulo.startswith(("PROVISAO", "TOTAL PROVISAO")) else "Totais")
                        r.geral.append((g, rotulo, valor))
    # vencimento x desconto: confere com os totais; se a linha em branco não separou, acha o corte pela soma
    for sec, lista in pendentes.items():
        tot = r.totais.get(sec)
        if tot and sum((x.valor for x in lista if x.tipo == "Vencimento"), Decimal(0)) != tot["Vencimentos"]:
            soma = Decimal(0)
            for k, x in enumerate(lista):
                soma += x.valor
                if soma == tot["Vencimentos"]:
                    for j, y in enumerate(lista):
                        y.tipo = "Vencimento" if j <= k else "Desconto"
                    break
        r.rubricas.extend(lista)
    return r


# ---------------------------------------------------------------- planilha

def planilha(resumos, wb=None):
    """[ResumoFolha] -> .xlsx (bytes); com `wb`, acrescenta as abas nele e devolve o wb."""
    from io import BytesIO

    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    unicos = {}
    for r in resumos:  # o mesmo resumo enviado duas vezes conta uma vez só
        unicos.setdefault((r.cnpj, r.competencia, r.pagamento), r)
    resumos = list(unicos.values())
    proprio = wb is None
    if proprio:
        wb = Workbook()
        wb.remove(wb.active)
    MOEDA = '#,##0.00;[Red]\\-#,##0.00;\\-'
    cab_fonte, cab_fundo = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="1F3864")
    varios = len(resumos) > 1

    def cabecalho(ws, linha, textos):
        for i, t in enumerate(textos, start=1):
            c = ws.cell(linha, i, t)
            c.font, c.fill = cab_fonte, cab_fundo
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    def larguras(ws, lista):
        for i, w in enumerate(lista, start=1):
            ws.column_dimensions[get_column_letter(i)].width = w

    # --- Rubricas (todas, uma por linha)
    rub = wb.create_sheet("Rubricas")
    pre = ["Empresa", "CNPJ", "Competência"] if varios else []
    cabecalho(rub, 1, pre + ["Seção", "Tipo", "Código", "Descrição", "Referência", "Valor (R$)"])
    for r in resumos:
        for x in r.rubricas:
            rub.append(([r.empresa, r.cnpj, r.competencia] if varios else [])
                       + [x.secao, x.tipo, x.codigo, x.descricao, x.referencia, x.valor])
            rub.cell(rub.max_row, len(pre) + 5).number_format = "#,##0.00##"
            rub.cell(rub.max_row, len(pre) + 6).number_format = MOEDA
    ultima = rub.max_row
    larguras(rub, ([40, 20, 12] if varios else []) + [11, 12, 9, 38, 13, 15])
    rub.freeze_panes = rub.cell(2, 1)
    rub.auto_filter.ref = rub.dimensions
    L = {nome: get_column_letter(len(pre) + i) for i, nome in enumerate(
        ["secao", "tipo", "codigo", "descricao", "ref", "valor"], start=1)}
    faixa = lambda col: f"Rubricas!${L[col]}$2:${L[col]}${max(ultima, 2)}"  # noqa: E731
    faixa_pre = lambda i: f"Rubricas!${get_column_letter(i)}$2:${get_column_letter(i)}${max(ultima, 2)}"  # noqa: E731

    # --- Resumo (conferência por seção)
    res = wb.create_sheet("Resumo", 0)
    linha = 1
    for r in resumos:
        res.cell(linha, 1, r.empresa).font = Font(bold=True, size=12)
        res.cell(linha + 1, 1, f"CNPJ {r.cnpj} — competência {r.competencia} — pagamento {r.pagamento}")
        linha += 3
        cabecalho(res, linha, ["Seção", "Vencimentos (rubricas)", "Descontos (rubricas)", "Líquido",
                               "Vencimentos (relatório)", "Descontos (relatório)", "Líquido (relatório)", "Confere"])
        for sec in r.secoes:
            linha += 1
            filtro = f',{faixa_pre(3)},"{r.competencia}",{faixa_pre(2)},"{r.cnpj}"' if varios else ""
            res.cell(linha, 1, sec)
            for col, tipo in ((2, "Vencimento"), (3, "Desconto")):
                res.cell(linha, col, f'=SUMIFS({faixa("valor")},{faixa("secao")},$A{linha},'
                                     f'{faixa("tipo")},"{tipo}"{filtro})')
            res.cell(linha, 4, f"=B{linha}-C{linha}")
            tot = r.totais.get(sec, {})
            for col, chave in ((5, "Vencimentos"), (6, "Descontos"), (7, "Líquido")):
                c = res.cell(linha, col, tot.get(chave))
                c.font = Font(color="0000FF")
            res.cell(linha, 8, f'=IF(AND(ROUND(B{linha}-E{linha},2)=0,ROUND(C{linha}-F{linha},2)=0,'
                               f'ROUND(D{linha}-G{linha},2)=0),"OK","DIVERGE")')
            for col in range(2, 8):
                res.cell(linha, col).number_format = MOEDA
        linha += 2
        nomes = {"VALOR I.N.S.S. DO MES A RECOLHER": "INSS do mês a recolher",
                 "VALOR DO F.G.T.S. DO MES A RECOLHER": "FGTS do mês a recolher",
                 "I.R.R.F. A RECOLHER S/ FOLHA DO MES": "IRRF a recolher sobre a folha do mês",
                 "I.R.R.F. RETIDO S/ FERIAS DO MES": "IRRF retido sobre férias do mês",
                 "TOTAL GERAL DE VENCIMENTOS": "Total geral de vencimentos", "TOTAL GERAL DE DESCONTOS": "Total geral de descontos",
                 "TOTAL LIQUIDO DA FOLHA": "Total líquido da folha", "TOTAL FUNCIONARIOS": "Total de funcionários",
                 "DESPESA TOTAL DA FOLHA DE PAGAMENTO": "Despesa total da folha de pagamento",
                 "TOTAL PROVISAO DE FERIAS": "Total provisão de férias", "TOTAL PROVISAO DE 13. SALARIO": "Total provisão de 13º salário",
                 "CUSTO TOTAL DA FOLHA DE PAGAMENTO": "Custo total da folha de pagamento"}
        destaques = [g for g in r.geral if g[1] in nomes]
        if destaques:
            res.cell(linha, 1, "Principais valores do resumo geral").font = Font(bold=True)
            for _, rotulo, valor in destaques:
                linha += 1
                res.cell(linha, 1, nomes[rotulo])
                c = res.cell(linha, 2, valor)
                c.number_format = MOEDA if isinstance(valor, Decimal) else "0"
        linha += 3
    res.cell(linha, 1, "Valores em azul: impressos no relatório. Confere = soma das rubricas igual ao total do "
                       "relatório.").font = Font(italic=True, color="666666")
    larguras(res, [42, 18, 18, 16, 18, 18, 16, 10])

    # --- Por rubrica (código x seção)
    por = wb.create_sheet("Por rubrica")
    # um arquivo: uma coluna por seção (folha, férias, rescisão); vários: uma coluna por empresa/competência
    if varios:
        colunas = [(f"{r.cnpj} {r.competencia}", f',{faixa_pre(2)},"{r.cnpj}",{faixa_pre(3)},"{r.competencia}"')
                   for r in resumos]
    else:
        colunas = [(s, f',{faixa("secao")},"{s}"') for s in resumos[0].secoes] if resumos else []
    secoes = [c[0] for c in colunas]
    cabecalho(por, 1, ["Tipo", "Código", "Descrição"] + secoes + ["Total"])
    vistos = {}
    for r in resumos:
        for x in r.rubricas:
            vistos.setdefault((x.tipo, x.codigo), x.descricao)
    for k, ((tipo, codigo), descricao) in enumerate(sorted(vistos.items(), key=lambda i: (i[0][0] != "Vencimento", i[0][1])),
                                                    start=2):
        por.append([tipo, codigo, descricao])
        for j, (_, filtro) in enumerate(colunas, start=4):
            por.cell(k, j, f'=SUMIFS({faixa("valor")},{faixa("tipo")},$A{k},{faixa("codigo")},$B{k}{filtro})'
                     ).number_format = MOEDA
        fim = get_column_letter(3 + len(secoes))
        por.cell(k, 4 + len(secoes), f"=SUM(D{k}:{fim}{k})").number_format = MOEDA
    larguras(por, [12, 9, 38] + [15] * (len(secoes) + 1))
    por.freeze_panes = "D2"
    por.auto_filter.ref = por.dimensions

    # --- Encargos e totais (resumo geral)
    ger = wb.create_sheet("Encargos e totais")
    cabecalho(ger, 1, pre + ["Grupo", "Item", "Valor"])
    for r in resumos:
        for g, rotulo, valor in r.geral:
            ger.append(([r.empresa, r.cnpj, r.competencia] if varios else []) + [g, rotulo, valor])
            ger.cell(ger.max_row, len(pre) + 3).number_format = "#,##0.00##" if isinstance(valor, Decimal) else "0"
    larguras(ger, ([40, 20, 12] if varios else []) + [11, 48, 16])
    ger.freeze_panes = ger.cell(2, 1)
    ger.auto_filter.ref = ger.dimensions

    if not proprio:
        return wb
    from openpyxl.workbook.properties import CalcProperties
    wb.calculation = CalcProperties(fullCalcOnLoad=True)
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()
