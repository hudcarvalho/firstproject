from datetime import datetime
from io import BytesIO

from openpyxl import Workbook

ESPERADO = (b"1,02/01/2026,571,858,22.84,1006,IOF,,0\r\n"
            b"2,03/01/2026,16,858,700,1006,SUPRIMENTO DE CAIXA,,219\r\n"
            b"3,04/01/2026,628,858,400,1006,SUPRIMENTO DE CAIXA,,0\r\n"
            b"4,05/01/2026,1653,858,11.28,1006,TAR C/C SISPAG,,0\r\n"
            b"5,06/01/2026,37,858,2658,1006,VALORES A IDENTIFICA - INT PAG TIT 175324004590,,0\r\n"
            b"6,03/01/2018,172,858,940.95,1006,PAGAMENTO DE FGTS REF. 12/2017,,0\r\n")


def _planilha():
    wb = Workbook()
    ws = wb.active
    ws.append(["Data", None, None, "Lançamento", "Valor (R$)", "Participante"])
    for d, deb, cred, hist, v, p in (
            ("02/01/2026", 571, 858, "IOF", 22.84, None), ("03/01/2026", 16, 858, "SUPRIMENTO DE CAIXA", 700, 219),
            ("04/01/2026", 628, 858, "SUPRIMENTO DE CAIXA", 400, None),
            ("05/01/2026", 1653, 858, "TAR C/C SISPAG", 11.28, None),
            ("06/01/2026", 37, 858, "VALORES A IDENTIFICA - INT PAG TIT 175324004590", 2658, None),
            ("03/01/2018", 172, 858, "PAGAMENTO DE FGTS REF. 12/2017", 940.95, None)):
        ws.append([datetime.strptime(d, "%d/%m/%Y"), deb, cred, hist, v, p])
    ws.append([None, None, None, None, None, None])
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_menu_e_tela(client):
    assert "Converter Excel em TXT" in client.get("/ferramentas/pdf-excel").get_data(as_text=True)
    r = client.get("/ferramentas/excel-txt")
    assert r.status_code == 200 and 'value="1006"' in r.get_data(as_text=True)


def test_converte_igual_ao_modelo(client):
    r = client.post("/ferramentas/excel-txt", data={"arquivo": (BytesIO(_planilha()), "lanc.xlsx"), "codigo": "1006"},
                    content_type="multipart/form-data")
    assert r.status_code == 200
    assert r.headers["X-Linhas"] == "6"
    assert "lanc.txt" in r.headers["Content-Disposition"]
    assert r.data == ESPERADO


def test_valores_texto_virgula_no_historico_e_codigo():
    from app.excel_txt import converter
    wb = Workbook()
    wb.active.append(["01/02/2026", "10", "20", "PAGTO X,Y", "1.234,50", ""])
    buf = BytesIO()
    wb.save(buf)
    txt, n = converter(buf.getvalue(), codigo="2000")
    assert n == 1 and txt == b"1,01/02/2026,10,20,1234.5,2000,PAGTO X.Y,,0\r\n"


def test_erros(client):
    r = client.post("/ferramentas/excel-txt", data={"arquivo": (BytesIO(b"nada"), "x.txt"), "codigo": "1006"},
                    content_type="multipart/form-data")
    assert "não é uma planilha" in r.get_data(as_text=True)
    wb = Workbook()
    wb.active.append(["Data", None, None, "Lançamento", "Valor", "Participante"])
    wb.active.append(["02/01/2026", 1, 2, "IOF", "abc", None])
    buf = BytesIO()
    wb.save(buf)
    r = client.post("/ferramentas/excel-txt", data={"arquivo": (BytesIO(buf.getvalue()), "x.xlsx"), "codigo": "1006"},
                    content_type="multipart/form-data")
    assert "linha 2: valor inválido" in r.get_data(as_text=True)


def test_valor_negativo_sai_sem_sinal():
    from app.excel_txt import converter
    wb = Workbook()
    for v in (-22.84, "-700,00", "(1.234,56)", "11,28-", "R$ -5,10"):
        wb.active.append(["01/02/2026", 10, 20, "TESTE", v, None])
    buf = BytesIO()
    wb.save(buf)
    txt, n = converter(buf.getvalue())
    assert [l.split(b",")[4] for l in txt.splitlines()] == [b"22.84", b"700", b"1234.56", b"11.28", b"5.1"]
    assert b"-" not in txt


def test_so_primeira_aba_e_linhas_que_nao_sao_lancamento():
    from app.excel_txt import converter
    wb = Workbook()
    ws = wb.active
    ws.title = "Lançamentos"
    ws.append(["RELATÓRIO DE LANÇAMENTOS"])
    ws.append(["Data", None, None, "Lançamento", "Valor (R$)", "Participante"])
    ws.append([datetime(2026, 1, 2), 571, 858, "IOF", 22.84, None])
    ws.append([46025, 16, 858, "SUPRIMENTO DE CAIXA", 700, 219])  # data como número do Excel
    ws.append(["2026-01-04", 628, 858, "SUPRIMENTO DE CAIXA", 400, None])
    ws.append([None, None, None, "TOTAL", 1122.84, None])
    ws.append(["Observação: conferido", None, None, None, None, None])
    outra = wb.create_sheet("Resumo")
    outra.append(["qualquer", "coisa", "texto", "TOTAL", "abc", None])
    outra.append([datetime(2026, 2, 1), "x", "y", "NÃO ENTRA", "erro", None])
    buf = BytesIO()
    wb.save(buf)
    txt, n = converter(buf.getvalue())
    assert n == 3
    assert txt == (b"1,02/01/2026,571,858,22.84,1006,IOF,,0\r\n"
                   b"2,03/01/2026,16,858,700,1006,SUPRIMENTO DE CAIXA,,219\r\n"
                   b"3,04/01/2026,628,858,400,1006,SUPRIMENTO DE CAIXA,,0\r\n")


def test_primeira_aba_sem_lancamentos_avisa_o_nome():
    import pytest

    from app.excel_txt import ErroPlanilha, converter
    wb = Workbook()
    wb.active.title = "Capa"
    wb.create_sheet("Dados").append([datetime(2026, 1, 2), 1, 2, "IOF", 1, None])
    buf = BytesIO()
    wb.save(buf)
    with pytest.raises(ErroPlanilha, match="primeira aba .*Capa"):
        converter(buf.getvalue())


def test_ignora_abas_ocultas_e_cabecalho_descricao_debito():
    from app.excel_txt import converter
    wb = Workbook()
    oculta = wb.active
    oculta.title = "ITAU 01.2026"
    oculta.sheet_state = "hidden"
    oculta.append(["DATA", "DESCRIÇÃO", "DÉBITO", "CRÉDITO", "SALDO"])
    oculta.append([datetime(2026, 1, 5), "Pagamentos", 16351.27, None, 16400.87])
    ws = wb.create_sheet("BB SERVIÇOS 01.2026")
    ws.append(["DATA", None, None, "DESCRIÇÃO", "DÉBITO", "CRÉDITO"])
    ws.append([datetime(2026, 5, 11), 1653, 842, "Tarifa", 87.82, None])
    ws.append([datetime(2026, 5, 29), 842, 3530, "Transferência Striker Bar BB", 2370, None])
    buf = BytesIO()
    wb.save(buf)
    txt, n = converter(buf.getvalue())
    assert txt == ("1,11/05/2026,1653,842,87.82,1006,Tarifa,,0\r\n"
                   "2,29/05/2026,842,3530,2370,1006,Transferência Striker Bar BB,,0\r\n").encode("cp1252")


def test_formato_do_historico(client):
    from app.excel_txt import formatar_historico
    assert formatar_historico("pagamento de fornecedor ref nf 1234", "titulo") == "Pagamento de Fornecedor Ref NF 1234"
    assert formatar_historico("PIX ENVIADO PARA JOÃO DA SILVA", "titulo") == "PIX Enviado para João da Silva"
    assert formatar_historico("conta de água/luz", "maiusculas") == "CONTA DE ÁGUA/LUZ"
    assert formatar_historico("Texto Misto", "manter") == "Texto Misto"
    assert "Primeira Letra de Cada Palavra" in client.get("/ferramentas/excel-txt").get_data(as_text=True)

    def converter(formato):
        r = client.post("/ferramentas/excel-txt", data={"arquivo": (BytesIO(_planilha()), "lanc.xlsx"), "codigo": "1006",
                                                        "historico": formato}, content_type="multipart/form-data")
        return r.data.decode("cp1252").splitlines()

    titulo = converter("titulo")
    assert titulo[1] == "2,03/01/2026,16,858,700,1006,Suprimento de Caixa,,219"
    assert titulo[0].endswith(",IOF,,0") and "Pagamento de FGTS Ref. 12/2017" in titulo[5]
    assert converter("maiusculas")[1].endswith(",SUPRIMENTO DE CAIXA,,219")
    assert converter("manter")[1].endswith(",SUPRIMENTO DE CAIXA,,219")  # padrão: como está na planilha
