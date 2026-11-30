"""Atualizar dados cadastrais por planilha (exportação do sistema contábil): só clientes já cadastrados."""
from io import BytesIO

from app.models import Empresa, RegimeTributario, db

CNPJ_A, CNPJ_B, CNPJ_FORA = "11222333000181", "45997418000153", "06990590000123"

CAB = ("Código;Razão social;Nome fantasia;CNPJ;CEP;Logradouro;Endereço;Número;Complemento;Bairro;Cidade;DDD;"
       "Telefone;DDD Fax;DDD Celular;Celular;Inscrição Estadual;Inscrição Municipal;e-mail;Anotações;Outra coluna")


def _csv():
    linhas = [
        CAB,
        "29;CHAVEIRO;Chaveiro Itália;11.222.333/0001-81;01412-000;Rua;AUGUSTA;2398;ANDAR 2;CERQUEIRA CESAR;São Paulo;11;"
        " 3897-7377;;11;98765-4321;ISENTO;3.078.785-8;CONTATO@CHAVEIRO.COM.BR;senha: abc;x",
        # campo de anotações com quebra de linha (sem aspas): o registro vem partido em 3 linhas
        "48;PLASTICOS;;45.997.418/0001-53;     -;Outros;ESTRADA VELHA;S/N;;BAIRRO;Cotia;;;;;     -;123.456.789.110;;;linha 1",
        "\tSENHA: segredo",
        "fim da anotação;y",
        "99;NAO CADASTRADA;;06.990.590/0001-23;04064-002;Rua;IRERE;1;;PLANALTO;São Paulo;11; 1234-5678;;;;ISENTO;;a@b.com;;z",
    ]
    return "\r\n".join(linhas).encode("cp1252")


def _empresas(app):
    with app.app_context():
        r = RegimeTributario.query.first()
        db.session.add_all([Empresa(codigo="29", razao_social="CHAVEIRO ITALIA LTDA", cnpj=CNPJ_A, regime=r,
                                    telefone="(11) 1111-1111"),
                            Empresa(codigo="48", razao_social="PLASTICOS TESTE LTDA", cnpj=CNPJ_B, regime=r,
                                    cidade="Barueri")])
        db.session.commit()


def _enviar(client):
    r = client.post("/importar/dados-cadastrais", data={"arquivo": (BytesIO(_csv()), "clientes.csv")},
                    content_type="multipart/form-data")
    assert r.status_code == 302
    return r.headers["Location"]


def test_previa_e_atualizacao_substituindo(client, app):
    _empresas(app)
    previa = _enviar(client)
    html = client.get(previa).get_data(as_text=True)
    assert "RUA AUGUSTA" in html and "(11) 3897-7377 / (11) 98765-4321" in html and "01412-000" in html
    assert "segredo" not in html and "Outra coluna" not in html  # colunas não usadas ficam de fora
    token = previa.rsplit("/", 1)[1]
    r = client.post(f"/importar/dados-cadastrais/{token}/confirmar",
                    data={"grupos": ["nome_fantasia", "inscricoes", "endereco", "email", "telefone"], "modo": "substituir"},
                    follow_redirects=True)
    assert "Nenhum cliente foi criado ou inativado" in r.get_data(as_text=True)
    with app.app_context():
        a = Empresa.query.filter_by(cnpj=CNPJ_A).one()
        assert (a.nome_fantasia, a.endereco, a.numero, a.complemento, a.bairro, a.cidade, a.cep) == (
            "Chaveiro Itália", "RUA AUGUSTA", "2398", "ANDAR 2", "CERQUEIRA CESAR", "São Paulo", "01412-000")
        assert (a.inscricao_estadual, a.inscricao_municipal, a.email) == ("ISENTO", "3.078.785-8", "contato@chaveiro.com.br")
        assert a.telefone == "(11) 3897-7377 / (11) 98765-4321"
        b = Empresa.query.filter_by(cnpj=CNPJ_B).one()
        # registro partido em várias linhas foi remontado; "Outros" não entra no endereço; CEP "-" é vazio
        assert (b.endereco, b.numero, b.cidade, b.cep, b.inscricao_estadual) == ("ESTRADA VELHA", "S/N", "Cotia", None,
                                                                              "123.456.789.110")
        assert Empresa.query.filter_by(cnpj=CNPJ_FORA).first() is None  # não cria cliente
        assert Empresa.query.count() == 2


def test_so_preencher_em_branco_e_escolher_campos(client, app):
    _empresas(app)
    token = _enviar(client).rsplit("/", 1)[1]
    client.post(f"/importar/dados-cadastrais/{token}/confirmar", data={"grupos": ["endereco", "telefone"], "modo": "vazios"})
    with app.app_context():
        a = Empresa.query.filter_by(cnpj=CNPJ_A).one()
        assert a.telefone == "(11) 1111-1111" and a.endereco == "RUA AUGUSTA"  # telefone já existia: mantido
        assert a.email is None and a.inscricao_estadual is None  # não escolhidos
        assert Empresa.query.filter_by(cnpj=CNPJ_B).one().cidade == "Barueri"


def test_so_administrador(client, app):
    from tests.conftest import criar_usuario, entrar
    criar_usuario(app, "comum@x.com", admin=False)
    c = app.test_client()
    entrar(c, "comum@x.com")
    assert c.get("/importar/dados-cadastrais").status_code in (302, 403, 404)
