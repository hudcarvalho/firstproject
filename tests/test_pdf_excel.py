from decimal import Decimal as D
from io import BytesIO

from openpyxl import load_workbook

from app.pdf_excel import numero_br
from app.pdf_simples import Documento


def _pdf_relatorio():
    """Relatório sem bordas: título, cabeçalho e linhas com código, descrição e dois valores."""
    doc = Documento("Balancete")
    doc.texto(40, 40, "Balancete de verificação — Empresa Teste", 13, negrito=True)
    y = 80
    for x, t, al in ((40, "Conta", "esquerda"), (100, "Descrição", "esquerda"),
                     (420, "Débito", "direita"), (540, "Crédito", "direita")):
        doc.texto(x, y, t, 9, negrito=True, alinhar=al)
    linhas = [("1.1.01", "Caixa e equivalentes", "12.345,67", ""),
              ("1.1.02", "Bancos conta movimento", "1.000,00", "(250,50)"),
              ("2.1.01", "Fornecedores", "", "98.765,43"),
              ("3.1.01", "Receita de vendas — ação", "0,00", "1.234.567,89")]
    for conta, desc, deb, cred in linhas:
        y += 14
        doc.texto(40, y, conta, 9)
        doc.texto(100, y, desc, 9)
        doc.texto(420, y, deb, 9, alinhar="direita")
        doc.texto(540, y, cred, 9, alinhar="direita")
    return doc.gerar()


def test_numero_br():
    assert numero_br("1.234,56") == D("1234.56")
    assert numero_br("(1.234,56)") == D("-1234.56")
    assert numero_br("-1.234,56") == D("-1234.56") and numero_br("1.234,56-") == D("-1234.56")
    assert numero_br("R$ 10,00") == D("10.00") and numero_br("1.234,56 D") == D("1234.56")
    for texto in ("12.345.678/0001-90", "01/2026", "1001", "abc", ""):
        assert numero_br(texto) is None


def test_tela_e_menu(client):
    assert "Converter PDF em Excel" in client.get("/empresas").get_data(as_text=True)
    assert 'enctype="multipart/form-data"' in client.get("/ferramentas/pdf-excel").get_data(as_text=True)


def test_converte_relatorio_em_colunas(client):
    r = client.post("/ferramentas/pdf-excel", data={
        "arquivo": (BytesIO(_pdf_relatorio()), "Balancete março.pdf"), "modo": "layout", "numeros": "on",
    }, content_type="multipart/form-data")
    assert r.status_code == 200 and "Balancete%20mar%C3%A7o.xlsx" in r.headers["Content-Disposition"]
    assert r.headers["X-Paginas"] == "1"
    linhas = list(load_workbook(BytesIO(r.data)).active.iter_rows(values_only=True))
    assert linhas[0][0] == "Balancete de verificação — Empresa Teste"
    assert linhas[1] == ("Conta", "Descrição", "Débito", "Crédito")
    assert linhas[2] == ("1.1.01", "Caixa e equivalentes", 12345.67, None)
    assert linhas[3] == ("1.1.02", "Bancos conta movimento", 1000, -250.5)
    assert linhas[5] == ("3.1.01", "Receita de vendas — ação", 0, 1234567.89)


def test_sem_converter_numeros_e_aba_por_pagina(client):
    r = client.post("/ferramentas/pdf-excel", data={
        "arquivo": (BytesIO(_pdf_relatorio()), "x.pdf"), "modo": "layout", "aba_por_pagina": "on",
    }, content_type="multipart/form-data")
    wb = load_workbook(BytesIO(r.data))
    assert wb.sheetnames == ["Página 1"]
    assert list(wb.active.iter_rows(values_only=True))[2][2] == "12.345,67"


def test_erros(client):
    r = client.post("/ferramentas/pdf-excel", data={"arquivo": (BytesIO(b"nao sou pdf"), "a.pdf")},
                    content_type="multipart/form-data", follow_redirects=True)
    assert "não é um PDF" in r.get_data(as_text=True)
    r = client.post("/ferramentas/pdf-excel", data={"arquivo": (BytesIO(b"%PDF-1.4 quebrado"), "a.pdf")},
                    content_type="multipart/form-data", follow_redirects=True)
    assert "Não foi possível ler" in r.get_data(as_text=True)
    # relatório sem bordas no modo "somente tabelas": nada a extrair
    r = client.post("/ferramentas/pdf-excel", data={"arquivo": (BytesIO(_pdf_relatorio()), "a.pdf"), "modo": "tabelas"},
                    content_type="multipart/form-data", follow_redirects=True)
    assert "Nenhum texto encontrado" in r.get_data(as_text=True)


def _pdf_extrato_itau():
    """Extrato mensal no layout do Itaú (posições das colunas iguais às do banco), dados fictícios."""
    doc = Documento("Extrato")
    t = doc.texto
    t(40, 30, "extrato mensal ag 1234 cc 12345-6 jul 2026 001|002", 8)
    t(40, 50, "CTC CENTRO", 8)
    t(40, 62, "EMPRESA FICTICIA LTDA", 8)
    t(40, 74, "AV PAULISTA 1000", 8)
    t(411, 110, "saldo em 30/06/26 saldo em 31/07/26", 8)
    t(58, 122, "01. Conta Corrente e Aplicações Automáticas", 9)
    t(421, 134, "R$ 1.000,00 R$ 1.500,00", 9)
    t(343, 150, "entradas (créditos)", 8)
    t(343, 162, "total 2.000,00", 8)
    t(343, 174, "saídas (débitos)", 8)
    t(343, 186, "total 1.500,00", 8)
    t(56, 210, "Conta Corrente | Movimentação", 9)
    for x, texto in ((150, "data"), (208, "descrição"), (357, "entradas"), (388, "R$"), (426, "saídas"),
                     (448, "R$"), (521, "saldo"), (541, "R$")):
        t(x, 230, texto, 8)
    linhas = [
        ("30/06", "Saldo anterior", None, None, "1.000,00"),
        ("01/07", "Sispag CLIENTE XPTO", "2.000,00", None, None),
        ("", "BOLETO PAGO FORNECEDOR", None, "500,00-", None),
        ("", "Apl Aplic Aut Mais", None, "1.499,00-", "1,00"),
        ("", "SALDO APLIC AUT MAIS", None, None, "2.499,00"),
        ("02/07", "PIX ENVIADO JOAO SILVA", None, "1.000,00-", None),
        ("", "Res Aplic Aut Mais", "1.000,00", None, "1,00"),
        ("", "SALDO APLIC AUT MAIS", None, None, "1.499,00"),
        ("31/07", "Saldo em C/C", None, None, "1,00"),
        ("", "Saldo final", None, None, "1.500,00"),
    ]
    y = 250
    for data, desc, ent, sai, saldo in linhas:
        y += 12
        t(150, y, data, 8)
        t(208, y, desc, 8)
        t(396, y, ent, 8, alinhar="direita")
        t(458, y, sai, 8, alinhar="direita")
        t(549, y, saldo, 8, alinhar="direita")
    t(208, y + 24, "totalizador de aplicações automáticas entrada R$ saída R$", 8)
    t(208, y + 36, "na conta corrente (1) 1.000,00 1.499,00-", 8)
    doc.nova_pagina()
    t(40, 40, "CDB e Renda Fixa", 9)
    t(40, 60, "CDB-DI 15/02/22 15/02/27 10.000,00 100,00% DI 12.000,00 11.500,00", 8)
    t(40, 72, "total aplicações financeiras 10.000,00 12.000,00 11.500,00", 8)
    return doc.gerar()


def test_extrato_itau_organizado(client):
    r = client.post("/ferramentas/pdf-excel", data={"arquivo": (BytesIO(_pdf_extrato_itau()), "extrato.pdf")},
                    content_type="multipart/form-data")
    wb = load_workbook(BytesIO(r.data))
    assert wb.sheetnames == ["Resumo", "Extrato", "Investimentos CDB", "Aplic Aut Mais"]
    ext = wb["Extrato"]
    assert ext["A1"].value == "EMPRESA FICTICIA LTDA — Itaú ag. 1234 c/c 12345-6"
    linhas = [tuple(c.value for c in ext[r][:9]) for r in range(6, 11)]
    # resgates e aplicações automáticas entram como no PDF
    assert [l[1:6] for l in linhas] == [
        ("Sispag CLIENTE XPTO", "CLIENTE XPTO", "Recebimento Sispag", 2000, None),
        ("BOLETO PAGO FORNECEDOR", "FORNECEDOR", "Boletos/contas pagas", None, 500),
        ("Apl Aplic Aut Mais", None, "Aplicação automática", None, 1499),
        ("PIX ENVIADO JOAO SILVA", "JOAO SILVA", "PIX enviado", None, 1000),
        ("Res Aplic Aut Mais", None, "Resgate aplicação automática", 1000, None),
    ]
    # saldo da conta corrente (saldo anterior 1.000 do resumo menos 1.000 da aplicação), conferido no fim do dia
    assert ext["G5"].value == 0
    assert linhas[2][7] == 1 and linhas[4][7] == 1 and linhas[0][7] is None
    assert linhas[4][6] == "=G9+E10-F10" and linhas[4][8].startswith("=IF(ROUND(G10-H10,2)=0")
    assert ext["B11"].value == "TOTAIS DO MÊS" and ext["E11"].value == "=SUM(E6:E10)"
    res = wb["Resumo"]
    # banco: entradas e saídas do resumo + totalizador de aplicações automáticas; saldos da conta corrente
    assert [res.cell(i, 3).value for i in range(4, 8)] == [0, 3000, 2999, 1]
    apl = wb["Aplic Aut Mais"]
    assert [(c[1].value, c[2].value) for c in apl.iter_rows(min_row=5)] == [("SALDO APLIC AUT MAIS", 2499),
                                                                             ("SALDO APLIC AUT MAIS", 1499)]
    assert res["A13"].value == "Recebimento Sispag" and res["B13"].value.startswith("=SUMIFS(")
    inv = wb["Investimentos CDB"]
    assert [c.value for c in inv[4]][:7][3:] == [10000, 1, 12000, 11500]


def test_extrato_itau_no_modo_layout_fica_simples(client):
    r = client.post("/ferramentas/pdf-excel", data={"arquivo": (BytesIO(_pdf_extrato_itau()), "e.pdf"), "modo": "layout"},
                    content_type="multipart/form-data")
    assert load_workbook(BytesIO(r.data)).sheetnames == ["PDF"]


def _pdf_extrato_bradesco():
    """Extrato "Mensal / Por Período" no layout do Bradesco (registros de até 3 linhas), dados fictícios."""
    doc = Documento("Extrato")
    t = doc.texto
    t(155, 43, "Extrato Mensal / Por Período", 9)
    t(155, 58, "EMPRESA TESTE LTDA | CNPJ: 011.222.333/0001-81", 8)
    t(155, 70, "Nome do usuário: FULANO DE TAL", 8)
    t(547, 100, "Folha 1/1", 8)
    t(40, 178, "Extrato de: Ag: 1111 | CC: 0001234-5 | Entre 01/08/2026 e 31/08/2026", 8)
    for x, texto in ((44, "Data"), (104, "Lançamento"), (269, "Dcto."), (338, "Crédito (R$)"),
                     (428, "Débito (R$)"), (519, "Saldo (R$)")):
        t(x, 211, texto, 8)

    def linha(y, data="", nome="", doc_="", valor="", saldo="", tam=7):
        t(41, y, data, tam)
        t(101, y, nome, tam)
        t(266, y, doc_, tam)
        if valor:
            t(388 if not valor.startswith("-") else 475, y, valor, tam, alinhar="direita")
        t(563, y, saldo, tam, alinhar="direita")

    y = 230
    linha(y, "31/07/2026", "SALDO ANTERIOR", saldo="1.000,00")
    y += 10.3
    linha(y, "03/08/2026", "RENTAB.INVEST FACILCRED*", "677471", "1,12", "1.001,12")  # registro de uma linha
    y += 10.3
    t(101, y, "PIX RECEBIDO", 7)                                                     # nome acima
    linha(y + 4.4, "", "", "936154", "5.000,00", "6.001,12")
    t(101, y + 8.8, "REM: CLIENTE BOM LTDA 03/08", 7)                                 # complemento abaixo
    y += 19.3
    t(101, y, "PAGTO ELETRON COBRANCA", 7)
    linha(y + 4.4, "05/08/2026", "", "1252", "-4.389,70", "1.611,42")
    t(101, y + 8.8, "020039981400303804BRADESCO ADMIN", 7)
    y += 19.3
    linha(y, "", "GASTOS CARTAO DE CREDITO", "3990215", "-11,42", "1.600,00")
    y += 10.3
    t(41, y, "Total", 7)
    t(388, y, "5.001,12", 7, alinhar="direita")
    t(475, y, "-4.401,12", 7, alinhar="direita")
    t(563, y, "1.600,00", 7, alinhar="direita")
    t(40, y + 40, "Saldos Invest Fácil / Plus", 9)
    t(48, y + 60, "Data", 8)
    t(108, y + 60, "Histórico", 8)
    t(525, y + 60, "Valor (R$)", 8)
    t(45, y + 75, "03/08/2026", 7)
    t(105, y + 75, "SALDO INVEST FÁCIL", 7)
    t(567, y + 75, "1.001,12", 7, alinhar="direita")
    return doc.gerar()


def test_extrato_bradesco_organizado(client):
    r = client.post("/ferramentas/pdf-excel", data={"arquivo": (BytesIO(_pdf_extrato_bradesco()), "extrato.pdf")},
                    content_type="multipart/form-data")
    wb = load_workbook(BytesIO(r.data))
    assert wb.sheetnames == ["Resumo", "Extrato", "Invest Fácil"]
    ext = wb["Extrato"]
    assert ext["A1"].value == "EMPRESA TESTE LTDA — Bradesco ag. 1111 c/c 0001234-5"
    assert [c.value for c in ext[4]] == ["Data", "Histórico (banco)", "Dcto.", "Favorecido / Complemento", "Tipo",
                                        "Entrada (R$)", "Saída (R$)", "Saldo (R$)", "Saldo banco (R$)", "Confere"]
    linhas = [tuple(c.value for c in ext[r][1:9]) for r in range(6, 10)]
    assert linhas == [
        ("RENTAB.INVEST FACILCRED*", "677471", None, "Rendimento Invest Fácil", 1.12, None, "=H5+F6-G6", 1001.12),
        ("PIX RECEBIDO", "936154", "CLIENTE BOM LTDA", "Recebimento PIX/TED", 5000, None, "=H6+F7-G7", 6001.12),
        ("PAGTO ELETRON COBRANCA", "1252", "BRADESCO ADMIN", "Boletos/contas pagas", None, 4389.7, "=H7+F8-G8", 1611.42),
        ("GASTOS CARTAO DE CREDITO", "3990215", None, "Cartão de crédito", None, 11.42, "=H8+F9-G9", 1600),
    ]
    assert ext["J9"].value == '=IF(ROUND(H9-I9,2)=0,"OK","DIVERGE")'
    res = wb["Resumo"]
    assert [res.cell(i, 3).value for i in range(4, 8)] == [1000, 5001.12, 4401.12, 1600]
    assert res["B5"].value == "=Extrato!F10" and "Extrato!$E$6:$E$9" in res["B13"].value
    assert [c.value for c in wb["Invest Fácil"][5]][1:] == ["SALDO INVEST FÁCIL", 1001.12]


def _pdf_extrato_santander():
    """Extrato do app Santander Empresas (do mais novo para o mais antigo), dados fictícios."""
    doc = Documento("Extrato")
    t = doc.texto
    t(358, 45, "Aplicativo Santander Empresas", 9)
    t(34, 94, "EMPRESA SANTA LTDA", 9)
    t(367, 94, "Agência: 0086", 9)
    t(484, 94, "Conta: 13000001", 9)
    t(31, 138, "Períodos: 01/08/2026 a 31/08/2026", 9)
    for x, texto in ((49, "Data"), (95, "Histórico"), (306, "Documento"), (423, "Valor (R$)"), (518, "Saldo (R$)")):
        t(x, 168, texto, 9)

    def lanc(y, data, hist, doc_, valor, saldo, acima=None, abaixo=None):
        if acima:
            t(92, y - 6.9, acima, 8)
        t(33, y, data, 8)
        t(92, y, hist, 8)
        t(306, y, doc_, 8)
        t(466, y, valor, 8, alinhar="direita")
        t(564, y, saldo, 8, alinhar="direita")
        if abaixo:
            t(92, y + 6.9, abaixo, 8)

    # mais novo primeiro; saldo anterior = 1.000,00
    lanc(190, "02/08/2026", "Pix Recebido 12345678000190", "", "500,00", "-1.270,00")
    lanc(215, "02/08/2026", "", "0000531587", "3.000,00", "-1.770,00", acima="Pagamento Cartao De Credito",
         abaixo="STONE-MASTER")
    lanc(240, "01/08/2026", "Tarifa Avulsa Envio Pix", "", "-20,00", "-4.770,00")
    lanc(265, "01/08/2026", "", "14354062", "-5.750,00", "-4.750,00", acima="Pix Enviado JOAO DA SILVA",
         abaixo="SAURO")
    t(31, 300, "Saldo Disponível -1.270,00", 9)
    return doc.gerar()


def test_extrato_santander_organizado(client):
    r = client.post("/ferramentas/pdf-excel", data={"arquivo": (BytesIO(_pdf_extrato_santander()), "extrato.pdf")},
                    content_type="multipart/form-data")
    wb = load_workbook(BytesIO(r.data))
    ext = wb["Extrato"]
    assert ext["A1"].value == "EMPRESA SANTA LTDA — Santander ag. 0086 c/c 13000001"
    assert ext["H5"].value == 1000  # saldo anterior calculado a partir do lançamento mais antigo
    linhas = [tuple(c.value for c in ext[r][1:9]) for r in range(6, 10)]
    assert linhas == [  # em ordem cronológica
        ("Pix Enviado", "14354062", "JOAO DA SILVA SAURO", "PIX enviado", None, 5750, "=H5+F6-G6", -4750),
        ("Tarifa Avulsa Envio Pix", None, None, "Tarifas bancárias", None, 20, "=H6+F7-G7", -4770),
        ("Pagamento Cartao De Credito", "0000531587", "STONE-MASTER", "Recebíveis de cartão", 3000, None,
         "=H7+F8-G8", -1770),
        ("Pix Recebido", None, "12345678000190", "Recebimento PIX/TED", 500, None, "=H8+F9-G9", -1270),
    ]
    res = wb["Resumo"]
    assert [res.cell(i, 3).value for i in range(4, 8)] == [1000, None, None, -1270]


def _xlsx_extrato_stone():
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.append(["Movimentação", "Tipo", "Valor", "Saldo antes", "Saldo depois", "Tarifa", "Data", "Nosso Número",
               "Situação", "Destino", "Destino Documento", "Destino Instituição", "Destino Agência", "Destino Conta",
               "Origem", "Origem Documento", "Origem Instituição", "Origem Agência", "Origem Conta"])
    dono = ["Loja Teste", "11.222.333/0001-81", "Stone Instituição de Pagamento S.A.", "0001", "123-4"]
    desc = ["Desconhecido"] * 5
    # do mais novo para o mais antigo; dois lançamentos no mesmo minuto
    ws.append(["Débito", "Pix", "-100,00", "R$ 1.151,61", "R$ 1.051,61", "Grátis", "02/09/2026 10:00", None,
               "Enviado", "FORNECEDOR X", "99.888.777/0001-66", "Banco Y", "Desconhecido", "Desconhecido"] + dono)
    ws.append(["Crédito", "Pagamento", "150,00", "R$ 1.003,61", "R$ 1.151,61", "R$ 2,00", "01/09/2026 09:30",
               "34190000000000000001", "Recebido"] + dono + desc)
    ws.append(["Crédito", "Transação", "4,00", "R$ 1.000,00", "R$ 1.003,61", "R$ 0,39", "01/09/2026 09:30", None,
               "FINISHED"] + dono + ["MARIA CLIENTE", "***.111.222-**", "Banco Z", "Desconhecido", "Desconhecido"])
    saida = BytesIO()
    wb.save(saida)
    return saida.getvalue()


def test_extrato_stone_em_planilha(client):
    r = client.post("/ferramentas/pdf-excel", data={"arquivo": (BytesIO(_xlsx_extrato_stone()), "STONE.xls")},
                    content_type="multipart/form-data")
    assert r.status_code == 200 and "STONE.xlsx" in r.headers["Content-Disposition"]
    wb = load_workbook(BytesIO(r.data))
    ext = wb["Extrato"]
    assert ext["A1"].value == "Loja Teste — Stone ag. 0001 c/c 123-4"
    linhas = [tuple(c.value for c in ext[r][1:10]) for r in range(6, 11)]
    # a tarifa vira uma linha própria logo abaixo, e o saldo do banco fica nela
    assert [(l[0], l[3], l[4], l[5], l[7]) for l in linhas] == [
        ("Transação (crédito) 09:30", "Transações recebidas", 4, None, None),
        ("Tarifa Stone (Transação)", "Tarifas bancárias", None, 0.39, 1003.61),
        ("Pagamento (crédito) 09:30", "Boletos recebidos", 150, None, None),
        ("Tarifa Stone (Pagamento)", "Tarifas bancárias", None, 2, 1151.61),
        ("Pix enviado 10:00", "PIX enviado", None, 100, 1051.61),
    ]
    assert linhas[2][1] == "34190000000000000001" and linhas[0][2] == "MARIA CLIENTE · ***.111.222-**"
    assert [wb["Resumo"].cell(i, 3).value for i in range(4, 8)] == [1000, None, None, 1051.61]


def test_planilha_nao_reconhecida(client):
    from openpyxl import Workbook

    wb = Workbook()
    wb.active.append(["qualquer", "coisa"])
    arq = BytesIO()
    wb.save(arq)
    r = client.post("/ferramentas/pdf-excel", data={"arquivo": (BytesIO(arq.getvalue()), "x.xlsx")},
                    content_type="multipart/form-data", follow_redirects=True)
    assert "Planilha não reconhecida" in r.get_data(as_text=True)


def _pdf_itau_periodo():
    """Itaú Empresas "Lançamentos do período" (do mais novo para o mais antigo), dados fictícios."""
    doc = Documento("Extrato")
    t = doc.texto
    t(34, 87, "EMPRESA ITAU LTDA CNPJ 11.222.333/0001-81 Agência 1234 Conta 0012345-6", 9)
    t(34, 181, "Lançamentos do período: 01/10/2026 até 31/10/2026", 9)
    for x, texto in ((35, "Data"), (91, "Lançamentos"), (227, "Razão Social"), (364, "CNPJ/CPF"),
                     (472, "Valor (R$)"), (521, "Saldo (R$)")):
        t(x, 207, texto, 9)

    def linha(y, data, lanc="", razao="", doc_="", valor="", saldo=""):
        t(35, y, data, 8)
        t(91, y, lanc, 8)
        t(227, y, razao, 8)
        t(364, y, doc_, 8)
        t(509, y, valor, 8, alinhar="direita")
        t(558, y, saldo, 8, alinhar="direita")

    linha(220, "02/10/2026", "SALDO TOTAL DISPONÍVEL DIA", saldo="1.700,00")
    linha(233, "02/10/2026", "PIX RECEBIDO CLIENTE02/10", "CLIENTE BOM LTDA", "99.888.777/0001-66", "1.000,00")
    t(91, 253.7, "RENDIMENTOS REND PAGO APLIC", 8)                  # lançamento quebrado acima/abaixo
    linha(246, "01/10/2026", "SALDO TOTAL DISPONÍVEL DIA", saldo="700,00")
    linha(259, "01/10/2026", "", "", "", "0,50")
    t(91, 264.3, "AUT MAIS", 8)
    t(227, 274.7, "FORNECEDOR DE PECAS E", 8)                         # razão social quebrada
    linha(280, "01/10/2026", "PAGAMENTOS", "SERVICOS INDUSTRIAIS", "12.345.678/0001-90", "-300,50")
    t(227, 285.3, "LTDA", 8)
    linha(298, "30/09/2026", "SALDO ANTERIOR", saldo="1.000,00")
    t(34, 330, "aviso: Os saldos acima são baseados nas informações disponíveis", 7)
    return doc.gerar()


def test_extrato_itau_lancamentos_do_periodo(client):
    r = client.post("/ferramentas/pdf-excel", data={"arquivo": (BytesIO(_pdf_itau_periodo()), "extrato.pdf")},
                    content_type="multipart/form-data")
    wb = load_workbook(BytesIO(r.data))
    ext = wb["Extrato"]
    assert ext["A1"].value == "EMPRESA ITAU LTDA — Itaú ag. 1234 c/c 0012345-6"
    assert ext["G5"].value == 1000
    linhas = [tuple(c.value for c in ext[r][1:8]) for r in range(6, 9)]
    assert linhas == [
        ("PAGAMENTOS", "FORNECEDOR DE PECAS E SERVICOS INDUSTRIAIS LTDA · 12.345.678/0001-90", "Pagamento Sispag",
         None, 300.5, "=G5+E6-F6", None),
        ("RENDIMENTOS REND PAGO APLIC AUT MAIS", None, "Rendimento aplicação automática", 0.5, None, "=G6+E7-F7", 700),
        ("PIX RECEBIDO CLIENTE02/10", "CLIENTE BOM LTDA · 99.888.777/0001-66", "Recebimento PIX/TED", 1000, None,
         "=G7+E8-F8", 1700),
    ]
    assert [wb["Resumo"].cell(i, 3).value for i in range(4, 8)] == [1000, None, None, 1700]


def _pdf_extrato_caixa():
    """Extrato por período da Caixa (uma linha por lançamento, valores com C/D), dados fictícios."""
    doc = Documento("Extrato")
    linhas = [
        "01/02/2021 Internet Banking CAIXA", "Extrato por período", "Cliente: PADARIA TESTE",
        "Conta: 0239 / 003 / 00001234-5", "Mês: Janeiro/2021", "Período: 1 - 31", "Extrato",
        "Data Mov. Nr. Doc. Histórico Valor Saldo",
        "000000 SALDO ANTERIOR 0,00 100,00 D",
        "04/01/2021 000000 DEB.IOF 10,00 D 110,00 D",
        "05/01/2021 251779 CIEL MS CD 500,00 C 390,00 C",
        "06/01/2021 217097 DB SALARIO 1.000,00 D 610,00 D",
        "Lançamentos do Dia",
        "Data Mov. Nr. Doc. Histórico Valor Saldo",
        "01/02/2021 000000 CR VD CART 10,00 C 600,00 D",
    ]
    for i, l in enumerate(linhas):
        doc.texto(40, 40 + i * 14, l, 9)
    return doc.gerar()


def test_extrato_caixa_organizado(client):
    r = client.post("/ferramentas/pdf-excel", data={"arquivo": (BytesIO(_pdf_extrato_caixa()), "CAIXA.pdf")},
                    content_type="multipart/form-data")
    wb = load_workbook(BytesIO(r.data))
    assert wb.sheetnames == ["Resumo", "Extrato", "Últimos lançamentos"]
    ext = wb["Extrato"]
    assert ext["A1"].value == "PADARIA TESTE — Caixa ag. 0239 c/c 003/00001234-5"
    assert ext["H5"].value == -100  # saldo devedor (D) fica negativo
    linhas = [tuple(c.value for c in ext[r][1:9]) for r in range(6, 9)]
    assert linhas == [
        ("DEB.IOF", None, None, "Juros/IOF", None, 10, "=H5+F6-G6", -110),
        ("CIEL MS CD", "251779", "Cielo · Maestro (débito)", "Recebíveis de cartão", 500, None, "=H6+F7-G7", 390),
        ("DB SALARIO", "217097", None, "Salários", None, 1000, "=H7+F8-G8", -610),
    ]
    assert [wb["Resumo"].cell(i, 3).value for i in range(4, 8)] == [-100, None, None, -610]
    ult = wb["Últimos lançamentos"]
    assert ult["H5"].value == -610 and ult["B6"].value == "CR VD CART" and ult["I6"].value == -600


def _pdf_itau_conta():
    """Itaú "lançamentos período" com datas "02 / set" e linhas de mês, dados fictícios."""
    doc = Documento("Extrato")
    t = doc.texto
    t(31, 144, "LOJA ITAU LTDA", 8)
    t(298, 144, "agência", 8)
    t(353, 144, "conta corrente", 8)
    t(31, 152, "11.222.333/0001-81", 8)
    t(298, 152, "1234", 8)
    t(353, 152, "05555-1", 8)
    t(28, 178, "saldo disponível em conta", 9)
    t(28, 230, "lançamentos período: 01/09/2026 até 30/09/2026", 9)
    for x, texto in ((28, "data"), (77, "lançamentos"), (321, "ag/origem"), (400, "valor (R$)"), (519, "saldo (R$)")):
        t(x, 260, texto, 9)
    linhas = [("31 / ago", "SALDO ANTERIOR", "", "1.000,00"), None,
              ("02 / set", "TAR MAXCTA PJ MENS 08/26", "-100,00", ""),
              ("02 / set", "REND PAGO APLIC AUT MAIS", "0,50", ""),
              ("02 / set", "SALDO TOTAL DISPON#VEL DIA", "", "900,50"),
              ("09 / set", "SISPAG CLIENTE BOM", "99,50", ""),
              ("09 / set", "SALDO TOTAL DISPON#VEL DIA", "", "1.000,00")]
    y = 279
    for l in linhas:
        if l is None:
            t(28, y, "setembro 2026", 9)
        else:
            data, desc, val, saldo = l
            t(28, y, data, 9)
            t(77, y, desc, 9)
            t(435, y, val, 9, alinhar="direita")
            t(557, y, saldo, 9, alinhar="direita")
        y += 18
    t(28, y + 10, "saldo da conta corrente", 9)
    t(200, y + 28, "descrição valor (R$) saldo (R$)", 9)
    return doc.gerar()


def test_extrato_itau_lancamentos_conta(client):
    r = client.post("/ferramentas/pdf-excel", data={"arquivo": (BytesIO(_pdf_itau_conta()), "MILEIDE.pdf")},
                    content_type="multipart/form-data")
    wb = load_workbook(BytesIO(r.data))
    ext = wb["Extrato"]
    assert ext["A1"].value == "LOJA ITAU LTDA — Itaú ag. 1234 c/c 05555-1"
    assert ext["G5"].value == 1000
    linhas = [tuple(c.value for c in ext[r][:8]) for r in range(6, 9)]
    assert [l[0].strftime("%d/%m/%Y") for l in linhas] == ["02/09/2026", "02/09/2026", "09/09/2026"]
    assert [l[1:5] + l[7:] for l in linhas] == [
        ("TAR MAXCTA PJ MENS 08/26", None, "Tarifas bancárias", None, None),
        ("REND PAGO APLIC AUT MAIS", None, "Rendimento aplicação automática", 0.5, 900.5),
        ("SISPAG CLIENTE BOM", "CLIENTE BOM", "Recebimento Sispag", 99.5, 1000),
    ]
    assert [wb["Resumo"].cell(i, 3).value for i in range(4, 8)] == [1000, None, None, 1000]


def _converte(client, pdf, nome):
    r = client.post("/ferramentas/pdf-excel", data={"arquivo": (BytesIO(pdf), nome)},
                    content_type="multipart/form-data")
    assert r.status_code == 200
    return load_workbook(BytesIO(r.data))


def _linhas(ws, inicio, fim, colunas=9):
    return [tuple(c.value for c in ws[r][1:colunas]) for r in range(inicio, fim)]


def _pdf_bb():
    """Banco do Brasil, "Consultas - Extrato de conta corrente", dados fictícios."""
    doc = Documento("Extrato")
    linhas = [
        "Consultas - Extrato de conta corrente", "Cliente - Conta atual", "Agência 1234-5",
        "Conta corrente 9999-1PADARIA TESTE", "Período do extrato de 01 / 09 / 2026 até 30 / 09 / 2026", "Lançamentos",
        "Dt. balancete Dt. movimento Ag. origem Lote Histórico Documento Valor R$ Saldo",
        "31/08/2026 0000 00000000 Saldo Anterior 100,00 C",
        "01/09/2026 0000 14397821 Pix - Recebido 10.804.407 50,00 C",
        "01/09 08:04 04553969000140 CLIENTE BOM",
        "01/09/2026 0000 13105 Tarifa Pacote Serviços 30,00 D 120,00 C",
        "02/09/2026 0000 14020 Brasilprev 20,00 D 100,00 C",
        "BRASILPREV SEGUROS",
        "30/09/2026 0000 00000000 S A L D O 100,00 C",
        "------------------------------------------------",
    ]
    for i, l in enumerate(linhas):
        doc.texto(40, 40 + i * 14, l, 9)
    return doc.gerar()


def test_extrato_bb_organizado(client):
    wb = _converte(client, _pdf_bb(), "BB.pdf")
    ext = wb["Extrato"]
    assert ext["A1"].value == "PADARIA TESTE — Banco do Brasil ag. 1234-5 c/c 9999-1"
    linhas = [(l[0], l[2], l[3], l[4], l[5], l[7]) for l in _linhas(ext, 6, 9)]
    assert linhas == [
        ("Pix - Recebido", "04553969000140 CLIENTE BOM", "Recebimento PIX/TED", 50, None, None),
        ("Tarifa Pacote Serviços", None, "Tarifas bancárias", None, 30, 120),
        ("Brasilprev", "BRASILPREV SEGUROS", "Seguros", None, 20, 100),
    ]
    assert [wb["Resumo"].cell(i, 3).value for i in (4, 7)] == [100, 100]


def _pdf_c6():
    """C6 Bank exportado pelo app, dados fictícios."""
    doc = Documento("Extrato")
    t = doc.texto
    t(40, 40, "Extrato exportado no dia 11 de maio de 2026 às 12:04", 9)
    t(40, 56, "LOJA C6 LTDA • 11.222.333/0001-81", 9)
    t(40, 70, "Agência: 1 • Conta: 12345678", 9)
    t(40, 84, "Extrato Período • 1 de abril de 2026 até 30 de abril de 2026", 9)
    t(40, 100, "Abril 2026 ( 01/04/2026 - 30/04/2026 ) Entradas: R$ 1.000,00 • Saídas: R$ 300,00", 9)
    for x, s in ((150, "Tipo"), (260, "Descrição"), (520, "Valor")):
        t(x, 120, s, 9)
    y = 140
    for l in (("01/04", "01/04", "Entrada PIX", "Pix recebido de CLIENTE BOM", "R$ 1.000,00"),
              ("02/04", "02/04", "Pagamento", "SIMPLES NACIONAL", "-R$ 300,00"), ("02/04/26", "1.200,00")):
        if len(l) == 2:
            t(40, y, f"Saldo do dia {l[0]} R$ {l[1]}", 9)
        else:
            t(40, y, l[0], 9)
            t(80, y, l[1], 9)
            t(150, y, l[2], 9)
            t(260, y, l[3], 9)
            t(560, y, l[4], 9, alinhar="direita")
        y += 16
    return doc.gerar()


def test_extrato_c6_organizado(client):
    wb = _converte(client, _pdf_c6(), "C6.pdf")
    ext = wb["Extrato"]
    assert ext["A1"].value == "LOJA C6 LTDA — C6 Bank ag. 1 c/c 12345678"
    assert ext["G5"].value == 500  # saldo anterior deduzido do primeiro saldo do dia
    linhas = [(l[0], l[1], l[2], l[3], l[4], l[6]) for l in _linhas(ext, 6, 8)]
    assert linhas == [("Entrada PIX", "CLIENTE BOM", "Recebimento PIX/TED", 1000, None, None),
                      ("Pagamento", "SIMPLES NACIONAL", "Tributos/guias", None, 300, 1200)]
    assert [wb["Resumo"].cell(i, 3).value for i in range(4, 8)] == [500, 1000, 300, 1200]


def _pdf_safra():
    """Banco Safra, "Extrato de Movimentação" (dias do mais novo ao mais antigo), dados fictícios."""
    doc = Documento("Extrato")
    linhas = [
        "Banco Safra S/A Página 1 de 1", "Extrato de Movimentação PANIFICADORA TESTE",
        "CNPJ: 011.222.333 | AG: 0016 | CONTA: 00123456-7", "Período de 01/07/2026 a 31/07/2026",
        "LANÇAMENTOS REALIZADOS", "Data Lançamento Quantidade Valor (R$)",
        "02/07 PIX RECEBIDO 3 300,00", "02/07 DEPOSITO EM POUPANCA 1 -300,00", "02/07 CONTA CORRENTE 0 0,00",
        "02/07 SALDO POUPANCA PLUS 0 300,00",
        "01/07 DEBITO ALUGUEL POS/TEF SAFRAPAY 1 -50,00", "01/07 CREDITO DE POUPANCA 1 50,00",
        "01/07 CONTA CORRENTE 0 0,00",
    ]
    for i, l in enumerate(linhas):
        doc.texto(40, 40 + i * 14, l, 9)
    return doc.gerar()


def test_extrato_safra_organizado(client):
    wb = _converte(client, _pdf_safra(), "SAFRA.pdf")
    assert wb.sheetnames == ["Resumo", "Extrato", "Poupança Plus"]
    ext = wb["Extrato"]
    assert ext["A1"].value == "PANIFICADORA TESTE — Safra ag. 0016 c/c 00123456-7"
    rows = [tuple(c.value for c in ext[r][:8]) for r in range(6, 10)]
    assert [(r[0].strftime("%d/%m"), r[1], r[2], r[3], r[4], r[5], r[7]) for r in rows] == [
        ("01/07", "DEBITO ALUGUEL POS/TEF SAFRAPAY", None, "Tarifas bancárias", None, 50, None),
        ("01/07", "CREDITO DE POUPANCA", None, "Resgate de aplicação", 50, None, 0),
        ("02/07", "PIX RECEBIDO", "3 lançamentos", "Recebimento PIX/TED", 300, None, None),
        ("02/07", "DEPOSITO EM POUPANCA", None, "Aplicação financeira", None, 300, 0),
    ]


def _pdf_nubank():
    """Nubank PJ: dias com totais de entradas e saídas e saldo do dia, dados fictícios."""
    doc = Documento("Extrato")
    t = doc.texto
    t(40, 40, "LOJA NU LTDA", 9)
    t(40, 54, "CNPJ 11.222.333/0001-81 Agência 0001 Conta", 9)
    t(40, 68, "1234567-8", 9)
    t(40, 82, "01 DE JANEIRO DE 2026 a 31 DE JANEIRO DE 2026 VALORES EM R$", 9)
    for i, (rot, v) in enumerate((("Saldo inicial", "1.000,00"), ("Rendimento líquido", "+0,02"),
                                  ("Total de entradas", "+500,00"), ("Total de saídas", "-200,00"),
                                  ("Saldo final do período", "1.300,02"))):
        t(40, 100 + i * 14, f"{rot} {v}", 9)
    t(40, 180, "Movimentações", 9)
    y = 200
    for l in (("05 JAN 2026", "Total de entradas", "+ 500,00"), ("Transferência recebida pelo Pix", "CLIENTE BOM -", "500,00"),
              ("", "BCO TESTE Agência: 1 Conta: 2", ""),
              ("", "Total de saídas", "- 200,00"), ("Pagamento de boleto efetuado", "FORNECEDOR X", "200,00"),
              ("", "Saldo do dia", "1.300,00")):
        if l[0] and l[1].startswith("Total"):
            t(40, y, l[0], 9)
            t(130, y, l[1], 9)
        elif l[1].startswith(("Total", "Saldo do dia")):
            t(130, y, l[1], 9)
        else:
            if l[0]:
                t(130, y, l[0], 9)
            t(260, y, l[1], 9)
        if l[2]:
            t(560, y, l[2].replace("+ ", "+").replace("- ", "-") if not l[1].startswith("Total") else l[2], 9,
              alinhar="direita")
        y += 14
    t(40, y + 20, "Tem alguma dúvida? Fale com a gente", 9)
    return doc.gerar()


def test_extrato_nubank_organizado(client):
    wb = _converte(client, _pdf_nubank(), "NUBANK.pdf")
    ext = wb["Extrato"]
    assert ext["A1"].value == "LOJA NU LTDA — Nubank ag. 0001 c/c 1234567-8"
    rows = [tuple(c.value for c in ext[r][1:8]) for r in range(6, 9)]
    assert [(r[0], r[1], r[2], r[3], r[4], r[6]) for r in rows] == [
        ("Transferência recebida pelo Pix", "CLIENTE BOM · BCO TESTE Agência: 1 Conta: 2", "Recebimento PIX/TED", 500,
         None, None),
        ("Pagamento de boleto efetuado", "FORNECEDOR X", "Boletos/contas pagas", None, 200, 1300),
        ("Rendimento líquido do período (resumo do Nubank)", None, "Rendimento aplicação automática", 0.02, None,
         1300.02),
    ]
    assert [wb["Resumo"].cell(i, 3).value for i in range(4, 8)] == [1000, 500.02, 200, 1300.02]


def _pdf_bmp():
    """BMP "Extrato Geral" (dias do mais novo ao mais antigo), dados fictícios."""
    doc = Documento("Extrato")
    t = doc.texto
    t(40, 40, "LOJA BMP LTDA", 9)
    t(40, 54, "BANCO 274 | AGÊNCIA 0001-8 | CONTA 123456-7", 9)
    doc.nova_pagina()
    t(40, 40, "Extrato Geral", 9)
    t(40, 54, "Razão Social: LOJA BMP Agência: 0001-8 Período: 01/09/2026 a 02/09/2026", 9)
    t(40, 68, "MOVIMENTAÇÕES", 9)

    def cabecalho(y):
        for x, s in ((29, "Hora"), (70, "Tipo"), (160, "Identificação"), (430, "Movimentações"), (500, "(R$)"),
                     (530, "Observações")):
            t(x, y, s, 8)

    def lanc(y, data, hora, tipo1, tipo2, ident, sinal, v, extra=()):
        t(29, y, data, 8)
        t(70, y, tipo1, 8)
        t(160, y, ident, 8)
        t(440, y, f"{sinal} R$ {v}", 8)
        t(530, y, "-", 8)
        t(29, y + 9, hora, 8)
        if tipo2:
            t(70, y + 9, tipo2, 8)
        for i, e in enumerate(extra):
            t(160, y + 9 + i * 9, e, 8)

    t(40, 90, "02/09/2026 quarta-feira Saldo inicial do dia R$ 1.499,70", 8)
    cabecalho(104)
    lanc(118, "02/09/26", "09h00", "ENVIO PIX", "", "FORNECEDOR X", "-", "499,70", ("ID Transação: 3",))
    t(40, 150, "Saldo final do dia R$ 1.000,00", 8)
    t(40, 170, "01/09/2026 terça-feira Saldo inicial do dia R$ 1.000,00", 8)
    cabecalho(184)
    lanc(198, "01/09/26", "08h01", "CUSTO", "RECEBIMENTO PIX", "-", "-", "0,30", ("ID Transação: 2",))
    lanc(226, "01/09/26", "08h00", "RECEBIMENTO PIX", "", "CLIENTE BOM", "+", "500,00",
         ("DOC: **.***.333/***1-81", "ID Transação: 1"))
    t(40, 262, "Saldo final do dia R$ 1.499,70", 8)
    return doc.gerar()


def test_extrato_bmp_organizado(client):
    wb = _converte(client, _pdf_bmp(), "BMP.pdf")
    ext = wb["Extrato"]
    assert ext["A1"].value == "LOJA BMP LTDA — BMP ag. 0001-8 c/c 123456-7"
    rows = [tuple(c.value for c in ext[r][:9]) for r in range(6, 9)]
    assert [(r[0].strftime("%d/%m"),) + r[1:7] + r[8:] for r in rows] == [
        ("01/09", "RECEBIMENTO PIX (08h00)", "1", "CLIENTE BOM · **.***.333/***1-81", "Recebimento PIX/TED", 500, None,
         None),
        ("01/09", "CUSTO RECEBIMENTO PIX (08h01)", "2", None, "Tarifas bancárias", None, 0.3, 1499.7),
        ("02/09", "ENVIO PIX (09h00)", "3", "FORNECEDOR X", "PIX enviado", None, 499.7, 1000),
    ]
    assert [wb["Resumo"].cell(i, 3).value for i in (4, 7)] == [1000, 1000]


def _pdf_caixa_mes(mes, saldo_ini, lancs):
    """Extrato da Caixa (mesma conta) de um mês, com saldos encadeados."""
    doc = Documento("Extrato")
    linhas = ["01/02/2021 Internet Banking CAIXA", "Extrato por período", "Cliente: PADARIA TESTE",
              "Conta: 0239 / 003 / 00001234-5", f"Mês: {mes}/2021", "Período: 1 - 28", "Extrato",
              "Data Mov. Nr. Doc. Histórico Valor Saldo",
              f"000000 SALDO ANTERIOR 0,00 {saldo_ini:.2f} C".replace(".", ",")]
    saldo = saldo_ini
    for data, hist, valor in lancs:
        saldo += valor
        cd = "C" if valor > 0 else "D"
        linhas.append(f"{data} 000000 {hist} {abs(valor):.2f} {cd} {saldo:.2f} C".replace(".", ","))
    for i, l in enumerate(linhas):
        doc.texto(40, 40 + i * 14, l, 9)
    return doc.gerar()


def _enviar_varios(client, arquivos, **extra):
    data = {"arquivo": [(BytesIO(c), n) for n, c in arquivos], "numeros": "on", **extra}
    r = client.post("/ferramentas/pdf-excel", data=data, content_type="multipart/form-data")
    assert r.status_code == 200, r.get_data(as_text=True)[:500]
    return r, load_workbook(BytesIO(r.data))


def test_varios_extratos_da_mesma_conta_viram_um_so(client):
    fev = _pdf_caixa_mes("Fevereiro", 600, [("02/02/2021", "CR VD CART", 50), ("10/02/2021", "DEB.IOF", -10)])
    jan = _pdf_caixa_mes("Janeiro", 500, [("05/01/2021", "CR VD CART", 150), ("20/01/2021", "DEB.IOF", -50)])
    r, wb = _enviar_varios(client, [("fev.pdf", fev), ("jan.pdf", jan)])  # fora de ordem
    assert "unificado_2_arquivos.xlsx" in r.headers["Content-Disposition"]
    assert wb.sheetnames == ["Resumo", "Extrato"]
    ext = wb["Extrato"]
    datas = [ext.cell(r_, 1).value.strftime("%d/%m") for r_ in range(6, 10)]
    assert datas == ["05/01", "20/01", "02/02", "10/02"]  # janeiro antes de fevereiro
    assert ext["G5"].value == 500 and ext["G4"].value == "Saldo (R$)"  # saldo anterior do primeiro mês
    assert wb["Resumo"]["C7"].value == 640  # saldo final do último mês


def test_varios_pdfs_comuns_numa_aba_ou_uma_por_arquivo(client):
    r, wb = _enviar_varios(client, [("balancete A.pdf", _pdf_relatorio()), ("balancete B.pdf", _pdf_relatorio())],
                           modo="layout")
    assert wb.sheetnames == ["PDFs unificados"]
    ws = wb["PDFs unificados"]
    arquivos = {ws.cell(r_, 1).value for r_ in range(2, ws.max_row + 1)}
    assert ws["A1"].value == "Arquivo" and arquivos == {"balancete A.pdf", "balancete B.pdf"}
    r, wb = _enviar_varios(client, [("balancete A.pdf", _pdf_relatorio()), ("balancete A.pdf", _pdf_relatorio())],
                           modo="layout", aba_por_arquivo="on")
    assert wb.sheetnames == ["balancete A", "balancete A 2"]


def test_contas_diferentes_e_pdf_comum_no_mesmo_arquivo(client):
    caixa = _pdf_caixa_mes("Janeiro", 500, [("05/01/2021", "CR VD CART", 150)])
    r, wb = _enviar_varios(client, [("caixa.pdf", caixa), ("itau.pdf", _pdf_itau_conta()),
                                    ("relatorio.pdf", _pdf_relatorio())])
    nomes = wb.sheetnames
    assert nomes[0] == "PDFs unificados"
    resumos = [n for n in nomes if n.startswith("Resumo ")]
    assert len(resumos) == 2 and any("Caixa" in n for n in resumos) and any("Itaú" in n for n in resumos)
    # as fórmulas do Resumo apontam para a aba Extrato da mesma conta
    for n in resumos:
        ext = "Extrato " + n[len("Resumo "):]
        assert ext in nomes and f"'{ext}'!" in wb[n]["B4"].value


def _pdf_bb_navegador():
    """BB autoatendimento PJ impresso pelo navegador: cabeçalho "Dt. balancete" em duas linhas, código do
    histórico separado do lote, lançamento com duas datas e cabeçalho/rodapé da impressão (dados fictícios)."""
    doc = Documento("Extrato")
    linhas = [
        "04/12/2026, 08:59 Banco do Brasil", "Visualizar Pix agrupados",
        "Consultas - Extrato de conta corrente 04/12/2026 08:59:41", "Cliente - Conta atual", "Agência 1234-5",
        "Conta corrente 9999-1 EMPRESA TESTE LTDA", "Período do", "de 01 / 11 / 2026 até 30 / 11 / 2026", "extrato",
        "Lançamentos", "Dt. Dt.", "Ag. origem Lote Histórico Documento Valor R$ Saldo", "balancete movimento",
        "30/10/2026 0000 00000 000 Saldo Anterior 1.000,00 C",
        "03/11/2026 3062 99015 870 Transferência recebida 553.062.000.018.180 500,00 C",
        "03/11 08:43 CLIENTE BOM LTDA",
        "30/10/2026 03/11/2026 0000 12378 619 Devolução Juros-Lim Esp 511.057.727 10,00 C",
        "dias sem juros",
        "03/11/2026 0000 13105 109 Pagamento de Boleto 110.302 200,00 D 1.310,00 C",
        "FORNECEDOR XYZ LTDA",
        "https://autoatendimento2.bb.com.br/apf-apj-autoatendimento/index.html 1/2",
        "04/11/2026 0000 13105 144 Pix - Enviado 110.306 110,00 D 1.200,00 C",
        "04/11 09:06 PRESTADOR DE SERVICO",
        "30/11/2026 0000 00000 999 S A L D O 1.200,00 C",
        "------------------------------------------------",
    ]
    for i, l in enumerate(linhas):
        doc.texto(40, 40 + i * 14, l, 9)
    return doc.gerar()


def test_extrato_bb_impresso_pelo_navegador(client):
    wb = _converte(client, _pdf_bb_navegador(), "bb_navegador.pdf")
    assert wb.sheetnames == ["Resumo", "Extrato"]
    ws = wb["Extrato"]
    assert "Banco do Brasil ag. 1234-5 c/c 9999-1" in ws["A1"].value and "01/11/2026 a 30/11/2026" in ws["A2"].value
    cab = [c.value for c in ws[4]]
    linhas = [[c.value for c in row] for row in ws.iter_rows(min_row=6, max_row=9)]
    hist, fav, ent, sai = (cab.index(n) for n in ("Histórico (banco)", "Favorecido / Detalhe", "Entrada (R$)", "Saída (R$)"))
    assert [l[hist] for l in linhas] == ["Transferência recebida", "Devolução Juros-Lim Esp", "Pagamento de Boleto",
                                         "Pix - Enviado"]
    assert linhas[0][fav] == "CLIENTE BOM LTDA" and linhas[2][fav] == "FORNECEDOR XYZ LTDA"  # rodapé da página fora
    assert linhas[1][0].day == 3  # duas datas: vale a do movimento
    assert [l[ent] for l in linhas] == [500, 10, None, None] and [l[sai] for l in linhas] == [None, None, 200, 110]
