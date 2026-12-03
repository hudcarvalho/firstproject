from decimal import Decimal as D
from io import BytesIO

import pdfplumber
from openpyxl import load_workbook

from app import folha_resumo
from app.pdf_excel import converter, converter_varios
from app.pdf_simples import Documento

SEP = "_" * 136


def _item(cod, desc, ref, valor):
    return f"{cod:<6}{desc:<30}{ref:>10}{valor:>15}"


def _par(rotulo, valor, largura=46):
    return f"{rotulo:<{largura}}{valor:>12}"


def _pdf_resumo_folha():
    """Resumo da folha no layout do relatório (Courier, duas colunas de eventos), dados fictícios."""
    doc = Documento("Resumo da folha", tamanho=(481, 664))
    pagina = [0]

    def cabecalho():
        pagina[0] += 1
        y = [2]

        def ln(texto=""):
            if texto:
                doc.texto(0, y[0] + 8, texto, 10, mono=True)
            y[0] += 10
        ln(f"{'EMPRESA FICTICIA DE SERVICOS LTDA':<103}RESUMO DA FOLHA DE PAGAMENTO")
        ln(f"{'12.345.678/0001-90':<29}{'Processamento: 07/2026':<51}{'Pagamento : 06/08/2026':<43}Pag: {pagina[0]:04d}")
        ln(SEP)
        return ln

    ln = cabecalho()
    ln()
    ln("_____ VALORES DA FOLHA " + "_" * 113)
    ln()
    ln(_item("1", "SALARIO", "220,00", "10.000,00") + "    " + _item("3", "HORAS EXTRAS 60%", "10,50", "1.234,56"))
    ln(_item("50", "CREDITO P/ COMPL. SALARIO", "", "65,44"))
    ln()
    ln(_item("63", "DESCONTO ADIANTAMENTO SALARIAL", "", "4.000,00") + "    " + _item("70", "I.N.S.S.", "7,50", "900,00"))
    ln(_item("74", "IMPOSTO DE RENDA", "27,50", "100,00"))
    ln()
    ln(f" {'TOTAL VENCIMENTOS':<17}{'11.300,00':>23}        {'TOTAL DESCONTOS':<15}{'5.000,00':>25}        "
       f"{'TOTAL LIQUIDO':<14}{'6.300,00':>21}")
    ln(SEP)
    ln()
    ln("_____ VALORES DE RESCISAO      " + "_" * 105)
    ln()
    ln(_item("1", "SALARIO", "15,00", "500,00") + "    " + _item("37", "AVISO PREVIO INDENIZADO", "30,00", "1.000,00"))
    ln()
    ln(_item("70", "I.N.S.S.", "7,50", "37,50") + "    " + _item("80", "VALE TRANSPORTE", "", "12,50"))
    doc.nova_pagina()  # os descontos da rescisão continuam na página seguinte
    ln = cabecalho()
    ln()
    ln(_item("84", "FALTAS INJUSTIFICADAS", "1,00", "50,00"))
    ln()
    ln(f" {'TOTAL VENCIMENTOS':<17}{'1.500,00':>23}        {'TOTAL DESCONTOS':<15}{'100,00':>25}        "
       f"{'LIQUIDO RESCISAO':<17}{'1.400,00':>18}")
    ln(SEP)
    ln()
    ln(" " * 44 + "R E S U M O             G E R A L")
    ln("____ I.N.S.S. " + "_" * 122)
    ln()
    ln(_par("BASE I.N.S.S. (BASE BRUTA EMPREGADOS)", "11.800,00"))
    ln(_par("BASE I.N.S.S.     7,50 %", "11.800,00") + " " * 24 + _par("VALOR SEGURADOS", "937,50", 38))
    ln(f"{'%EMPRESA: 0,00':<25}{'%FAP: 0,0000':<20}")
    ln("___ F.G.T.S. " + "_" * 123)
    ln()
    ln(_par("VALOR DO F.G.T.S. DO MES A RECOLHER", "944,00"))
    ln(SEP)
    ln()
    ln(_par("TOTAL GERAL DE VENCIMENTOS", "12.800,00") + " " * 24 + _par("TOTAL GERAL DE DESCONTOS", "5.100,00", 38))
    ln(_par("TOTAL LIQUIDO DA FOLHA", "6.300,00") + " " * 19 + "TOTAL FUNCIONARIOS             : 7")
    ln(_par("PROVISAO DE FERIAS", "1.111,11"))
    return doc.gerar()


def test_le_resumo_da_folha():
    pdf = pdfplumber.open(BytesIO(_pdf_resumo_folha()))
    assert folha_resumo.e_resumo_folha(pdf)
    res = folha_resumo.ler(pdf)
    assert (res.empresa, res.cnpj, res.competencia, res.pagamento) == (
        "EMPRESA FICTICIA DE SERVICOS LTDA", "12.345.678/0001-90", "07/2026", "06/08/2026")
    folha, resc = res.secoes
    assert (folha.nome, resc.nome) == ("Folha", "Rescisão")
    assert [(e.codigo, e.tipo) for e in folha.eventos] == [
        (1, "Vencimento"), (3, "Vencimento"), (50, "Vencimento"), (63, "Desconto"), (70, "Desconto"), (74, "Desconto")]
    assert (folha.eventos[0].descricao, folha.eventos[0].referencia, folha.eventos[0].valor) == (
        "SALARIO", D("220.00"), D("10000.00"))
    assert folha.eventos[2].referencia is None and folha.eventos[2].descricao == "CREDITO P/ COMPL. SALARIO"
    assert (folha.vencimentos, folha.descontos, folha.liquido) == (D("11300.00"), D("5000.00"), D("6300.00"))
    # os descontos da rescisão continuam na página 2
    assert [(e.codigo, e.tipo) for e in resc.eventos] == [
        (1, "Vencimento"), (37, "Vencimento"), (70, "Desconto"), (80, "Desconto"), (84, "Desconto")]
    assert resc.rotulo_liquido == "Liquido Rescisao" and resc.liquido == D("1400.00")
    geral = {rot: (grupo, v) for grupo, rot, v in res.geral}
    assert geral["BASE I.N.S.S. 7,50 %"] == ("I.N.S.S.", D("11800.00"))
    assert geral["VALOR SEGURADOS"] == ("I.N.S.S.", D("937.50"))
    assert geral["%FAP:"] == ("I.N.S.S.", D("0.0000"))
    assert geral["VALOR DO F.G.T.S. DO MES A RECOLHER"] == ("F.G.T.S.", D("944.00"))
    assert geral["TOTAL GERAL DE DESCONTOS"] == ("Totais", D("5100.00"))
    assert geral["TOTAL FUNCIONARIOS"] == ("Funcionários", 7)
    assert geral["PROVISAO DE FERIAS"] == ("Provisões", D("1111.11"))


def test_converte_resumo_da_folha_em_abas(client):
    r = client.post("/ferramentas/pdf-excel", data={
        "arquivo": (BytesIO(_pdf_resumo_folha()), "RESUMO MES 07.2026.pdf"), "modo": "auto", "numeros": "on",
    }, content_type="multipart/form-data")
    assert r.status_code == 200 and r.headers["X-Paginas"] == "2" and r.headers["X-Linhas"] == "11"
    wb = load_workbook(BytesIO(r.data))
    assert wb.sheetnames == ["Eventos", "Totais", "Resumo geral"]
    ev = list(wb["Eventos"].iter_rows(min_row=4, values_only=True))
    assert ev[0] == ("Seção", "Tipo", "Código", "Descrição", "Referência", "Valor (R$)")
    assert ev[1] == ("Folha", "Vencimento", 1, "SALARIO", 220, 10000)
    assert ev[-1] == ("Rescisão", "Desconto", 84, "FALTAS INJUSTIFICADAS", 1, 50)
    tot = wb["Totais"]
    assert tot["A5"].value == "Folha" and tot["E5"].value == 11300 and tot["F5"].value == 5000
    assert tot["B5"].value.startswith("=SUMIFS(") and '"Vencimento"' in tot["B5"].value
    assert tot["H5"].value.startswith("=IF(") and tot["A7"].value == "TOTAL GERAL"
    assert "Resumo da Folha de" in client.get("/ferramentas/pdf-excel").get_data(as_text=True)


def test_modo_layout_nao_organiza_a_folha():
    planilha, _, _ = converter(_pdf_resumo_folha(), modo="layout")
    assert load_workbook(BytesIO(planilha)).sheetnames == ["PDF"]


def test_varios_resumos_de_folha_numa_planilha():
    pdf = _pdf_resumo_folha()
    planilha, n, total = converter_varios([("a.pdf", pdf), ("b.pdf", pdf)])
    assert (n, total) == (2, 22)
    nomes = load_workbook(BytesIO(planilha)).sheetnames
    assert nomes[:3] == ["Eventos 07-2026 000190", "Totais 07-2026 000190", "Resumo geral 07-2026 000190"]
    assert len(nomes) == 6 and len(set(nomes)) == 6
