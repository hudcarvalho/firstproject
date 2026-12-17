"""LALUR/LACS na ECF: completa o TXT da ECF (gerado pelo sistema contábil sem a Parte A/B do
e-Lalur/e-Lacs) com os blocos M e N calculados a partir das apurações do LALUR do sistema.

- Bloco M: contas da Parte B (M010), por trimestre a Parte A do IRPJ (M300/M305) e da CSLL
  (M350/M355), os prejuízos/bases negativas do período lançados na Parte B (M410) e o controle de
  saldos (M500/M510).
- Bloco N: bases de cálculo (N500/N650) e cálculo do IRPJ (N630) e da CSLL (N670).
- Bloco 9: contagem dos registros refeita.

As tabelas dinâmicas (códigos, descrições e tipos de linha) vêm de app/ecf_tabelas/leiaute_XXXX.json,
extraídas de uma ECF exportada pelo PVA no mesmo leiaute. O arquivo final tem as tabelas completas,
como o PVA grava.

Contas da Parte B: o saldo de abertura do LALUR (antes da 1ª apuração no sistema) vira a conta
"12.AAAA" (AAAA = ano anterior à 1ª apuração); o prejuízo/base negativa gerado em cada ano vira a
conta "AAAA", com data de criação no fim do trimestre do primeiro prejuízo do ano (regra do PVA: a
conta do prejuízo "do próprio período" tem de ser desse período). A compensação consome primeiro a
conta mais antiga.
"""
import json
import os
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from .lalur import ALIQUOTA_ADICIONAL, ALIQUOTA_IRPJ, LIMITE_ADICIONAL_MES, LIMITE_COMPENSACAO, ZERO, _q
from .models import LalurApuracao, LalurSaldoInicial

PASTA_TABELAS = os.path.join(os.path.dirname(__file__), "ecf_tabelas")
CODIGO_OUTRAS_ADICOES = "92.01"     # Outras adições - indicador de relacionamento 4
CODIGO_OUTRAS_EXCLUSOES = "167.01"  # (-) Outras exclusões - qualquer indicador de relacionamento
CODIGO_CSLL_ADICAO = "9"            # CSLL adicionada ao lucro para o IRPJ
COD_PADRAO = {"I": ("1.000", "Prejuízo Fiscal Operacional - Atividade Geral"),
              "C": ("1.003", "Base de Cálculo Negativa da CSLL - Atividade Geral")}
HIST_COMPENSACAO = "DEDUÇÃO DE PREJUÍZOS ACUMULADOS"


class ErroECF(Exception):
    """Arquivo da ECF ou apurações do LALUR que não permitem gerar os blocos."""


def tabelas(leiaute):
    caminho = os.path.join(PASTA_TABELAS, f"leiaute_{leiaute}.json")
    if not os.path.exists(caminho):
        raise ErroECF(f"O leiaute {leiaute} da ECF ainda não é suportado. Envie uma ECF desse ano já preenchida "
                      "e exportada pelo PVA para o sistema aprender as tabelas.")
    with open(caminho, encoding="utf-8") as f:
        return json.load(f)["registros"]


def _v(valor):
    """Decimal -> '1234,56' (sem separador de milhar, como o PVA grava)."""
    return f"{valor:.2f}".replace(".", ",")


def _v0(valor):
    """Saldos da Parte B: zero sai como '0'."""
    return "0" if valor == 0 else _v(valor)


# ---------------------------------------------------------------- leitura do TXT

def ler_txt(conteudo):
    texto = conteudo.decode("latin-1")
    linhas = [l for l in texto.replace("\r\n", "\n").split("\n") if l]
    if not linhas or not linhas[0].startswith("|0000|LECF|"):
        raise ErroECF("O arquivo não é uma ECF (o primeiro registro deve ser |0000|LECF|…).")
    c = linhas[0].split("|")
    cab = {"leiaute": c[3], "cnpj": c[4], "nome": c[5], "inicio": c[10], "fim": c[11]}
    periodos = [l.split("|")[4] for l in linhas if l.startswith("|M030|")]
    p10 = next((l.split("|") for l in linhas if l.startswith("|0010|")), None)
    cab["forma"] = p10[5] if p10 and len(p10) > 5 else ""  # T = real trimestral, A = real anual
    return linhas, cab, periodos


# ---------------------------------------------------------------- Parte B por conta (FIFO)

@dataclass
class Conta:
    codigo: str
    descricao: str
    data: str      # DDMMAAAA
    saldo: Decimal = ZERO


@dataclass
class ParteB:
    """Contas da Parte B de um tributo ("I" ou "C"), na ordem de compensação (mais antiga primeiro)."""
    tributo: str
    contas: list = field(default_factory=list)

    def conta(self, codigo, descricao, data):
        for c in self.contas:
            if c.codigo == codigo:
                return c
        c = Conta(codigo, descricao, data)
        self.contas.append(c)
        return c

    def compensar(self, valor):
        """Baixa `valor` das contas mais antigas: [(conta, valor baixado)]."""
        baixas = []
        for c in self.contas:
            if valor <= 0:
                break
            usado = min(c.saldo, valor)
            if usado > 0:
                c.saldo -= usado
                valor -= usado
                baixas.append((c, usado))
        return baixas


def _desc_conta(tributo, ano, abertura):
    if tributo == "I":
        return f"PREJUIZO FISCAL REF. {ano}" if abertura else f"PREJUÍZO FISCAL DO EXERCÍCIO DE {ano}"
    return f"BASE NEGATIVA REF. {ano}" if abertura else f"BASE NEGATIVA DO EXERCÍCIO DE {ano}"


@dataclass
class Trimestre:
    periodo: int
    d: object                       # lalur.Demonstrativo
    baixas: dict = field(default_factory=dict)      # "I"/"C" -> [(conta, valor)]
    gerado: dict = field(default_factory=dict)      # "I"/"C" -> (conta, valor)
    saldos: dict = field(default_factory=dict)      # "I"/"C" -> {codigo: (inicial, parte A, parte B, final)}


def _simular(empresa, ano):
    """Percorre as apurações em ordem e devolve (contas da Parte B no início do ano, trimestres do ano)."""
    from .lalur import demonstrativos, ordem
    demos, _ = demonstrativos(empresa)
    apuracoes = sorted((a for a in LalurApuracao.query.filter_by(empresa_id=empresa.id) if (a.ano, a.periodo) in demos),
                       key=ordem)
    if not apuracoes:
        raise ErroECF("A empresa não tem apurações do LALUR lançadas no sistema.")
    abertura = LalurSaldoInicial.query.filter_by(empresa_id=empresa.id).first()
    primeiro_ano = apuracoes[0].ano
    partes = {t: ParteB(t) for t in ("I", "C")}
    for t, valor in (("I", abertura.prejuizo_fiscal if abertura else ZERO),
                     ("C", abertura.base_negativa if abertura else ZERO)):
        if valor:
            c = partes[t].conta(f"12.{primeiro_ano - 1}", _desc_conta(t, primeiro_ano - 1, True),
                                f"3112{primeiro_ano - 1}")
            c.saldo = valor
    inicio_ano = None
    trimestres = []
    for a in apuracoes:
        if a.ano > ano:
            break
        if a.ano == ano and inicio_ano is None:
            inicio_ano = {t: [(c, c.saldo) for c in p.contas] for t, p in partes.items()}
        d = demos[(a.ano, a.periodo)]
        tri = Trimestre(a.periodo, d)
        for t, trib in (("I", d.irpj), ("C", d.csll)):
            antes = {c.codigo: c.saldo for c in partes[t].contas}
            tri.baixas[t] = partes[t].compensar(trib.compensacao)
            if trib.gerado:
                c = partes[t].conta(str(a.ano), _desc_conta(t, a.ano, False), f"3112{a.ano}")
                c.saldo += trib.gerado
                tri.gerado[t] = (c, trib.gerado)
            if a.ano == ano:
                tri.saldos[t] = antes
        if a.ano == ano:
            trimestres.append(tri)
    if inicio_ano is None:
        raise ErroECF(f"Não há apurações do LALUR de {ano} lançadas no sistema.")
    # contas que existem no ano: as que tinham saldo no início e as criadas durante o ano
    contas = {t: [c for c in p.contas if any(c is x for x, s in inicio_ano[t] if s) or
                  any(tri.gerado.get(t, (None,))[0] is c for tri in trimestres)] for t, p in partes.items()}
    saldo_inicio = {t: {c.codigo: s for c, s in inicio_ano[t]} for t in partes}
    return contas, saldo_inicio, trimestres


# ---------------------------------------------------------------- montagem dos registros

def _parte_a(registro, tabela, periodo_rotulo, tri, tributo):
    """Linhas M300 (IRPJ) ou M350 (CSLL) completas, com M305/M355 após a compensação."""
    d = tri.d
    a = d.apuracao
    trib = d.irpj if tributo == "I" else d.csll
    valores = {}
    if tributo == "I":
        valores["2"] = a.lucro_antes - d.csll_devida  # lucro líquido antes do IRPJ (já sem a CSLL)
        if d.csll_devida:
            valores[CODIGO_CSLL_ADICAO] = d.csll_devida
        adicoes = trib.adicoes + d.csll_devida
    else:
        valores["2"] = a.lucro_antes  # lucro antes da CSLL
        adicoes = trib.adicoes
    chave = "irpj" if tributo == "I" else "csll"
    for l in a.lancamentos:
        if l.tributo in ("ambos", chave):
            codigo = CODIGO_OUTRAS_ADICOES if l.tipo == "adicao" else CODIGO_OUTRAS_EXCLUSOES
            valores[codigo] = valores.get(codigo, ZERO) + l.valor
    ajustado = valores["2"] + adicoes - trib.exclusoes
    soma = {"A": adicoes, "E": trib.exclusoes}
    saida = []
    filho = "M305" if registro == "M300" else "M355"
    for linha in tabela:
        if "periodos" in linha and periodo_rotulo not in linha["periodos"]:
            continue
        cod, tipo = linha["codigo"], linha["tipo"]
        rel, val, hist = linha["relacao_zero"], linha["valor_zero"], ""
        if cod in ("169", "171"):
            val = _v(ajustado)
        elif cod == "175":
            val = _v(ajustado - trib.compensacao)
        elif cod == "2":
            val = _v(valores["2"])
        elif cod == "173" and trib.compensacao:
            rel, val, hist = "1", _v(trib.compensacao), HIST_COMPENSACAO
        elif tipo in ("A", "E") and rel == "" and linha["descricao"].upper().startswith("SOMA"):
            if soma[tipo]:
                val = _v(soma[tipo])
        elif cod in valores and valores[cod]:
            val = _v(valores[cod])
        saida.append(f"|{registro}|{cod}|{linha['descricao']}|{tipo}|{rel}|{val}|{hist}|")
        if cod == "173":
            for conta, usado in tri.baixas.get(tributo, []):
                saida.append(f"|{filho}|{conta.codigo}|{_v(usado)}|C|")
    return saida


def _bloco_n(tabelas_, periodo_rotulo, tri):
    d = tri.d
    a = d.apuracao
    # base do bloco N = lucro real / base da CSLL (linha 175), negativa nos trimestres de prejuízo
    irpj_base = d.irpj.ajustado - d.irpj.compensacao
    csll_base = d.csll.ajustado - d.csll.compensacao
    devido = d.irpj_normal + d.irpj_adicional
    ded_irpj = min(a.irpj_deduzir or ZERO, devido)
    ded_csll = min(a.csll_deduzir or ZERO, d.csll_devida)
    valores = {
        "N500": {"1": irpj_base},
        "N630": {"1": irpj_base, "3": d.irpj_normal, "4": d.irpj_adicional, "20": ded_irpj,
                 "26": devido - ded_irpj},
        "N650": {"1": csll_base},
        "N670": {"1": csll_base, "2": d.csll_devida, "4": d.csll_devida, "17": ded_csll,
                 "21": d.csll_devida - ded_csll},
    }
    sempre = {"1"}  # a base sai mesmo negativa ou zero
    saida = []
    for registro in ("N500", "N630", "N650", "N670"):
        for linha in tabelas_[registro]:
            if "periodos" in linha and periodo_rotulo not in linha["periodos"]:
                continue
            cod = linha["codigo"]
            v = valores[registro].get(cod)
            val = _v(v) if v is not None and (v != 0 or cod in sempre) else linha["valor_zero"]
            saida.append(f"|{registro}|{cod}|{linha['descricao']}|{val}|")
    return saida


def _rotulo_trimestre(n):
    return f"{n}° TRIMESTRE"


def _resultado_bloco_l(linhas):
    """Resultado contábil (L300, contas analíticas) por período: {"T01": Decimal}."""
    res, periodo = {}, None
    for l in linhas:
        c = l.split("|")
        if c[1] == "L030":
            periodo = c[4]
        elif c[1] == "L300" and periodo and len(c) > 9 and c[4] == "A":
            v = Decimal(c[8].replace(".", "").replace(",", ".") or "0")
            res[periodo] = res.get(periodo, ZERO) + (v if c[9] == "C" else -v)
    return res


def _conferir_resultado(linhas, por_periodo):
    """Nos trimestres sem IRPJ/CSLL devidos, o lucro antes do IRPJ/CSLL do LALUR tem de ser o resultado do bloco L
    (o PVA confere o prejuízo da Parte B com a contabilidade)."""
    resultado = _resultado_bloco_l(linhas)
    erros = []
    for p, tri in por_periodo.items():
        d = tri.d
        if p not in resultado or d.csll_devida or d.irpj_normal or d.irpj_adicional:
            continue
        if abs(resultado[p] - d.apuracao.lucro_antes) >= Decimal("0.01"):
            erros.append(f"{p[-1]}º trimestre: LALUR {_brl(d.apuracao.lucro_antes)}, contabilidade (bloco L) "
                         f"{_brl(resultado[p])}")
    if erros:
        raise ErroECF("O lucro antes do IRPJ/CSLL do LALUR não bate com o resultado da contabilidade — "
                      + "; ".join(erros) + ". Corrija a apuração no LALUR e gere de novo.")


def _brl(v):
    return f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def gerar(conteudo, empresa):
    """TXT da ECF (bytes) -> TXT completo com os blocos M e N (bytes)."""
    linhas, cab, periodos = ler_txt(conteudo)
    cnpj = "".join(ch for ch in (empresa.cnpj or "") if ch.isdigit())
    if cab["cnpj"] != cnpj:
        raise ErroECF(f"O arquivo é do CNPJ {cab['cnpj']}, mas a empresa escolhida tem CNPJ {cnpj}.")
    if cab["forma"] != "T" or [p for p in periodos if not p.startswith("T")]:
        raise ErroECF("Por enquanto só a apuração trimestral do Lucro Real é suportada (ECF com os períodos T01 a T04).")
    ano = int(cab["fim"][-4:])
    tab = tabelas(cab["leiaute"])
    contas, saldo_inicio, trimestres = _simular(empresa, ano)
    por_periodo = {f"T0{t.periodo}": t for t in trimestres}
    faltam = [p for p in periodos if p not in por_periodo]
    if faltam:
        raise ErroECF("Faltam no LALUR do sistema as apurações de " + ", ".join(
            f"{p[-1]}º trimestre" for p in faltam) + f" de {ano} (lucro antes do IRPJ/CSLL).")
    datas = {l.split("|")[4]: (l.split("|")[2], l.split("|")[3]) for l in linhas if l.startswith("|M030|")}
    _conferir_resultado(linhas, por_periodo)

    # --- bloco M
    m = ["|M001|0|"]
    for codigo in dict.fromkeys(c.codigo for t in ("I", "C") for c in contas[t]):
        for t in ("I", "C"):
            c = next((x for x in contas[t] if x.codigo == codigo), None)
            if c is not None:
                m.append(f"|M010|{c.codigo}|{c.descricao}|{c.data}|{COD_PADRAO[t][0]}||{t}|"
                         f"{_v0(saldo_inicio[t].get(c.codigo, ZERO))}|D||")
    for p in periodos:
        tri = por_periodo[p]
        ini, fim = datas[p]
        m.append(f"|M030|{ini}|{fim}|{p}|")
        m += _parte_a("M300", tab["M300"], p, tri, "I")
        m += _parte_a("M350", tab["M350"], p, tri, "C")
        for t, sigla, nome in (("I", "PF", "PREJUÍZO FISCAL"), ("C", "BC", "BASE NEGATIVA")):
            if t in tri.gerado:
                conta, valor = tri.gerado[t]
                m.append(f"|M410|{conta.codigo}|{t}|{_v(valor)}|{sigla}||{nome} DO {_rotulo_trimestre(tri.periodo)} "
                         f"DE {ano}|N|")
        # saldos por conta (todas as contas do ano, inclusive as que ainda serão criadas, com zero)
        totais = {}
        for codigo in dict.fromkeys(c.codigo for t in ("I", "C") for c in contas[t]):
            for t in ("I", "C"):
                c = next((x for x in contas[t] if x.codigo == codigo), None)
                if c is None:
                    continue
                inicial = tri.saldos[t].get(codigo, ZERO)
                baixa = sum((v for x, v in tri.baixas.get(t, []) if x is c), ZERO)
                gerado = tri.gerado[t][1] if t in tri.gerado and tri.gerado[t][0] is c else ZERO
                final = inicial - baixa + gerado
                m.append(f"|M500|{codigo}|{t}|{_v0(inicial)}|D|{_v0(baixa)}|C|{_v0(gerado)}|{'D' if gerado else 'C'}|"
                         f"{_v0(final)}|D|")
                tot = totais.setdefault(t, [ZERO, ZERO, ZERO, ZERO])
                for i, v in enumerate((inicial, baixa, gerado, final)):
                    tot[i] += v
        for t in ("I", "C"):
            if t in totais:
                ini_, baixa, gerado, final = totais[t]
                cod, desc = COD_PADRAO[t]
                m.append(f"|M510|{cod}|{desc}|{t}|{_v0(ini_)}|D|{_v0(baixa)}|C|{_v0(gerado)}|{'D' if gerado else 'C'}|"
                         f"{_v0(final)}|D|")
    m.append(f"|M990|{len(m) + 1}|")

    # --- bloco N
    n = ["|N001|0|"]
    for p in periodos:
        ini, fim = datas[p]
        n.append(f"|N030|{ini}|{fim}|{p}|")
        n += _bloco_n(tab, p, por_periodo[p])
    n.append(f"|N990|{len(n) + 1}|")

    # --- troca os blocos e refaz o bloco 9
    saida, i = [], 0
    while i < len(linhas):
        l = linhas[i]
        if l.startswith("|M001|") or l.startswith("|N001|"):
            fim_bloco = "|M990|" if l.startswith("|M001|") else "|N990|"
            while i < len(linhas) and not linhas[i].startswith(fim_bloco):
                i += 1
            saida += m if fim_bloco == "|M990|" else n
            i += 1
            continue
        if l.startswith("|9001|"):
            break
        saida.append(l)
        i += 1
    saida += _bloco_9(saida)
    return ("\r\n".join(saida) + "\r\n").encode("latin-1")


def _bloco_9(linhas):
    regs = list(dict.fromkeys(l.split("|")[1] for l in linhas))
    cont = Counter(l.split("|")[1] for l in linhas)
    nove = ["|9001|0|"]
    regs_9 = regs + ["9001", "9900", "9990", "9999"]
    qtd_9900 = len(regs_9)
    cont.update({"9001": 1, "9900": qtd_9900, "9990": 1, "9999": 1})
    for r in regs_9:
        nove.append(f"|9900|{r}|{cont[r]}|||")
    nove.append(f"|9990|{len(nove) + 2}|")
    nove.append(f"|9999|{len(linhas) + len(nove) + 1}|")
    return nove
