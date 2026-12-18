"""Transferência de saldos de participantes para o participante estourado (balancete fictício)."""
from decimal import Decimal as D
from io import BytesIO

import pytest

from app import transferencia_saldos as ts
from app.pdf_simples import Documento

CLIENTES = [("16", "01.1.2.01.000073324", "ADRIANA TESTE", "1.440,45", "0,00", "0,00", "1.440,45"),
            ("16", "01.1.2.01.000086138", "ALIA INDUSTRIA E COMERCIO DE MOVEIS E DECORACOES EIRELI", "5.474,60",
             "0,00", "0,00", "5.474,60"),
            ("16", "01.1.2.01.000000219", "CLIENTES/FORNECEDORES DIVERSOS", "(7.000,00)", "100,00", "3.000,00",
             "(9.900,00)"),
            ("16", "01.1.2.01.000104290", "CLIENTE INVERTIDO", "(150,00)", "0,00", "0,00", "(150,00)"),
            ("16", "01.1.2.01.000000999", "CLIENTE ZERADO", "0,00", "0,00", "0,00", "0,00")]
FORNECEDORES = [("148", "02.1.1.01.000289554", "FORNECEDOR A LTDA", "0,00", "0,00", "132,14", "132,14"),
                ("148", "02.1.1.01.000000219", "CLIENTES/FORNECEDORES DIVERSOS", "0,00", "500,00", "0,00",
                 "(500,00)"),
                ("148", "02.1.1.01.000009570", "FORNECEDOR, INVERTIDO", "0,00", "10,00", "0,00", "(10,00)")]


def _pdf(linhas, periodo="01/01/2025 a 31/12/2025"):
    d = Documento("Balancete")
    d.texto(119, 46, f"Balancete Consolidado de {periodo}", 9)
    d.texto(119, 59, "Empresa: 9999 - Empresa Teste Ltda", 9)
    y = 104
    for x, t in ((33, "Conta"), (57, "Classificação"), (120, "Tipo"), (144, "Nome da conta contábil")):
        d.texto(x, y, t, 8)
    for x, t in ((352.7, "Saldo anterior"), (423.9, "Débito"), (494.7, "Crédito"), (565.4, "Saldo atual")):
        d.texto(x, y, t, 8, alinhar="direita")
    y += 12
    for conta, cls, nome, *valores in linhas:
        d.texto(52.7, y, conta, 8, alinhar="direita")
        d.texto(57, y, cls, 8)
        if len(nome) > 40:  # nome comprido: quebra e os valores vão para a linha de baixo
            corte = nome.rfind(" ", 0, 40)
            d.texto(144, y, nome[:corte], 8)
            y += 9
            d.texto(144, y, nome[corte + 1:], 8)
        else:
            d.texto(144, y, nome, 8)
        for x, v in zip((352.7, 423.9, 494.7, 565.4), valores):
            d.texto(x, y, v, 8, alinhar="direita")
        y += 12
    d.texto(30, y + 40, "EXATA CONTABIL - Contabilista CPF: 111.222.333-44", 8)
    return d.gerar()


def _saldos_apos(participantes, linhas):
    """Aplica o TXT nos saldos (em termos de débito) e devolve {codigo: saldo devedor}."""
    saldos = {p.codigo: p.devedor for p in participantes}
    for l in linhas:
        seq, data, deb, cred, valor, cod, hist, _, part = l.split(",")
        saldos[part] += D(valor) if deb else -D(valor)
    return saldos


def test_le_balancete():
    data, ps = ts.ler_balancete(_pdf(CLIENTES))
    assert data == "31/12/2025"
    assert [(p.codigo, p.saldo) for p in ps] == [("73324", D("1440.45")), ("86138", D("5474.60")),
                                                 ("219", D("-9900.00")), ("104290", D("-150.00")), ("999", D(0))]
    assert ps[1].nome == "ALIA INDUSTRIA E COMERCIO DE MOVEIS E DECORACOES EIRELI"
    assert ts.principal_sugerido(ps).codigo == "219"


def test_clientes_zeram_contra_o_principal():
    txt, resumo = ts.gerar(_pdf(CLIENTES))
    linhas = txt.decode("cp1252").splitlines()
    assert txt.endswith(b"\r\n")
    assert linhas == [
        "1,31/12/2025,16,,1440.45,1006,TRANSFERENCIA DE SALDO - ADRIANA TESTE,,219",
        "2,31/12/2025,16,,5474.6,1006,TRANSFERENCIA DE SALDO - ALIA INDUSTRIA E COMERCIO DE MOVEIS E DECORACOES EIRELI,,219",
        "3,31/12/2025,16,,150,1006,TRANSFERENCIA DE SALDO - CLIENTE INVERTIDO,,104290",
        "4,31/12/2025,,16,1440.45,1006,TRANSFERENCIA DE SALDO - ADRIANA TESTE,,73324",
        "5,31/12/2025,,16,5474.6,1006,TRANSFERENCIA DE SALDO - ALIA INDUSTRIA E COMERCIO DE MOVEIS E DECORACOES EIRELI,,86138",
        "6,31/12/2025,,16,150,1006,TRANSFERENCIA DE SALDO - CLIENTE INVERTIDO,,219",
    ]
    _, ps = ts.ler_balancete(_pdf(CLIENTES))
    saldos = _saldos_apos(ps, linhas)
    assert all(v == 0 for c, v in saldos.items() if c != "219")
    assert saldos["219"] == sum(p.devedor for p in ps) == resumo[0]["saldo_final"]


def test_fornecedores_e_opcoes():
    txt, resumo = ts.gerar(_pdf(FORNECEDORES), codigo="2000", data="30/06/2025")
    linhas = txt.decode("cp1252").splitlines()
    assert linhas == [
        "1,30/06/2025,148,,132.14,2000,TRANSFERENCIA DE SALDO - FORNECEDOR A LTDA,,289554",
        "2,30/06/2025,148,,10,2000,TRANSFERENCIA DE SALDO - FORNECEDOR. INVERTIDO,,219",
        "3,30/06/2025,,148,132.14,2000,TRANSFERENCIA DE SALDO - FORNECEDOR A LTDA,,219",
        "4,30/06/2025,,148,10,2000,TRANSFERENCIA DE SALDO - FORNECEDOR. INVERTIDO,,9570",
    ]
    # principal informado
    txt, _ = ts.gerar(_pdf(FORNECEDORES), principal="9570")
    assert txt.decode("cp1252").splitlines()[0].endswith(",,289554")
    with pytest.raises(ts.ErroBalancete, match="não aparece na conta 148"):
        ts.gerar(_pdf(FORNECEDORES), principal="12345")
    # as duas contas no mesmo balancete
    _, resumo = ts.gerar(_pdf(CLIENTES + FORNECEDORES))
    assert [(r["conta"], r["principal"].codigo, r["zerados"]) for r in resumo] == [("16", "219", 3), ("148", "219", 2)]


def test_tela(client, app):
    from conftest import criar_usuario, entrar
    criar_usuario(app, "a@x.com")
    entrar(client, "a@x.com")
    assert "Transferir saldos de participantes" in client.get("/empresas").get_data(as_text=True)
    assert client.get("/ferramentas/transferencia-saldos").status_code == 200
    r = client.post("/ferramentas/transferencia-saldos",
                    data={"arquivo": (BytesIO(_pdf(CLIENTES)), "SALDOS CLIENTES.pdf"), "codigo": "1006"},
                    content_type="multipart/form-data")
    assert r.status_code == 200 and "SALDOS CLIENTES_transferencia.txt" in r.headers["Content-Disposition"]
    assert r.data.startswith(b"1,31/12/2025,16,,1440.45,")
    r = client.post("/ferramentas/transferencia-saldos",
                    data={"arquivo": (BytesIO(b"nao e pdf"), "x.pdf"), "codigo": "1006"},
                    content_type="multipart/form-data")
    assert "não é um PDF" in r.get_data(as_text=True)


def test_formato_do_historico(client):
    txt, _ = ts.gerar(_pdf(FORNECEDORES), formato="titulo")
    assert txt.decode("cp1252").splitlines()[0] == "1,31/12/2025,148,,132.14,1006,Transferencia de Saldo - Fornecedor a Ltda,,289554"
    txt, _ = ts.gerar(_pdf(FORNECEDORES), formato="maiusculas")
    assert ",TRANSFERENCIA DE SALDO - FORNECEDOR A LTDA," in txt.decode("cp1252")
    assert "Como está no balancete" in client.get("/ferramentas/transferencia-saldos").get_data(as_text=True)
    r = client.post("/ferramentas/transferencia-saldos",
                    data={"arquivo": (BytesIO(_pdf(CLIENTES)), "c.pdf"), "codigo": "1006", "historico": "titulo"},
                    content_type="multipart/form-data")
    assert b",Transferencia de Saldo - Adriana Teste,," in r.data
