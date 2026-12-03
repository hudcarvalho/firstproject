"""Resumo da Folha de Pagamento (RDPrint) convertido em Excel organizado e conferido."""
from io import BytesIO

import pdfplumber
from openpyxl import load_workbook

from app import folha_resumo
from app.pdf_simples import Documento

FOLHA_V = [("1", "SALARIO", "220,00", "10.000,00"), ("3", "HORAS EXTRAS 60%", "10,00", "500,00"),
           ("50", "CREDITO P/ COMPL. SALARIO", "", "100,00")]
FOLHA_D = [("70", "I.N.S.S.", "", "900,00"), ("74", "IMPOSTO DE RENDA", "27,50", "150,00"),
           ("80", "VALE TRANSPORTE", "", "300,00")]
RESC_V = [("1", "SALARIO", "30,00", "2.000,00"), ("37", "AVISO PREVIO INDENIZADO", "30,00", "2.000,00")]
RESC_D = [("70", "I.N.S.S.", "", "200,00")]


def _pdf(empresa="EMPRESA TESTE LTDA", cnpj="11.222.333/0001-81", comp="07/2026"):
    d = Documento("Resumo")
    y = 20

    def cab():
        nonlocal y
        d.texto(5, y, empresa, 8)
        d.texto(420, y, "RESUMO DA FOLHA DE PAGAMENTO", 8)
        d.texto(5, y + 12, f"{cnpj} Processamento: {comp} Pagamento : 06/08/2026 Pag: 0001", 8)
        y += 36

    def secao(titulo, venc, desc, totais, liquido):
        nonlocal y
        d.texto(5, y, f"_____ {titulo} " + "_" * 60, 8)
        y += 24
        for grupo in (venc, desc):
            for i in range(0, len(grupo), 2):
                for x, item in zip((5, 300), grupo[i:i + 2]):
                    d.texto(x, y, " ".join(t for t in item if t), 8)
                y += 12
            y += 12  # linha em branco entre vencimentos e descontos
        d.texto(10, y, f"TOTAL VENCIMENTOS {totais[0]} TOTAL DESCONTOS {totais[1]} {liquido} {totais[2]}", 8)
        y += 24

    cab()
    secao("VALORES DA FOLHA", FOLHA_V, FOLHA_D, ("10.600,00", "1.350,00", "9.250,00"), "TOTAL LIQUIDO")
    secao("VALORES DE RESCISAO", RESC_V, RESC_D, ("4.000,00", "200,00", "3.800,00"), "LIQUIDO RESCISAO")
    d.texto(200, y, "R E S U M O G E R A L", 8)
    y += 12
    d.texto(30, y, "____ I.N.S.S. " + "_" * 60, 8)
    y += 24
    d.texto(5, y, "VALOR I.N.S.S. DO MES A RECOLHER 1.100,00", 8)
    d.texto(340, y, "DEDUCOES(-) 0,00", 8)
    y += 12
    d.texto(5, y, "BASE I.N.S.S. 7,50 % 1.000,00", 8)
    d.texto(340, y, "%RAT: 2,00", 8)
    y += 12
    d.texto(5, y, "_" * 80, 8)
    y += 12
    d.texto(5, y, "TOTAL GERAL DE VENCIMENTOS 14.600,00", 8)
    d.texto(340, y, "TOTAL FUNCIONARIOS : 12", 8)
    return d.gerar()


def test_le_rubricas_totais_e_resumo_geral():
    r = folha_resumo.ler(pdfplumber.open(BytesIO(_pdf())))
    assert (r.empresa, r.cnpj, r.competencia, r.pagamento) == ("EMPRESA TESTE LTDA", "11.222.333/0001-81", "07/2026",
                                                               "06/08/2026")
    assert [(x.secao, x.tipo, x.codigo) for x in r.rubricas][:4] == [
        ("Folha", "Vencimento", 1, ), ("Folha", "Vencimento", 3), ("Folha", "Vencimento", 50), ("Folha", "Desconto", 70)]
    salario = r.rubricas[0]
    assert (salario.descricao, str(salario.referencia), str(salario.valor)) == ("SALARIO", "220.00", "10000.00")
    assert r.rubricas[2].referencia is None
    assert {s: str(t["Líquido"]) for s, t in r.totais.items()} == {"Folha": "9250.00", "Rescisão": "3800.00"}
    geral = {(g, rot): v for g, rot, v in r.geral}
    assert str(geral[("INSS", "VALOR I.N.S.S. DO MES A RECOLHER")]) == "1100.00"
    assert str(geral[("INSS", "BASE I.N.S.S. 7,50 %")]) == "1000.00" and str(geral[("INSS", "%RAT")]) == "2.00"
    assert geral[("Totais", "TOTAL FUNCIONARIOS")] == 12


def test_conversor_reconhece_e_organiza(client):
    r = client.post("/ferramentas/pdf-excel", data={"arquivo": (BytesIO(_pdf()), "RESUMO MES 07.2026.PDF"), "modo": "auto",
                                                    "numeros": "on"}, content_type="multipart/form-data")
    assert r.status_code == 200 and r.headers["X-Linhas"] == "9"
    wb = load_workbook(BytesIO(r.data))
    assert wb.sheetnames == ["Resumo", "Rubricas", "Por rubrica", "Encargos e totais"]
    res = wb["Resumo"]
    linhas = [[c.value for c in row] for row in res.iter_rows(min_row=5, max_row=6)]
    assert [l[0] for l in linhas] == ["Folha", "Rescisão"]
    assert linhas[0][4:7] == [10600, 1350, 9250] and "SUMIFS(Rubricas!$F$2:$F$10" in linhas[0][1]
    assert wb["Rubricas"].max_row == 10 and wb["Rubricas"]["B5"].value == "Desconto"


def test_varios_resumos_e_repetido(client):
    arquivos = [(BytesIO(_pdf()), "a.pdf"), (BytesIO(_pdf()), "a (copia).pdf"),
                (BytesIO(_pdf("OUTRA EMPRESA LTDA", "45.997.418/0001-53")), "b.pdf")]
    r = client.post("/ferramentas/pdf-excel", data={"arquivo": arquivos, "modo": "auto", "numeros": "on"},
                    content_type="multipart/form-data")
    wb = load_workbook(BytesIO(r.data))
    rub = wb["Rubricas"]
    assert [c.value for c in rub[1]][:3] == ["Empresa", "CNPJ", "Competência"]
    assert rub.max_row == 1 + 9 * 2  # o repetido conta uma vez só
    assert [c.value for c in wb["Por rubrica"][1]][3:] == ["11.222.333/0001-81 07/2026", "45.997.418/0001-53 07/2026",
                                                           "Total"]
