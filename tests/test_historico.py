"""Histórico de alterações: grava quem fez o quê; só o dono do sistema vê, e os outros nem sabem."""
from app.models import RegistroAlteracao, Usuario, db
from tests.conftest import criar_usuario, entrar
from tests.test_fluxo import CNPJ, _cadastrar, _regime


def _dono(app, email="admin@escritorio.com"):
    r = app.test_cli_runner().invoke(args=["definir-dono", email])
    assert "agora é o dono do sistema" in r.output


def test_registra_quem_alterou_o_que(client, app):
    eid = _cadastrar(client, app)
    with app.app_context():
        rid = _regime("Lucro Presumido").id
    client.post(f"/empresas/{eid}/editar", data={"razao_social": "ACME Ltda", "cnpj": CNPJ, "regime_id": rid,
                                                "ativo": "on", "concluido_contabil": "2026-09",
                                                "observacoes": "Nova observação"})
    with app.app_context():
        regs = RegistroAlteracao.query.order_by(RegistroAlteracao.id).all()
        criou = [r for r in regs if r.acao == "criou" and r.tipo == "Cadastro da empresa"]
        assert criou and criou[0].usuario_nome == "Admin" and criou[0].empresa_nome == "ACME Ltda"
        alterou = [r for r in regs if r.acao == "alterou"]
        texto = "\n".join(r.detalhes for r in alterou)
        assert "Escriturada/concluída até: 06/2026 → 09/2026" in texto
        assert "Observações: — → Nova observação" in texto
        assert all(r.empresa_id == eid for r in alterou)


def test_so_o_dono_ve_e_ninguem_sabe_que_ele_existe(client, app):
    criar_usuario(app, "outro@escritorio.com", admin=True, nome="Outro admin")
    _dono(app)
    # dono vê o histórico (inclusive as entradas no sistema)
    assert "Histórico de alterações" in client.get("/empresas").get_data(as_text=True)
    outro = app.test_client()
    entrar(outro, "outro@escritorio.com")
    html = client.get("/historico/").get_data(as_text=True)
    assert "Outro admin" in html and "entrou" in html
    assert client.get("/historico/?formato=xlsx").mimetype.endswith("spreadsheetml.sheet")
    # outro administrador: sem link, 404 na tela e nada na lista de usuários
    assert "Histórico de alterações" not in outro.get("/empresas").get_data(as_text=True)
    assert outro.get("/historico/").status_code == 404
    lista = outro.get("/usuarios").get_data(as_text=True).lower()
    assert "dono" not in lista and "histórico" not in lista
    # e não consegue mexer no usuário do dono
    with app.app_context():
        dono_id = Usuario.query.filter_by(dono=True).one().id
    form = outro.get(f"/usuarios/{dono_id}/editar").get_data(as_text=True)
    assert 'name="senha"' not in form and "<fieldset disabled>" in form and ">Salvar</button>" not in form
    # o próprio dono continua podendo trocar a senha no cadastro dele
    assert 'name="senha"' in client.get(f"/usuarios/{dono_id}/editar").get_data(as_text=True)
    outro.post(f"/usuarios/{dono_id}/editar", data={"nome": "Admin", "email": "admin@escritorio.com",
                                                   "ativo": "on", "senha": "outrasenha123",
                                                   "confirmacao": "outrasenha123"})
    with app.app_context():
        u = db.session.get(Usuario, dono_id)
        assert u.admin and u.ativo and u.confere_senha("senha-segura-123")


def test_usuario_comum_nao_ve_historico(client, app):
    criar_usuario(app, "comum@escritorio.com", admin=False)
    c = app.test_client()
    entrar(c, "comum@escritorio.com")
    assert c.get("/historico/").status_code == 404


def test_horario_de_brasilia(client, app):
    import os
    import time
    from datetime import datetime, timedelta, timezone
    assert os.environ.get("TZ") == "America/Sao_Paulo"
    agora_brasilia = datetime.now(timezone.utc) - timedelta(hours=3)  # Brasília não tem horário de verão
    assert abs((datetime.now() - agora_brasilia.replace(tzinfo=None)).total_seconds()) < 120
    assert time.strftime("%z") == "-0300"


def test_registra_uso_do_sistema(client, app):
    from io import BytesIO

    from app import auditoria
    from tests.test_transferencia_saldos import CLIENTES, _pdf
    auditoria._ultimas_visualizacoes.clear()
    eid = _cadastrar(client, app)
    client.get(f"/empresas/{eid}")
    client.get(f"/empresas/{eid}")  # de novo em seguida: não repete o registro
    client.post("/ferramentas/transferencia-saldos",
                data={"arquivo": (BytesIO(_pdf(CLIENTES)), "saldos.pdf"), "codigo": "1006"},
                content_type="multipart/form-data")
    client.post("/ferramentas/transferencia-saldos",
                data={"arquivo": (BytesIO(b"x"), "errado.pdf"), "codigo": "1006"}, content_type="multipart/form-data")
    assert "attachment" in client.post("/empresas/exportar").headers.get("Content-Disposition", "")
    with app.app_context():
        regs = RegistroAlteracao.query.order_by(RegistroAlteracao.id).all()
        vis = [r for r in regs if r.acao == "visualizou" and r.empresa_id == eid]
        assert len(vis) == 1 and vis[0].tipo == "ACME Ltda" and vis[0].usuario_nome == "Admin"
        assert [r.tipo for r in regs if r.acao == "exportou"] == ["Arquivo baixado"]
        usou = [r for r in regs if r.acao == "usou"]
        assert [r.tipo for r in usou] == ["Transferir saldos de participantes"] * 2
        assert usou[0].detalhes == "Arquivo enviado: saldos.pdf\nGerou: saldos_transferencia.txt"
        assert usou[1].detalhes.startswith("Arquivo enviado: errado.pdf\nSem arquivo gerado — O arquivo escolhido não é um PDF")
    # o histórico filtra pelas novas ações
    _dono(app)
    html = client.get("/historico/?acao=usou").get_data(as_text=True)
    assert "Transferir saldos de participantes" in html and "Gerou: saldos_transferencia.txt" in html
    assert "visualizou" not in html.split("<tbody>")[1]


def test_resumo_de_uso(client, app):
    from io import BytesIO

    from app import auditoria
    from tests.test_transferencia_saldos import CLIENTES, _pdf
    auditoria._ultimas_visualizacoes.clear()
    criar_usuario(app, "ellen@escritorio.com", admin=False, nome="Ellen")
    ellen = app.test_client()
    entrar(ellen, "ellen@escritorio.com")
    ellen.get("/empresas")
    ellen.post("/ferramentas/transferencia-saldos", data={"arquivo": (BytesIO(_pdf(CLIENTES)), "s.pdf"), "codigo": "1006"},
               content_type="multipart/form-data")
    assert ellen.get("/historico/resumo").status_code == 404  # só o dono
    _dono(app)
    html = client.get("/historico/resumo").get_data(as_text=True)
    linha = html.split("<td>Ellen</td>")[1].split("</tr>")[0]
    # dias, entradas, telas, ferramentas, downloads, alterações
    assert [c.split(">")[1] for c in linha.split("</td>")[:6]] == ["1", "1", "1", "1", "0", "0"]
    assert "Transferir saldos de participantes" in html and "Ellen (1)" in html
    assert "Resumo de uso" in client.get("/historico/").get_data(as_text=True)
