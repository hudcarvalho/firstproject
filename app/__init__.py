import hashlib
import os
import secrets

from flask import Flask, url_for
from flask_migrate import Migrate, stamp, upgrade
from sqlalchemy import inspect
from werkzeug.middleware.proxy_fix import ProxyFix

from .competencia import fmt_competencia, fmt_documento, fmt_valor, input_competencia
from .models import ESFERAS, PERIODICIDADES, EmpresaModulo, Modulo, db

MIGRATIONS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "migrations")
# Revisão equivalente ao esquema que a versão sem migrações (com módulos, sem login) criava.
REVISAO_BASE = "0001_esquema_inicial"


def _secret_key(instance_path):
    """SECRET_KEY do ambiente ou, se ausente, uma chave aleatória guardada em instance/."""
    if os.environ.get("SECRET_KEY"):
        return os.environ["SECRET_KEY"]
    caminho = os.path.join(instance_path, "secret_key")
    if not os.path.exists(caminho):
        with open(caminho, "w") as f:
            f.write(secrets.token_hex(32))
    with open(caminho) as f:
        return f.read().strip()


def _database_url(instance_path):
    url = os.environ.get("DATABASE_URL") or "sqlite:///" + os.path.join(instance_path, "controle.db")
    # Provedores costumam fornecer "postgres://"; o SQLAlchemy usa o driver psycopg 3.
    for prefixo in ("postgres://", "postgresql://"):
        if url.startswith(prefixo):
            return "postgresql+psycopg://" + url[len(prefixo):]
    return url


FUSO = "America/Sao_Paulo"


def _usar_horario_de_brasilia():
    """O servidor (PythonAnywhere) roda em UTC; o sistema todo usa o horário de Brasília
    (datas de hoje, lembrete do dia 10, histórico de alterações, nomes de arquivos)."""
    import time
    if os.environ.get("TZ") != FUSO and hasattr(time, "tzset"):
        os.environ["TZ"] = FUSO
        time.tzset()


def create_app(config=None):
    _usar_horario_de_brasilia()
    app = Flask(__name__, instance_relative_config=True)
    os.makedirs(app.instance_path, exist_ok=True)
    cookie_seguro = os.environ.get("COOKIE_SECURE") == "1"
    app.config.update(
        SECRET_KEY=_secret_key(app.instance_path),
        SQLALCHEMY_DATABASE_URI=_database_url(app.instance_path),
        SESSION_COOKIE_SAMESITE="Lax",
        MAX_CONTENT_LENGTH=60 * 1024 * 1024,  # uploads (planilhas, PDFs e .zip de recibos)
        SESSION_COOKIE_SECURE=cookie_seguro,
        REMEMBER_COOKIE_SECURE=cookie_seguro,
    )
    if config:
        app.config.update(config)

    if os.environ.get("PROXY_FIX") == "1":  # atrás de proxy HTTPS (Render, Railway, nginx…)
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    db.init_app(app)
    Migrate(app, db, directory=MIGRATIONS_DIR, render_as_batch=True)

    from .auth import init_auth
    init_auth(app)

    app.jinja_env.filters["competencia"] = fmt_competencia
    app.jinja_env.filters["input_competencia"] = input_competencia
    app.jinja_env.filters["documento"] = fmt_documento
    app.jinja_env.filters["valor"] = fmt_valor
    app.jinja_env.filters["data_br"] = lambda d: d.strftime("%d/%m/%Y") if d else "—"
    app.jinja_env.globals.update(PERIODICIDADES=PERIODICIDADES, ESFERAS=ESFERAS, situacoes=EmpresaModulo.SITUACOES)

    @app.context_processor
    def modulos_no_menu():
        return {"modulos_ativos": Modulo.ativos()}

    @app.context_processor
    def lembrete_quotas():
        """Quantas quotas do IRPJ/CSLL estão no lembrete (a partir do dia 10 do mês do vencimento)."""
        from flask import request
        from flask_login import current_user

        if not current_user.is_authenticated or request.endpoint == "lalur.quotas":
            return {}
        from .lalur import lembretes_pendentes
        try:
            return {"lembrete_quotas": len(lembretes_pendentes())}
        except Exception:  # o lembrete nunca derruba a página
            app.logger.exception("Falha ao calcular o lembrete de quotas")
            return {}

    @app.context_processor
    def meus_alertas():
        """Alertas pessoais vencidos (até hoje) e não concluídos do usuário logado."""
        from flask_login import current_user

        if not current_user.is_authenticated:
            return {}
        from datetime import datetime

        from .alertas import ainda_hoje, pendentes_hoje
        try:
            agora = datetime.now()
            # alertas de hoje com horário mais tarde: a página avisa sozinha quando chegar a hora
            mais_tarde = [{"ms": int((a.momento - agora).total_seconds() * 1000), "hora": a.hora.strftime("%H:%M"),
                           "texto": a.texto + (f" (de {a.usuario.nome})" if a.usuario_id != current_user.id else ""), "empresa": a.empresa.razao_social if a.empresa else ""}
                          for a in ainda_hoje()]
            return {"meus_alertas_hoje": pendentes_hoje(), "meus_alertas_mais_tarde": mais_tarde}
        except Exception:  # o alerta nunca derruba a página
            app.logger.exception("Falha ao ler os alertas do usuário")
            return {}

    # Endereço dos arquivos estáticos com a "impressão digital" do conteúdo (?v=...), para o
    # navegador baixar de novo sempre que o arquivo mudar em vez de usar a cópia em cache.
    versoes = {}

    def estatico(arquivo):
        if arquivo not in versoes or app.debug:
            caminho = os.path.join(app.static_folder, arquivo)
            with open(caminho, "rb") as f:
                versoes[arquivo] = hashlib.md5(f.read()).hexdigest()[:10]
        return url_for("static", filename=arquivo, v=versoes[arquivo])

    app.jinja_env.globals["estatico"] = estatico

    from .routes import bp
    app.register_blueprint(bp)

    from .distribuicao import bp as bp_distribuicao
    app.register_blueprint(bp_distribuicao)

    from .lalur import bp as bp_lalur
    app.register_blueprint(bp_lalur)

    from .obrigacoes_anuais import bp as bp_obrigacoes_anuais
    app.register_blueprint(bp_obrigacoes_anuais)

    from .ferramentas import bp as bp_ferramentas
    app.register_blueprint(bp_ferramentas)

    from .auditoria import ativar as ativar_historico
    ativar_historico()

    from .alertas import bp as bp_alertas
    app.register_blueprint(bp_alertas)

    from .historico import bp as bp_historico
    app.register_blueprint(bp_historico)

    from .cli import registrar_comandos
    registrar_comandos(app)

    _comprimir_respostas(app)
    from .auditoria import registrar_uso
    app.after_request(registrar_uso)  # registrado depois da compressão: roda antes dela

    # Para rodar "flask db ..." sem mexer no banco antes.
    if os.environ.get("CONTROLE_SKIP_DB_INIT") != "1":
        with app.app_context():
            preparar_banco()

    return app


def preparar_banco():
    """Cria/atualiza o banco pelas migrações e carrega os dados iniciais."""
    insp = inspect(db.engine)
    if insp.has_table("empresa"):
        colunas = {c["name"] for c in insp.get_columns("empresa")}
        if "escriturada_ate" in colunas:
            raise RuntimeError(
                "Banco criado pela primeira versão (sem módulos). "
                "Apague instance/controle.db e inicie novamente."
            )
        if not insp.has_table("alembic_version"):
            # Banco criado antes das migrações: aproveita os dados existentes.
            revisao = "0002_usuarios" if insp.has_table("usuario") else REVISAO_BASE
            stamp(directory=MIGRATIONS_DIR, revision=revisao)
    upgrade(directory=MIGRATIONS_DIR)

    from .seed import seed
    seed()


def _comprimir_respostas(app):
    """Páginas compactadas (gzip) quando o navegador aceita: a lista de clientes e a aba Obrigações
    têm centenas de KB de HTML e passam a trafegar ~10x menos, o que pesa com várias pessoas usando
    a mesma internet."""
    import gzip

    from flask import request

    tipos = ("text/html", "application/json", "text/css", "text/javascript", "application/javascript", "text/plain")

    @app.after_request
    def comprimir(resposta):
        if (resposta.direct_passthrough or resposta.status_code < 200 or resposta.status_code >= 300
                or "gzip" not in request.headers.get("Accept-Encoding", "").lower()
                or resposta.mimetype not in tipos or "Content-Encoding" in resposta.headers
                or "attachment" in resposta.headers.get("Content-Disposition", "")):
            return resposta
        dados = resposta.get_data()
        if len(dados) < 2000:
            return resposta
        resposta.set_data(gzip.compress(dados, compresslevel=6))
        resposta.headers["Content-Encoding"] = "gzip"
        resposta.headers["Content-Length"] = str(len(resposta.get_data()))
        resposta.vary.add("Accept-Encoding")
        return resposta
