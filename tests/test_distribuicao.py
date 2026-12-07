from decimal import Decimal
from io import BytesIO

import pytest

from app.competencia import cpf_valido, fmt_documento, fmt_valor, parse_valor
from app.models import DistribuicaoLucro, Empresa, RegimeTributario, Socio, db

CPF1, CPF2 = "529.982.247-25", "111.444.777-35"
CNPJ_SOCIO = "11.444.777/0001-61"


def test_cpf_valido():
    assert cpf_valido(CPF1) and cpf_valido("11144477735")
    assert not cpf_valido("529.982.247-24") and not cpf_valido("111.111.111-11")


@pytest.mark.parametrize("texto,esperado", [
    ("1.234,56", Decimal("1234.56")), ("1234,5", Decimal("1234.50")), ("R$ 10", Decimal("10.00")),
    ("1234.56", Decimal("1234.56")), ("2.000", Decimal("2000.00")), ("1.500.000", Decimal("1500000.00")),
    ("1.5", Decimal("1.50")), ("", None), ("  ", None),
])
def test_parse_valor(texto, esperado):
    assert parse_valor(texto) == esperado


def test_parse_valor_invalido():
    with pytest.raises(ValueError):
        parse_valor("abc")


def test_formatacoes():
    assert fmt_valor(Decimal("1234567.5")) == "1.234.567,50"
    assert fmt_valor(None) == ""
    assert fmt_documento("52998224725") == "529.982.247-25"
    assert fmt_documento("11444777000161") == "11.444.777/0001-61"


@pytest.fixture
def empresas(app):
    with app.app_context():
        regime = RegimeTributario.query.filter_by(nome="Lucro Presumido").one()
        a = Empresa(codigo="29", razao_social="CHAVEIRO ITALIA LTDA", cnpj="11222333000181", regime=regime)
        b = Empresa(codigo="30", razao_social="CHAVEIRO ROMA LTDA", cnpj="45997418000153", regime=regime)
        db.session.add_all([a, b])
        db.session.commit()
        return a.id, b.id


def test_menu_e_selecao(client, empresas):
    a, _ = empresas
    # não fica mais no menu superior: é uma aba na tela da empresa, ao lado de Contábil
    assert "Distribuição de Lucros" not in client.get("/contabil/").get_data(as_text=True)
    html = client.get(f"/empresas/{a}").get_data(as_text=True)
    assert f'href="/distribuicao/{a}">Distribuição de Lucros</a>' in html
    html = client.get(f"/distribuicao/{a}").get_data(as_text=True)
    assert f'href="/empresas/{a}">Cadastro</a>' in html
    assert 'nav-link active" href="/distribuicao/' in html
    assert client.get("/distribuicao/").status_code == 200
    # código exato ou item escolhido da lista abre direto
    assert client.get("/distribuicao/?busca=29").headers["Location"].endswith(f"/distribuicao/{a}")
    assert client.get("/distribuicao/?busca=29 — CHAVEIRO ITALIA LTDA").headers["Location"].endswith(f"/distribuicao/{a}")
    assert client.get("/distribuicao/?busca=italia").headers["Location"].endswith(f"/distribuicao/{a}")
    # vários resultados: mostra a lista para escolher
    html = client.get("/distribuicao/?busca=chaveiro").get_data(as_text=True)
    assert "2 clientes encontrados" in html
    assert "Nenhum cliente encontrado" in client.get("/distribuicao/?busca=xyz", follow_redirects=True).get_data(as_text=True)


def test_socios_e_valores(client, app, empresas):
    a, _ = empresas
    url = f"/distribuicao/{a}"
    assert "CPF/CNPJ inválido" in client.post(f"{url}/socios", data={"nome": "Ana", "documento": "123"},
                                              follow_redirects=True).get_data(as_text=True)
    client.post(f"{url}/socios", data={"nome": "Ana  Souza", "documento": CPF1})
    client.post(f"{url}/socios", data={"nome": "Holding X", "documento": CNPJ_SOCIO})
    r = client.post(f"{url}/socios", data={"nome": "Outra", "documento": CPF1}, follow_redirects=True)
    assert "Já existe um sócio" in r.get_data(as_text=True)

    with app.app_context():
        ana = Socio.query.filter_by(nome="Ana Souza").one().id
        holding = Socio.query.filter_by(nome="Holding X").one().id

    r = client.post(f"{url}?ano=2026", data={f"v-{ana}-1": "1.000,00", f"v-{ana}-2": "500,5",
                                             f"v-{holding}-1": "2.000", f"v-{holding}-12": ""})
    assert r.status_code == 302
    html = client.get(f"{url}?ano=2026").get_data(as_text=True)
    assert "1.500,50" in html        # total da Ana
    assert "3.000,00" in html        # total de janeiro
    assert "3.500,50" in html        # total geral
    assert "529.982.247-25" in html and "11.444.777/0001-61" in html

    # outro ano começa vazio
    assert "3.500,50" not in client.get(f"{url}?ano=2025").get_data(as_text=True)

    # apagar um valor (campo vazio) e valor inválido não grava nada
    client.post(f"{url}?ano=2026", data={f"v-{ana}-2": ""})
    r = client.post(f"{url}?ano=2026", data={f"v-{ana}-3": "abc", f"v-{ana}-4": "10"})
    assert "não é um valor válido" in r.get_data(as_text=True)
    with app.app_context():
        valores = {(d.socio_id, d.mes): d.valor for d in DistribuicaoLucro.query}
        assert valores == {(ana, 1): Decimal("1000.00"), (holding, 1): Decimal("2000.00")}


def test_inativar_socio(client, app, empresas):
    a, b = empresas
    url = f"/distribuicao/{a}"
    client.post(f"{url}/socios", data={"nome": "Sem valores", "documento": CPF1})
    client.post(f"{url}/socios", data={"nome": "Com valores", "documento": CPF2})
    with app.app_context():
        sem = Socio.query.filter_by(nome="Sem valores").one().id
        com = Socio.query.filter_by(nome="Com valores").one().id
    client.post(f"{url}?ano=2026", data={f"v-{com}-5": "100"})
    client.post(f"/distribuicao/socios/{sem}/situacao?ano=2026")
    client.post(f"/distribuicao/socios/{com}/situacao?ano=2026")
    html = client.get(f"{url}?ano=2026").get_data(as_text=True)
    assert f'name="v-{sem}-1"' not in html   # inativo sem valores sai da grade
    assert f'name="v-{com}-1"' in html       # inativo com valores no ano continua aparecendo
    assert "Reativar" in html
    client.post(f"/distribuicao/socios/{sem}/situacao")
    with app.app_context():
        assert db.session.get(Socio, sem).ativo
    # valor de sócio de outra empresa é ignorado
    client.post(f"/distribuicao/{b}?ano=2026", data={f"v-{com}-6": "999"})
    with app.app_context():
        assert DistribuicaoLucro.query.count() == 1


def test_quotas_dos_socios(client, app, empresas):
    a, _ = empresas
    url = f"/distribuicao/{a}"
    client.post(f"{url}/socios", data={"nome": "Ana", "documento": CPF1, "percentual": "60"})
    r = client.post(f"{url}/socios", data={"nome": "Bruno", "documento": CPF2, "percentual": "150"},
                    follow_redirects=True)
    assert "entre 0 e 100" in r.get_data(as_text=True)
    client.post(f"{url}/socios", data={"nome": "Bruno", "documento": CPF2})
    with app.app_context():
        ana = Socio.query.filter_by(nome="Ana").one()
        assert ana.percentual == Decimal("60.00")
        ana_id, bruno_id = ana.id, Socio.query.filter_by(nome="Bruno").one().id

    # somando 90%: grava, mas avisa
    r = client.post(f"{url}/quotas", data={f"pct-{ana_id}": "60,00", f"pct-{bruno_id}": "30%"},
                    follow_redirects=True)
    html = r.get_data(as_text=True)
    assert "Quotas salvas" in html and "somam 90,00%" in html

    # somando 100%: sem aviso; valor aparece formatado na tabela
    r = client.post(f"{url}/quotas", data={f"pct-{ana_id}": "66,67", f"pct-{bruno_id}": "33,33"},
                    follow_redirects=True)
    html = r.get_data(as_text=True)
    assert "somam" not in html and 'value="66,67"' in html and "100,00" in html

    # inválido não grava nada
    r = client.post(f"{url}/quotas", data={f"pct-{ana_id}": "abc", f"pct-{bruno_id}": "10"},
                    follow_redirects=True)
    assert "não é um percentual" in r.get_data(as_text=True)
    with app.app_context():
        assert db.session.get(Socio, bruno_id).percentual == Decimal("33.33")

    # campo vazio limpa o percentual
    client.post(f"{url}/quotas", data={f"pct-{bruno_id}": ""})
    with app.app_context():
        assert db.session.get(Socio, bruno_id).percentual is None


def test_icone_distribuicao_na_lista_de_clientes(client, app, empresas):
    from app.routes import mes_de_referencia
    a, b = empresas
    client.post(f"/distribuicao/{a}/socios", data={"nome": "Ana", "documento": CPF1})
    with app.app_context():
        socio = Socio.query.filter_by(empresa_id=a).one().id
    ano, mes = mes_de_referencia()  # o verde/cinza vale para o ano do mês a preencher
    outro_mes = 1 if mes != 1 else 2
    client.post(f"/distribuicao/{a}?ano={ano}", data={f"v-{socio}-{outro_mes}": "1.500,00"})
    client.post(f"/distribuicao/{a}?ano={ano - 1}", data={f"v-{socio}-2": "999"})  # outro ano não conta
    html = client.get("/empresas").get_data(as_text=True)
    assert f'class="icone-dist ok" href="/distribuicao/{a}?ano={ano}"' in html
    assert f'href="/distribuicao/{b}?ano={ano}"' not in html  # sem distribuição: sem ícone
    assert f"Distribuição de lucros {ano}: R$ 1.500,00" in html
    # dados para o filtro pela cor
    assert 'id="f-dist"' in html
    assert html.count('data-dist="1"') == 1 and html.count('data-dist="0"') == 1


def test_exportar_excel(client, app, empresas):
    from io import BytesIO

    from openpyxl import load_workbook

    a, b = empresas
    client.post(f"/distribuicao/{a}/socios", data={"nome": "Ana Souza", "documento": CPF1})
    client.post(f"/distribuicao/{b}/socios", data={"nome": "Holding X", "documento": CNPJ_SOCIO})
    with app.app_context():
        ana = Socio.query.filter_by(nome="Ana Souza").one().id
        holding = Socio.query.filter_by(nome="Holding X").one().id
    client.post(f"/distribuicao/{a}?ano=2026", data={f"v-{ana}-1": "1.000,00", f"v-{ana}-3": "250,50"})
    client.post(f"/distribuicao/{b}?ano=2026", data={f"v-{holding}-2": "2.000"})

    assert "Exportar distribuição de lucros" in client.get("/empresas").get_data(as_text=True)
    tela = client.get("/distribuicao/exportar?ano=2026").get_data(as_text=True)
    assert "<strong>3</strong> lançamentos" in tela and "3.250,50" in tela

    r = client.get("/distribuicao/exportar?ano=2026&baixar=1")
    assert r.status_code == 200 and "distribuicao_lucros_2026.xlsx" in r.headers["Content-Disposition"]
    ws = load_workbook(BytesIO(r.data)).active
    linhas = list(ws.iter_rows(values_only=True))
    assert linhas[0] == ("CODIGO", "RAZÃO SOCIAL", "CNPJ", "Nome do sócio", "Sócio CPF/CNPJ",
                         "Distribuição", "REF.")
    assert linhas[1] == (29, "CHAVEIRO ITALIA LTDA", "11.222.333/0001-81", "Ana Souza", CPF1, 1000, "01/2026")
    assert linhas[2][5] == 250.5 and linhas[2][6] == "03/2026"
    assert linhas[3] == (30, "CHAVEIRO ROMA LTDA", "45.997.418/0001-53", "Holding X", CNPJ_SOCIO, 2000, "02/2026")

    # período e cliente
    r = client.get(f"/distribuicao/exportar?ano=2026&de=2&ate=3&empresa={a}&baixar=1")
    linhas = list(load_workbook(BytesIO(r.data)).active.iter_rows(values_only=True))
    assert [l[6] for l in linhas[1:]] == ["03/2026"]
    # sem lançamentos: volta à tela com aviso
    r = client.get("/distribuicao/exportar?ano=2025&baixar=1", follow_redirects=True)
    assert "Nenhuma distribuição lançada" in r.get_data(as_text=True)


def test_exportar_pdf_da_grade(client, app, empresas):
    from decimal import Decimal as D

    import pdfplumber

    from app.models import DistribuicaoLucro, Socio
    a, b = empresas
    assert client.get(f"/distribuicao/{a}/pdf?ano=2026").status_code == 302  # sem sócios
    with app.app_context():
        s1 = Socio(empresa_id=a, nome="MARIA DE TESTE ALBUQUERQUE DA SILVA", documento="52998224725")
        s2 = Socio(empresa_id=a, nome="JOAO TESTE", documento="11144477735")
        db.session.add_all([s1, s2])
        db.session.flush()
        db.session.add_all([DistribuicaoLucro(socio_id=s1.id, ano=2026, mes=1, valor=D("50000")),
                            DistribuicaoLucro(socio_id=s1.id, ano=2026, mes=5, valor=D("20000")),
                            DistribuicaoLucro(socio_id=s2.id, ano=2026, mes=1, valor=D("17567.12"))])
        db.session.commit()
    assert f'href="/distribuicao/{a}/pdf?ano=2026">Exportar PDF</a>' in client.get(
        f"/distribuicao/{a}?ano=2026").get_data(as_text=True)
    r = client.get(f"/distribuicao/{a}/pdf?ano=2026")
    assert r.mimetype == "application/pdf" and "distribuicao_lucros_2026_29.pdf" in r.headers["Content-Disposition"]
    texto = pdfplumber.open(BytesIO(r.data)).pages[0].extract_text()
    for trecho in ("Lucros distribuídos (R$)", "2026", "Sócio Jan Fev Mar Abr Mai Jun Jul Ago Set Out Nov Dez Total",
                   "529.982.247-25", "70.000,00", "17.567,12", "87.567,12", "67.567,12", "20.000,00"):
        assert trecho in texto, trecho


def test_mes_de_referencia():
    from datetime import date

    from app.routes import mes_de_referencia
    assert mes_de_referencia(date(2026, 12, 7)) == (2026, 11)
    assert mes_de_referencia(date(2027, 1, 5)) == (2026, 12)  # em janeiro, preenche dezembro do ano anterior


def test_icone_azul_quando_o_mes_a_preencher_foi_preenchido(client, app, empresas):
    import re

    from app.routes import mes_de_referencia
    a, b = empresas
    ano, mes = mes_de_referencia()
    outro_mes = 1 if mes != 1 else 2
    client.post(f"/distribuicao/{a}/socios", data={"nome": "Ana", "documento": CPF1})
    client.post(f"/distribuicao/{b}/socios", data={"nome": "Bia", "documento": CPF2})
    with app.app_context():
        ana = Socio.query.filter_by(nome="Ana").one().id
        bia = Socio.query.filter_by(nome="Bia").one().id

    def icones():
        html = client.get("/empresas").get_data(as_text=True)
        linhas = {eid: re.search(rf'data-id="{eid}".*?</tr>', html, re.S)[0] for eid in (a, b)}
        return {eid: (re.search(r'icone-dist (\w+)', l) or [None, "vazio"])[1] for eid, l in linhas.items()}

    assert icones() == {a: "vazio", b: "vazio"}  # sem distribuição: sem ícone (só o espaço)
    client.post(f"/distribuicao/{a}?ano={ano}", data={f"v-{ana}-{outro_mes}": "1.000,00"})
    assert icones() == {a: "ok", b: "vazio"}  # verde: tem distribuição, mas o mês a preencher não
    # mês a preencher com valor -> azul; com 0 (sem distribuição, mas preenchido) -> azul também
    client.post(f"/distribuicao/{a}?ano={ano}", data={f"v-{ana}-{mes}": "500,00"})
    client.post(f"/distribuicao/{b}?ano={ano}", data={f"v-{bia}-{mes}": "0"})
    assert icones() == {a: "mes", b: "mes"}
    with app.app_context():
        assert DistribuicaoLucro.query.filter_by(socio_id=bia, mes=mes).one().valor == 0  # o 0 fica gravado
    assert "0,00" in client.get(f"/distribuicao/{b}?ano={ano}").get_data(as_text=True)
    # filtro pela cor
    html = client.get("/empresas").get_data(as_text=True)
    assert 'value="m">🔵' in html and 'data-dist="m"' in html
    # apagar (campo vazio) volta a ficar pendente
    client.post(f"/distribuicao/{b}?ano={ano}", data={f"v-{bia}-{mes}": ""})
    assert icones()[b] == "vazio"
