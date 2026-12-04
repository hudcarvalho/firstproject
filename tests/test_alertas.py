"""Alertas pessoais: só quem criou vê, a partir da data escolhida, até concluir."""
from datetime import date, timedelta

from app.models import Alerta, Empresa, RegimeTributario, db
from tests.conftest import criar_usuario, entrar


def test_criar_ver_concluir_e_privacidade(client, app):
    hoje = date.today()
    with app.app_context():
        e = Empresa(codigo="29", razao_social="CHAVEIRO ITALIA LTDA", cnpj="11222333000181",
                    regime=RegimeTributario.query.first())
        db.session.add(e)
        db.session.commit()
        eid = e.id
    assert "🔔 Alertas" in client.get("/empresas").get_data(as_text=True)
    client.post("/alertas/", data={"texto": "Cobrar extrato de outubro", "data": hoje.isoformat(),
                                   "empresa": "29 — CHAVEIRO ITALIA LTDA"})
    client.post("/alertas/", data={"texto": "Revisar balancete", "data": (hoje + timedelta(days=5)).isoformat()})
    with app.app_context():
        alertas = {a.texto: a for a in Alerta.query}
        assert alertas["Cobrar extrato de outubro"].empresa_id == eid
        futuro_id = alertas["Revisar balancete"].id
        hoje_id = alertas["Cobrar extrato de outubro"].id
    # aviso no topo só com o de hoje (o futuro ainda não)
    html = client.get("/empresas").get_data(as_text=True)
    assert 'id="meus-alertas"' in html and "Cobrar extrato de outubro" in html and "Revisar balancete" not in html
    assert "Cobrar extrato de outubro" in client.get(f"/empresas/{eid}").get_data(as_text=True)
    # outra pessoa não vê nem mexe
    criar_usuario(app, "outro@x.com", admin=True)
    c = app.test_client()
    entrar(c, "outro@x.com")
    assert "Cobrar extrato" not in c.get("/empresas").get_data(as_text=True)
    assert "Cobrar extrato" not in c.get("/alertas/").get_data(as_text=True)
    assert c.post(f"/alertas/{hoje_id}/concluir").status_code == 404
    # concluir tira do aviso; adiar muda a data
    client.post(f"/alertas/{hoje_id}/concluir")
    assert 'id="meus-alertas"' not in client.get("/empresas").get_data(as_text=True)
    client.post(f"/alertas/{futuro_id}/adiar", data={"data": hoje.isoformat()})
    assert "Revisar balancete" in client.get("/empresas").get_data(as_text=True)
    client.post(f"/alertas/{futuro_id}/excluir")
    client.post(f"/alertas/{hoje_id}/reabrir")
    with app.app_context():
        assert Alerta.query.count() == 1 and Alerta.query.one().concluido_em is None


def test_validacao(client, app):
    r = client.post("/alertas/", data={"texto": "", "data": ""}, follow_redirects=True)
    assert "Escreva o alerta e escolha a data" in r.get_data(as_text=True)
    r = client.post("/alertas/", data={"texto": "X", "data": date.today().isoformat(), "empresa": "Inexistente"},
                    follow_redirects=True)
    assert "não encontrada" in r.get_data(as_text=True)
    with app.app_context():
        assert Alerta.query.count() == 0


def test_alerta_com_horario(client, app):
    from datetime import datetime, time

    import pytest
    agora = datetime.now()
    if agora.time() >= time(23, 58):
        pytest.skip("perto da meia-noite não há horário 'mais tarde hoje'")
    hoje = date.today().isoformat()
    r = client.post("/alertas/", data={"texto": "Ligar para o cliente", "data": hoje, "hora": "23:59"},
                    follow_redirects=True)
    assert "às 23:59" in r.get_data(as_text=True)
    client.post("/alertas/", data={"texto": "Conferir folha", "data": hoje, "hora": "00:00"})
    with app.app_context():
        alertas = {a.texto: a for a in Alerta.query}
        assert alertas["Ligar para o cliente"].hora == time(23, 59)
        tarde_id = alertas["Ligar para o cliente"].id
    html = client.get("/empresas").get_data(as_text=True)
    # o de 00:00 já venceu e aparece no topo; o de 23:59 ainda não, mas a página está programada p/ avisar
    topo = html.split('id="meus-alertas"')[1].split("</ul>")[0]
    assert "Conferir folha" in topo and "Ligar para o cliente" not in topo
    assert 'id="alertas-na-hora"' in html and '"hora": "23:59"' in html
    # adiar com horário para mais cedo faz aparecer
    client.post(f"/alertas/{tarde_id}/adiar", data={"data": hoje, "hora": "00:01"})
    with app.app_context():
        assert db.session.get(Alerta, tarde_id).hora == time(0, 1)
    topo = client.get("/empresas").get_data(as_text=True).split('id="meus-alertas"')[1].split("</ul>")[0]
    assert "Ligar para o cliente" in topo
    # adiar sem horário apaga o horário
    client.post(f"/alertas/{tarde_id}/adiar", data={"data": hoje, "hora": ""})
    with app.app_context():
        assert db.session.get(Alerta, tarde_id).hora is None


def test_compartilhar_com_quem_eu_escolher(client, app):
    from app.models import AlertaCompartilhamento, Usuario
    hoje = date.today().isoformat()
    criar_usuario(app, "ana@x.com", admin=False, nome="Ana")
    criar_usuario(app, "bia@x.com", admin=False, nome="Bia")
    with app.app_context():
        ana = Usuario.query.filter_by(email="ana@x.com").one().id
    html = client.get("/alertas/").get_data(as_text=True)
    assert "Compartilhar com" in html and "Ana" in html and "Bia" in html
    r = client.post("/alertas/", data={"texto": "Verificar conta 37", "data": hoje, "compartilhar": [str(ana)]},
                    follow_redirects=True)
    assert "compartilhado com Ana" in r.get_data(as_text=True)
    with app.app_context():
        aid = Alerta.query.one().id
    c_ana, c_bia = app.test_client(), app.test_client()
    entrar(c_ana, "ana@x.com")
    entrar(c_bia, "bia@x.com")
    topo = c_ana.get("/empresas").get_data(as_text=True)
    assert 'id="meus-alertas"' in topo and "Verificar conta 37" in topo and "(de " in topo
    assert "Verificar conta 37" not in c_bia.get("/empresas").get_data(as_text=True)  # não foi compartilhado
    assert "Verificar conta 37" not in c_bia.get("/alertas/").get_data(as_text=True)
    # quem recebe conclui só para si; não adia, não exclui, não muda o compartilhamento
    assert c_ana.post(f"/alertas/{aid}/adiar", data={"data": hoje}).status_code == 404
    assert c_ana.post(f"/alertas/{aid}/excluir").status_code == 404
    assert c_ana.post(f"/alertas/{aid}/compartilhar").status_code == 404
    assert c_bia.post(f"/alertas/{aid}/concluir").status_code == 404
    c_ana.post(f"/alertas/{aid}/concluir")
    assert 'id="meus-alertas"' not in c_ana.get("/empresas").get_data(as_text=True)
    assert "Verificar conta 37" in client.get("/empresas").get_data(as_text=True)  # o autor ainda não concluiu
    assert "compartilhado com" in client.get("/alertas/").get_data(as_text=True)
    # adiar volta a avisar quem recebeu; o autor pode trocar as pessoas
    client.post(f"/alertas/{aid}/adiar", data={"data": hoje})
    assert "Verificar conta 37" in c_ana.get("/empresas").get_data(as_text=True)
    with app.app_context():
        bia = Usuario.query.filter_by(email="bia@x.com").one().id
    client.post(f"/alertas/{aid}/compartilhar", data={"compartilhar": [str(bia)]})
    assert "Verificar conta 37" not in c_ana.get("/alertas/").get_data(as_text=True)
    assert "Verificar conta 37" in c_bia.get("/alertas/").get_data(as_text=True)
    client.post(f"/alertas/{aid}/excluir")
    with app.app_context():
        assert AlertaCompartilhamento.query.count() == 0
