import io

import openpyxl
import pytest

from app.importacao import interpretar_regime, interpretar_responsavel
from app.models import Empresa, Modulo, RegimeTributario, Responsavel, db
from tests.conftest import criar_usuario, entrar

# CNPJs válidos fictícios
C1, C2, C3, C4 = "11.222.333/0001-81", "11.444.777/0001-61", "45.997.418/0001-53", "19.131.243/0001-97"


@pytest.mark.parametrize("texto,esperado", [
    ("SIMPLES", "Simples Nacional"),
    ("PRESUMIDO", "Lucro Presumido"),
    ("REAL", "Lucro Real"),
    ("REAL TRIMESTRAL", "Lucro Real Trimestral"),
    ("SIMPLES/ PRESUMIDO EM 2026", "Lucro Presumido"),
    ("PRESUMIDO/ SIMPLES EM 2026", "Simples Nacional"),
    ("REAL/ SIMPLES EM 2026", "Simples Nacional"),
    ("SIMPLES ATÉ 30/06/2025/ PRESUMIDO", "Lucro Presumido"),
    ("SIMPLES/ PRESUMIDO A PARTIR DE 04/2025", "Lucro Presumido"),
    ("SEM FINS", "Imune/Isenta"),
    ("MEI", "MEI"),
    ("Normal", None),
    ("♦", None),
    ("", None),
])
def test_interpretar_regime(texto, esperado):
    assert interpretar_regime(texto) == esperado


def test_interpretar_responsavel():
    assert interpretar_responsavel("DIRCEU") == ("Dirceu", None)
    assert interpretar_responsavel("ELIS / MILEIDE") == ("Elis", "ELIS / MILEIDE")
    assert interpretar_responsavel("") == (None, None)


def _xlsx(linhas):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Clientes"
    ws.append(["Código", "Nome", "CNPJ", "obrigatoriedade", "Regime", "Responsável", "Observações"])
    for linha in linhas:
        ws.append(linha)
    wb.create_sheet("Vazia")
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


LINHAS = [
    [29, "EMPRESA ALFA LTDA", C1, 43466, "SIMPLES/ PRESUMIDO EM 2026", "ELLEN", ""],
    [46, "Empresa Beta Ltda", C2, 43466, "Normal", "DIRCEU", "TEM ECD EM 2024"],
    [48, "EMPRESA GAMA  LTDA", C3, "", "REAL TRIMESTRAL", "ELIS / MILEIDE", ""],
    [50, "EMPRESA DELTA", "12.820.022/0001-68", "", "SIMPLES", "DIRCEU", ""],  # CNPJ inválido
    [51, "EMPRESA SEM CNPJ", "♣", "", "SIMPLES", "DIRCEU", ""],
    [52, "EMPRESA REPETIDA", C1, "", "SIMPLES", "", ""],
    [53, "EMPRESA SEM FINS", C4, "", "SEM FINS", "", ""],
]


def _enviar(client, buf, nome="clientes.xlsx"):
    r = client.post("/importar", data={"arquivo": (buf, nome)}, content_type="multipart/form-data")
    assert r.status_code == 302, r.get_data(as_text=True)
    return r.headers["Location"]


def test_importacao_completa(client, app):
    url_previa = _enviar(client, _xlsx(LINHAS))
    html = client.get(url_previa).get_data(as_text=True)
    assert "Conferir importação" in html
    assert "CNPJ inválido" in html and "CNPJ em branco" in html and "CNPJ repetido" in html
    with app.app_context():
        assert Empresa.query.count() == 0  # a prévia não grava nada

    token = url_previa.rstrip("/").split("/")[-1]
    r = client.post(f"/importar/{token}/confirmar", data={"aba": "Clientes"}, follow_redirects=True)
    assert "4 empresa(s) cadastrada(s)" in r.get_data(as_text=True)

    with app.app_context():
        contabil = Modulo.query.filter_by(codigo="contabil").one()
        por_cnpj = {e.cnpj: e for e in Empresa.query}
        alfa, beta, gama, sem_fins = (por_cnpj[c.replace(".", "").replace("/", "").replace("-", "")]
                                      for c in (C1, C2, C3, C4))
        assert alfa.codigo == "29" and alfa.regime.nome == "Lucro Presumido"
        assert alfa.observacoes is None  # a importação não escreve em Observações
        assert alfa.controle(contabil).responsavel.nome == "Ellen"
        assert beta.regime is None  # tributação não identificada fica em branco
        assert beta.observacoes is None
        assert gama.razao_social == "EMPRESA GAMA LTDA"
        assert gama.regime.nome == "Lucro Real Trimestral"
        assert gama.controle(contabil).responsavel.nome == "Elis"
        assert gama.observacoes is None
        assert sem_fins.regime.nome == "Imune/Isenta" and sem_fins.controle(contabil) is None
        # Real Trimestral herda as obrigações do Lucro Real
        real = RegimeTributario.query.filter_by(nome="Lucro Real").one()
        trimestral = RegimeTributario.query.filter_by(nome="Lucro Real Trimestral").one()
        assert {o.id for o in trimestral.obrigacoes} == {o.id for o in real.obrigacoes}
        assert sorted(r.nome for r in Responsavel.query) == ["Dirceu", "Elis", "Ellen"]

    # arquivo temporário apagado; reimportar não duplica
    assert client.get(url_previa).status_code == 302
    url2 = _enviar(client, _xlsx(LINHAS))
    token2 = url2.rstrip("/").split("/")[-1]
    client.post(f"/importar/{token2}/confirmar", data={"aba": "Clientes"})
    with app.app_context():
        assert Empresa.query.count() == 4
        assert Responsavel.query.count() == 3


def test_reimportacao_atualiza_quando_pedido(client, app):
    token = _enviar(client, _xlsx([[1, "NOME ANTIGO", C1, "", "SIMPLES", "ANA", ""]])).split("/")[-1]
    client.post(f"/importar/{token}/confirmar", data={})
    token = _enviar(client, _xlsx([[1, "NOME NOVO", C1, "", "PRESUMIDO", "ANA", ""]])).split("/")[-1]
    client.post(f"/importar/{token}/confirmar", data={"atualizar": "on"})
    with app.app_context():
        e = Empresa.query.one()
        assert e.razao_social == "NOME NOVO" and e.regime.nome == "Lucro Presumido"


def test_importacao_csv(client, app):
    csv = f"Código;Razão social;CNPJ;Regime\n7;EMPRESA CSV;{C2};PRESUMIDO\n".encode("cp1252")
    token = _enviar(client, io.BytesIO(csv), "clientes.csv").split("/")[-1]
    client.post(f"/importar/{token}/confirmar", data={})
    with app.app_context():
        assert Empresa.query.one().regime.nome == "Lucro Presumido"


def test_arquivo_invalido(client):
    r = client.post("/importar", data={"arquivo": (io.BytesIO(b"x"), "a.pdf")},
                    content_type="multipart/form-data")
    assert "Envie uma planilha" in r.get_data(as_text=True)
    r = client.post("/importar", data={"arquivo": (io.BytesIO(b"lixo"), "a.xlsx")},
                    content_type="multipart/form-data", follow_redirects=True)
    assert "Não foi possível ler a planilha" in r.get_data(as_text=True)
    assert client.get("/importar/../../etc/passwd").status_code == 404
    assert client.get("/importar/abc.xlsx").status_code == 404


def test_importacao_so_admin(anonimo, app):
    criar_usuario(app, "ana@x.com", admin=False)
    entrar(anonimo, "ana@x.com")
    assert anonimo.get("/importar").status_code == 403


def _xlsx_grupos(linhas):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "PLANILHA NOVA"
    ws.append(["Código", "RAZÃO SOCIAL", "CNPJ", "TRIBUTAÇÃO", "RESPONSÁVEL", "GRUPO ECONÔMICO"])
    for linha in linhas:
        ws.append(linha)
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


def test_importacao_grupo_economico(client, app):
    from app.models import GrupoEconomico
    # situação inicial: duas empresas já cadastradas (uma já com grupo "Grupo Antigo")
    token = _enviar(client, _xlsx([[1, "ALFA LTDA", C1, "", "SIMPLES", "ANA", ""],
                                   [2, "BETA LTDA", C2, "", "PRESUMIDO", "ANA", ""]])).split("/")[-1]
    client.post(f"/importar/{token}/confirmar", data={})
    with app.app_context():
        beta = Empresa.query.filter_by(cnpj="11444777000161").one()
        beta.grupo = GrupoEconomico.obter("Grupo Antigo")
        db.session.commit()

    # nova planilha: tributação/responsável diferentes, grupos e um responsável "NOVO"
    planilha = _xlsx_grupos([
        [1, "ALFA LTDA", C1, "REAL", "BRUNO", "TBB"],
        [2, "BETA LTDA", C2, "REAL", "BRUNO", "tbb"],        # mesmo grupo, outra grafia
        [3, "GAMA LTDA", C3, "SIMPLES", "NOVO", "MAGMA"],     # empresa nova, sem responsável
        [4, "DELTA", C4, "SIMPLES", "ELLEN", ""],
    ])
    url = _enviar(client, planilha)
    html = client.get(url).get_data(as_text=True)
    assert "Grupos econômicos" in html and 'value="grupo" id="ex-grupo" checked' in html
    assert "2 empresa(s) terão o grupo definido ou alterado" in html
    assert "Responsável “NOVO” → sem responsável" in html

    client.post(f"/importar/{url.split('/')[-1]}/confirmar", data={"existentes": "grupo"})
    with app.app_context():
        contabil = Modulo.query.filter_by(codigo="contabil").one()
        e = {x.razao_social: x for x in Empresa.query}
        # existentes: só o grupo mudou (tributação e responsável preservados)
        assert e["ALFA LTDA"].grupo.nome == "TBB" and e["BETA LTDA"].grupo.nome == "TBB"
        assert e["ALFA LTDA"].regime.nome == "Simples Nacional"
        assert e["ALFA LTDA"].controle(contabil).responsavel.nome == "Ana"
        # novas: criadas com grupo; "NOVO" não vira responsável
        assert e["GAMA LTDA"].grupo.nome == "MAGMA" and e["GAMA LTDA"].controle(contabil) is None
        assert e["GAMA LTDA"].observacoes is None
        assert e["DELTA"].grupo is None
        assert sorted(g.nome for g in GrupoEconomico.query) == ["MAGMA", "TBB"]  # "Grupo Antigo" ficou vazio
        assert Responsavel.query.filter_by(nome="Novo").count() == 0


def test_importacao_modo_manter(client, app):
    token = _enviar(client, _xlsx([[1, "ALFA", C1, "", "SIMPLES", "", ""]])).split("/")[-1]
    client.post(f"/importar/{token}/confirmar", data={})
    token = _enviar(client, _xlsx_grupos([[1, "ALFA", C1, "REAL", "", "TBB"]])).split("/")[-1]
    client.post(f"/importar/{token}/confirmar", data={"existentes": "ignorar"})
    with app.app_context():
        assert Empresa.query.one().grupo is None


def test_importacao_sem_cadastrar_novas(client, app):
    token = _enviar(client, _xlsx([[1, "ALFA", C1, "", "SIMPLES", "", ""]])).split("/")[-1]
    client.post(f"/importar/{token}/confirmar", data={})
    token = _enviar(client, _xlsx_grupos([[1, "ALFA", C1, "SIMPLES", "", "TBB"],
                                          [2, "NOVA", C2, "SIMPLES", "", "TBB"]])).split("/")[-1]
    r = client.post(f"/importar/{token}/confirmar", data={"existentes": "grupo", "pular_novas": "on"},
                    follow_redirects=True)
    assert "1 nova(s) não cadastrada(s)" in r.get_data(as_text=True)
    with app.app_context():
        assert Empresa.query.count() == 1 and Empresa.query.one().grupo.nome == "TBB"


def test_migracao_apaga_notas_da_importacao():
    import importlib.util
    from pathlib import Path
    caminho = Path(__file__).parents[1] / "migrations" / "versions" / "0014_limpa_notas_importacao.py"
    spec = importlib.util.spec_from_file_location("m0014", caminho)
    mig = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mig)
    assert mig.limpar("Responsável na planilha: NOVO") is None
    assert mig.limpar("TEM ECD EM 2024\nRegime na planilha: Normal\nResponsável na planilha: ELIS / MILEIDE") \
        == "TEM ECD EM 2024"
    assert mig.limpar("Cliente envia extrato por e-mail") == "Cliente envia extrato por e-mail"


def test_clientes_que_nao_estao_na_planilha(client, app):
    # sistema com 3 clientes ativos e 1 inativo
    token = _enviar(client, _xlsx([[1, "ALFA", C1, "", "SIMPLES", "", ""], [2, "BETA", C2, "", "SIMPLES", "", ""],
                                   [3, "GAMA", C3, "", "SIMPLES", "", ""], [4, "DELTA", C4, "", "SIMPLES", "", ""]]))
    client.post(f"/importar/{token.split('/')[-1]}/confirmar", data={})
    with app.app_context():
        Empresa.query.filter_by(razao_social="DELTA").one().ativo = False
        db.session.commit()
        ids = {e.razao_social: e.id for e in Empresa.query}
    # nova planilha só com ALFA
    url = _enviar(client, _xlsx([[1, "ALFA", C1, "", "SIMPLES", "", ""]]))
    html = client.get(url).get_data(as_text=True)
    assert "Clientes do sistema que não estão na planilha (2)" in html  # BETA e GAMA (DELTA já inativa)
    assert "Manter todos ativos" in html and "Inativar os marcados abaixo" in html
    # manter (padrão): nada muda, mesmo se vierem itens marcados
    r = client.post(f"/importar/{url.split('/')[-1]}/confirmar", data={"inativar": [ids["BETA"]]},
                    follow_redirects=True)
    assert "2 que não estavam na planilha mantida(s) ativa(s)" in r.get_data(as_text=True)
    with app.app_context():
        assert Empresa.query.filter_by(ativo=True).count() == 3
    # inativar só a BETA (e um id que não é da lista é ignorado)
    url = _enviar(client, _xlsx([[1, "ALFA", C1, "", "SIMPLES", "", ""]]))
    r = client.post(f"/importar/{url.split('/')[-1]}/confirmar",
                    data={"ausentes_modo": "inativar", "inativar": [ids["BETA"], ids["ALFA"]]}, follow_redirects=True)
    assert "1 que não estavam na planilha inativada(s)" in r.get_data(as_text=True)
    with app.app_context():
        ativo = {e.razao_social: e.ativo for e in Empresa.query}
        assert ativo == {"ALFA": True, "BETA": False, "GAMA": True, "DELTA": False}


def test_exportar_trocar_responsavel_e_importar_de_volta(client, app):
    """A planilha de "Exportar Excel" (coluna "Resp. Contábil") volta pela importação e troca o responsável."""
    from app.models import Modulo
    token = _enviar(client, _xlsx([[1, "EMPRESA UM LTDA", C1, "", "PRESUMIDO", "NOVO", ""]])).split("/")[-1]
    client.post(f"/importar/{token}/confirmar", data={})
    with app.app_context():
        eid = Empresa.query.one().id
    r = client.post("/empresas/exportar", data={"ids": str(eid)})
    wb = openpyxl.load_workbook(io.BytesIO(r.data))
    ws = wb.active
    cab = [c.value for c in ws[1]]
    assert "Resp. Contábil" in cab
    ws.cell(2, cab.index("Resp. Contábil") + 1, "Dirceu")
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    token = _enviar(client, buf).split("/")[-1]
    client.post(f"/importar/{token}/confirmar", data={"existentes": "tudo"})
    with app.app_context():
        e = db.session.get(Empresa, eid)
        contabil = Modulo.query.filter_by(codigo="contabil").one()
        assert e.controle(contabil).responsavel.nome.lower() == "dirceu"
        assert e.regime.nome == "Lucro Presumido" and e.razao_social == "EMPRESA UM LTDA"  # o resto não muda
