"""Telas do sistema.

Cadastros compartilhados (clientes, regimes, responsáveis, módulos) ficam em URLs próprias.
Tudo que é da rotina de uma área fica sob o código do módulo: /contabil/, /contabil/obrigacoes,
/empresas/<id>/contabil… Ao ativar um novo módulo (Fiscal, DP, Paralegal) as mesmas telas
passam a atendê-lo.
"""
import os
import re
import secrets
import time
from datetime import date, datetime

from flask import (
    Blueprint, abort, current_app, flash, redirect, render_template, request, url_for,
)
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from . import acesso, importacao
from .competencia import (
    cnpj_valido, competencia_do_periodo, parse_competencia, parse_valor, so_digitos,
)
from .models import (
    ESFERAS, PERIODICIDADES, DistribuicaoLucro, Empresa, GrupoEconomico, EmpresaModulo, Entrega, Modulo, Obrigacao,
    RegimeTributario, Responsavel, Socio, db,
)

bp = Blueprint("main", __name__)


def _get(model, id_):
    obj = db.session.get(model, id_)
    if obj is None:
        abort(404)
    return obj


def _modulo(codigo):
    """Módulo ativo pelo código da URL, ou 404."""
    m = Modulo.query.filter_by(codigo=codigo, ativo=True).first()
    if m is None:
        abort(404)
    return m


def _int_or_none(valor):
    try:
        return int(valor)
    except (TypeError, ValueError):
        return None


def _com_relacionamentos(query):
    """Carrega de uma vez o que as listas de empresas usam (evita uma consulta por linha)."""
    return query.options(
        selectinload(Empresa.regime).selectinload(RegimeTributario.obrigacoes),
        selectinload(Empresa.grupo),
        selectinload(Empresa.controles).selectinload(EmpresaModulo.responsavel),
        selectinload(Empresa.entregas),
    )


def _responsaveis_ativos():
    return Responsavel.query.filter_by(ativo=True).order_by(Responsavel.nome).all()


@bp.route("/")
def inicio():
    # A página inicial é a lista de clientes; o painel de cada módulo fica no menu do módulo.
    return redirect(url_for("main.empresas_lista"))


# ---------------------------------------------------------------- Painel (por módulo)

@bp.route("/<modulo>/")
def painel(modulo):
    modulo = _modulo(modulo)
    responsavel = request.args.get("responsavel", "")  # "" = todos, "0" = sem responsável
    regime_id = _int_or_none(request.args.get("regime"))
    busca = (request.args.get("q") or "").strip()

    q = acesso.filtrar(Empresa.query.filter_by(ativo=True))
    if regime_id:
        q = q.filter_by(regime_id=regime_id)
    if busca:
        like = f"%{busca}%"
        q = q.filter(
            Empresa.razao_social.ilike(like) | Empresa.nome_fantasia.ilike(like)
            | Empresa.cnpj.ilike(f"%{so_digitos(busca) or busca}%") | (Empresa.codigo == busca)
        )

    hoje = date.today()
    linhas = []
    for e in _com_relacionamentos(q).order_by(Empresa.razao_social):
        controle = e.controle(modulo)
        resp_id = controle.responsavel_id if controle else None
        if responsavel and (resp_id or 0) != _int_or_none(responsavel):
            continue
        situacao = e.situacao_obrigacoes(modulo, hoje)
        linhas.append({
            "empresa": e,
            "controle": controle,
            "atraso": controle.meses_atrasados(hoje) if controle else None,
            "pendentes": sum(1 for s in situacao if s["status"] == "pendente"),
            "total": len(situacao),
        })

    return render_template(
        "painel.html", modulo=modulo, linhas=linhas, responsaveis=_responsaveis_ativos(),
        regimes=RegimeTributario.query.order_by(RegimeTributario.nome).all(),
        filtros={"responsavel": responsavel, "regime": regime_id, "q": busca},
    )


# ---------------------------------------------------------------- Empresas (cadastro compartilhado)

@bp.route("/empresas")
def empresas_lista():
    # Todas as empresas vão para a página; busca e filtros rodam no navegador.
    empresas = _com_relacionamentos(acesso.filtrar(Empresa.query)).order_by(Empresa.razao_social).all()
    modulos = Modulo.ativos()
    responsaveis = {}  # por módulo: responsáveis que aparecem na lista
    for m in modulos:
        nomes = {c.responsavel for e in empresas for c in e.controles
                 if c.modulo_id == m.id and c.responsavel}
        responsaveis[m.codigo] = sorted(nomes, key=lambda r: r.nome.lower())
    regimes = sorted({e.regime for e in empresas if e.regime}, key=lambda r: r.nome.lower())
    grupos = sorted({e.grupo for e in empresas if e.grupo}, key=lambda g: g.nome.lower())
    # Distribuição de lucros no ano do mês a preencher: {empresa_id: total} (verde/vermelho) e quem já
    # preencheu esse mês (azul). O mês a preencher é o anterior: em dezembro, novembro; em janeiro, dezembro.
    ref_ano, ref_mes = mes_de_referencia()
    ano = ref_ano
    distribuido = dict(
        db.session.query(Socio.empresa_id, func.sum(DistribuicaoLucro.valor))
        .join(DistribuicaoLucro, DistribuicaoLucro.socio_id == Socio.id)
        .filter(DistribuicaoLucro.ano == ano)
        .group_by(Socio.empresa_id)
    )
    preenchido_mes = {eid for (eid,) in db.session.query(Socio.empresa_id).join(
        DistribuicaoLucro, DistribuicaoLucro.socio_id == Socio.id).filter(
        DistribuicaoLucro.ano == ref_ano, DistribuicaoLucro.mes == ref_mes).distinct()}
    return render_template(
        "empresas/lista.html", empresas=empresas, modulos=modulos,
        responsaveis=responsaveis, regimes=regimes, grupos=grupos, distribuido=distribuido, ano=ano,
        preenchido_mes=preenchido_mes, mes_ref=f"{MESES_NOMES[ref_mes - 1]}/{ref_ano}",
        mes_ref_nome=MESES_NOMES[ref_mes - 1],
        # compatibilidade com o antigo link "Mostrar inativas"
        situacao_inicial="todas" if request.args.get("inativas") == "1" else "",
    )


@bp.post("/empresas/exportar")
def empresas_exportar():
    """Planilha geral dos clientes que estavam aparecendo na lista (filtros e ordem da tela)."""
    from io import BytesIO

    from flask import send_file
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    ids = [int(x) for x in (request.form.get("ids") or "").split(",") if x.isdigit()]
    por_id = {e.id: e for e in _com_relacionamentos(acesso.filtrar(Empresa.query.filter(Empresa.id.in_(ids or [0]))))}
    empresas = [por_id[i] for i in ids if i in por_id]
    modulos = Modulo.ativos()
    ano = mes_de_referencia()[0]
    distribuido = dict(
        db.session.query(Socio.empresa_id, func.sum(DistribuicaoLucro.valor))
        .join(DistribuicaoLucro, DistribuicaoLucro.socio_id == Socio.id)
        .filter(DistribuicaoLucro.ano == ano, Socio.empresa_id.in_(ids or [0]))
        .group_by(Socio.empresa_id)
    )
    wb = Workbook()
    ws = wb.active
    ws.title = "Clientes"
    cab = ["Código", "Razão social", "Nome fantasia", "CNPJ", "Grupo econômico", "Tributação"]
    for m in modulos:
        cab += [f"Resp. {m.nome}", m.rotulo_controle, f"Situação ({m.nome})"]
    cab += [f"Distribuição de lucros {ano} (R$)", "Ativa", "Observações", "Endereço", "Número", "Complemento", "Bairro", "Cidade",
            "CEP", "Inscrição estadual", "Inscrição municipal", "E-mail", "Telefone"]
    col_dist, col_obs = cab.index(f"Distribuição de lucros {ano} (R$)") + 1, cab.index("Observações") + 1
    ws.append(cab)
    for c in ws[1]:
        c.font = Font(bold=True)
        c.fill = PatternFill("solid", fgColor="D9D9D9")
        c.alignment = Alignment(vertical="center", wrap_text=True)
    for e in empresas:
        linha = [int(e.codigo) if (e.codigo or "").strip().isdigit() else e.codigo, e.razao_social, e.nome_fantasia,
                 e.cnpj_formatado, e.grupo.nome if e.grupo else None, e.regime.nome if e.regime else None]
        for m in modulos:
            c = e.controle(m)
            linha += [c.responsavel.nome if c and c.responsavel else None,
                      c.concluido_ate.strftime("%m/%Y") if c and c.concluido_ate else None,
                      c.situacao_rotulo if c and c.situacao else None]
        linha += [distribuido.get(e.id), "Sim" if e.ativo else "Não", e.observacoes,
                  e.endereco, e.numero, e.complemento, e.bairro, e.cidade, e.cep, e.inscricao_estadual,
                  e.inscricao_municipal, e.email, e.telefone]
        ws.append(linha)
        ws.cell(ws.max_row, col_dist).number_format = "#,##0.00"
        ws.cell(ws.max_row, col_obs).alignment = Alignment(wrap_text=True, vertical="top")
    larguras = [9, 45, 30, 20, 20, 20] + [18, 16, 16] * len(modulos) + [18, 8, 50, 40, 9, 20, 25, 25, 11, 18, 18, 30, 30]
    from openpyxl.utils import get_column_letter
    for i, largura in enumerate(larguras, start=1):
        ws.column_dimensions[get_column_letter(i)].width = largura
    ws.freeze_panes = "C2"
    ws.auto_filter.ref = ws.dimensions
    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    return send_file(buf, as_attachment=True, download_name=f"clientes_{date.today():%Y-%m-%d}.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


def _form_empresa(empresa):
    f = request.form
    erros = []
    cnpj = so_digitos(f.get("cnpj"))
    if not f.get("razao_social", "").strip():
        erros.append("Informe a razão social.")
    if not cnpj_valido(cnpj):
        erros.append("CNPJ inválido.")
    else:
        existente = Empresa.query.filter_by(cnpj=cnpj).first()
        if existente and existente.id != empresa.id:
            erros.append(f"CNPJ já cadastrado para {existente.razao_social}.")
    # tributação e "empresa ativa": só administrador altera (usuário comum só visualiza)
    admin = acesso.acesso_total()
    regime = db.session.get(RegimeTributario, _int_or_none(f.get("regime_id")) or 0) if admin else empresa.regime

    empresa.codigo = f.get("codigo", "").strip() or None
    empresa.razao_social = f.get("razao_social", "").strip()
    empresa.nome_fantasia = f.get("nome_fantasia", "").strip() or None
    empresa.cnpj = cnpj
    empresa.inscricao_estadual = f.get("inscricao_estadual", "").strip() or None
    empresa.inscricao_municipal = f.get("inscricao_municipal", "").strip() or None
    empresa.email = f.get("email", "").strip() or None
    empresa.telefone = f.get("telefone", "").strip() or None
    empresa.endereco = f.get("endereco", "").strip() or None
    empresa.numero = f.get("numero", "").strip() or None
    empresa.complemento = f.get("complemento", "").strip() or None
    empresa.bairro = f.get("bairro", "").strip() or None
    empresa.cidade = f.get("cidade", "").strip() or None
    cep = re.sub(r"\D", "", f.get("cep", ""))
    if cep and len(cep) != 8:
        erros.append("CEP inválido: use 8 números (00000-000).")
    empresa.cep = f"{cep[:5]}-{cep[5:]}" if len(cep) == 8 else (f.get("cep", "").strip()[:9] or None)
    empresa.regime = regime
    empresa.observacoes = f.get("observacoes", "").strip() or None
    empresa.grupo = GrupoEconomico.obter(f.get("grupo"))
    if admin:
        empresa.ativo = f.get("ativo") == "on"

    # Responsável e andamento por módulo ativo.
    for m in Modulo.ativos():
        controle = empresa.controle(m, criar=True)
        if admin:  # só administrador troca o responsável (é ele que define quem vê a empresa)
            controle.responsavel_id = _int_or_none(f.get(f"responsavel_{m.codigo}"))
        bruto = f.get(f"concluido_{m.codigo}")
        controle.concluido_ate = parse_competencia(bruto)
        controle.situacao = _situacao(f, f"situacao_{m.codigo}", f"sem_movimento_{m.codigo}")
        if bruto and controle.concluido_ate is None:
            erros.append(f"{m.nome}: competência inválida em “{m.rotulo_controle}”.")
    return erros


def _situacao(form, campo, campo_legado=None):
    """Situação escolhida (sem_movimento/ex_cliente/encerrada) ou None; aceita a antiga caixa "Sem movimento"."""
    valor = form.get(campo)
    if valor in EmpresaModulo.SITUACOES:
        return valor
    if valor is None and campo_legado and form.get(campo_legado) == "on":
        return "sem_movimento"
    return None


def _resumo_empresa(empresa):
    """Quadro ao lado do cadastro: distribuição de lucros do ano e quotas do IRPJ/CSLL a enviar."""
    from .lalur import lembretes_pendentes

    ano = date.today().year
    distribuido = (db.session.query(func.sum(DistribuicaoLucro.valor))
                   .join(Socio, DistribuicaoLucro.socio_id == Socio.id)
                   .filter(Socio.empresa_id == empresa.id, DistribuicaoLucro.ano == ano).scalar())
    quotas = 0
    if empresa.lucro_real:
        quotas = sum(1 for q in lembretes_pendentes() if q.apuracao.empresa_id == empresa.id)
    from flask_login import current_user
    from .alertas import abertos as alertas_abertos
    alertas = alertas_abertos(current_user, empresa_id=empresa.id)  # os meus e os compartilhados comigo
    return {"ano": ano, "distribuido": distribuido, "quotas_pendentes": quotas, "alertas": alertas,
            "hoje": date.today(), "agora": datetime.now()}


def _render_form_empresa(empresa):
    """Empresa nova: formulário próprio. Empresa existente: aba Cadastro (formulário + resumo)."""
    return render_template(
        "empresas/cadastro.html" if empresa.id else "empresas/form.html", empresa=empresa, modulos=Modulo.ativos(),
        grupos=GrupoEconomico.query.order_by(GrupoEconomico.nome).all(),
        regimes=RegimeTributario.query.filter_by(ativo=True).order_by(RegimeTributario.nome).all(),
        responsaveis=_responsaveis_ativos(), resumo=_resumo_empresa(empresa) if empresa.id else None,
    )


def _salvar_form_empresa(empresa, nova):
    with db.session.no_autoflush:
        erros = _form_empresa(empresa)
    if not erros:
        if nova:
            db.session.add(empresa)
        db.session.flush()
        GrupoEconomico.remover_vazios()
        db.session.commit()
        flash("Empresa cadastrada." if nova else "Empresa atualizada.", "success")
        return redirect(url_for("main.empresa_detalhe", id=empresa.id))
    for e in erros:
        flash(e, "danger")
    # Renderiza com o que foi digitado e descarta as alterações inválidas.
    with db.session.no_autoflush:
        html = _render_form_empresa(empresa)
    db.session.rollback()
    return html


@bp.route("/empresas/nova", methods=["GET", "POST"])
def empresa_nova():
    empresa = Empresa(ativo=True)
    if request.method == "POST":
        return _salvar_form_empresa(empresa, nova=True)
    return _render_form_empresa(empresa)


def _empresa(id_):
    """Empresa do endereço, se o usuário tem acesso a ela (senão 404)."""
    return acesso.exigir(db.session.get(Empresa, id_))


@bp.route("/empresas/<int:id>/editar", methods=["GET", "POST"])
def empresa_editar(id):
    empresa = _empresa(id)
    if request.method == "POST":
        return _salvar_form_empresa(empresa, nova=False)
    return redirect(url_for("main.empresa_detalhe", id=id))


@bp.route("/empresas/<int:id>")
def empresa_detalhe(id):
    """Ao abrir o cliente: aba Cadastro, já pronta para editar (inclui o "escriturada até")."""
    return _render_form_empresa(_empresa(id))


@bp.route("/empresas/<int:id>/<modulo>")
def empresa_modulo(id, modulo):
    """Endereço antigo da empresa dentro do módulo: agora abre a aba Cadastro."""
    _empresa(id)
    _modulo(modulo)
    return redirect(url_for("main.empresa_detalhe", id=id))


@bp.post("/empresas/<int:id>/<modulo>/observacoes")
def empresa_observacoes(id, modulo):
    empresa = _empresa(id)
    modulo = _modulo(modulo)
    empresa.observacoes = (request.form.get("observacoes") or "").strip() or None
    db.session.commit()
    flash("Observações salvas.", "success")
    return redirect(url_for("main.empresa_modulo", id=id, modulo=modulo.codigo) + "#form-observacoes")


@bp.post("/empresas/<int:id>/<modulo>/controle")
def empresa_controle(id, modulo):
    empresa = _empresa(id)
    modulo = _modulo(modulo)
    bruto = request.form.get("concluido_ate")
    comp = parse_competencia(bruto)
    situacao = _situacao(request.form, "situacao", "sem_movimento")
    if comp is None and (bruto or not situacao):
        flash("Competência inválida.", "danger")
    else:
        controle = empresa.controle(modulo, criar=True)
        if comp:
            controle.concluido_ate = comp
        controle.situacao = situacao
        db.session.commit()
        partes = [f"{modulo.rotulo_controle} {comp:%m/%Y}"] if comp else []
        partes.append(EmpresaModulo.SITUACOES[situacao].lower() if situacao else "situação normal")
        flash(", ".join(partes).capitalize() + ".", "success")
    return redirect(url_for("main.empresa_modulo", id=id, modulo=modulo.codigo))


@bp.post("/empresas/<int:id>/<modulo>/entregas")
def entrega_nova(id, modulo):
    empresa = _empresa(id)
    modulo = _modulo(modulo)
    f = request.form
    obrigacao = db.session.get(Obrigacao, _int_or_none(f.get("obrigacao_id")) or 0)
    comp = parse_competencia(f.get("competencia"))
    try:
        data_entrega = date.fromisoformat(f["data_entrega"]) if f.get("data_entrega") else date.today()
    except ValueError:
        data_entrega = None
    destino = redirect(url_for("main.empresa_modulo", id=id, modulo=modulo.codigo))
    if obrigacao is None or obrigacao.modulo_id != modulo.id or comp is None or data_entrega is None:
        flash("Preencha obrigação, competência e data corretamente.", "danger")
        return destino
    comp = competencia_do_periodo(obrigacao.periodicidade, comp)

    entrega = Entrega(
        empresa=empresa, obrigacao=obrigacao, competencia=comp, data_entrega=data_entrega,
        responsavel_id=_int_or_none(f.get("responsavel_id")),
        observacao=f.get("observacao", "").strip() or None,
    )
    if obrigacao.controla_imposto:
        erro = _dados_imposto(entrega, f)
        if erro:
            flash(erro, "danger")
            return destino
    db.session.add(entrega)
    try:
        db.session.commit()
        flash(f"{obrigacao.nome} {comp:%m/%Y} registrada.", "success")
    except IntegrityError:
        db.session.rollback()
        flash(f"{obrigacao.nome} {comp:%m/%Y} já estava registrada.", "warning")
    return destino


def _dados_imposto(entrega, f):
    """Forma de pagamento e valores de obrigações de recolhimento (IRPJ, CSLL…). Retorna erro."""
    forma = f.get("forma_pagamento")
    if forma not in Entrega.FORMAS_PAGAMENTO:
        return "Informe a forma de pagamento (quota única ou parcelado)."
    try:
        imposto = parse_valor(f.get("valor_imposto"))
        quota = parse_valor(f.get("valor_quota")) if forma == "parcelado" else None
    except ValueError:
        return "Valor do imposto ou da quota inválido. Use o formato 1.234,56."
    if (imposto is not None and imposto < 0) or (quota is not None and quota < 0):
        return "Os valores não podem ser negativos."
    if imposto is not None and quota is not None and quota > imposto:
        return "O valor da quota não pode ser maior que o valor do imposto."
    entrega.forma_pagamento, entrega.valor_imposto, entrega.valor_quota = forma, imposto, quota
    return None


@bp.post("/entregas/<int:id>/remover")
def entrega_remover(id):
    entrega = _get(Entrega, id)
    _empresa(entrega.empresa_id)
    destino = url_for("main.empresa_modulo", id=entrega.empresa_id,
                      modulo=entrega.obrigacao.modulo.codigo)
    db.session.delete(entrega)
    db.session.commit()
    flash("Registro removido.", "success")
    return redirect(destino)


# ---------------------------------------------------------------- Obrigações (por módulo)

@bp.route("/<modulo>/obrigacoes")
def obrigacoes_lista(modulo):
    modulo = _modulo(modulo)
    return render_template("obrigacoes/lista.html", modulo=modulo, obrigacoes=modulo.obrigacoes)


@bp.route("/<modulo>/obrigacoes/nova", methods=["GET", "POST"], defaults={"id": None})
@bp.route("/<modulo>/obrigacoes/<int:id>/editar", methods=["GET", "POST"])
def obrigacao_form(modulo, id):
    modulo = _modulo(modulo)
    if id:
        obrigacao = _get(Obrigacao, id)
        if obrigacao.modulo_id != modulo.id:
            abort(404)
    else:
        obrigacao = Obrigacao(ativo=True, periodicidade="mensal", esfera="federal")
    regimes = RegimeTributario.query.order_by(RegimeTributario.nome).all()
    if request.method == "POST":
        f = request.form
        nome = f.get("nome", "").strip()
        existente = Obrigacao.query.filter_by(modulo_id=modulo.id, nome=nome).first()
        erros = []
        if not nome:
            erros.append("Informe o nome.")
        elif existente and existente.id != obrigacao.id:
            erros.append("Já existe uma obrigação com esse nome neste módulo.")
        if f.get("periodicidade") not in PERIODICIDADES:
            erros.append("Periodicidade inválida.")
        if f.get("esfera") not in ESFERAS:
            erros.append("Esfera inválida.")
        dia = _int_or_none(f.get("dia_vencimento"))
        if f.get("dia_vencimento") and not (dia and 1 <= dia <= 31):
            erros.append("Dia de vencimento deve estar entre 1 e 31.")
        if erros:
            for e in erros:
                flash(e, "danger")
        else:
            obrigacao.modulo = modulo
            obrigacao.nome = nome
            obrigacao.descricao = f.get("descricao", "").strip() or None
            obrigacao.periodicidade = f["periodicidade"]
            obrigacao.esfera = f["esfera"]
            obrigacao.dia_vencimento = dia
            obrigacao.ativo = f.get("ativo") == "on"
            obrigacao.controla_imposto = f.get("controla_imposto") == "on"
            ids = {int(x) for x in f.getlist("regimes")}
            obrigacao.regimes = [r for r in regimes if r.id in ids]
            if not id:
                db.session.add(obrigacao)
            db.session.commit()
            flash("Obrigação salva.", "success")
            return redirect(url_for("main.obrigacoes_lista", modulo=modulo.codigo))
    return render_template("obrigacoes/form.html", modulo=modulo, obrigacao=obrigacao, regimes=regimes)


@bp.route("/<modulo>/matriz", methods=["GET", "POST"])
def matriz(modulo):
    """Parametrização das obrigações do módulo por tipo de tributação (grade de checkboxes)."""
    modulo = _modulo(modulo)
    regimes = RegimeTributario.query.order_by(RegimeTributario.nome).all()
    obrigacoes = modulo.obrigacoes
    if request.method == "POST":
        marcados = set(request.form.getlist("vinculo"))  # "regimeId-obrigacaoId"
        for r in regimes:
            # Preserva os vínculos de outros módulos.
            outros = [o for o in r.obrigacoes if o.modulo_id != modulo.id]
            r.obrigacoes = outros + [o for o in obrigacoes if f"{r.id}-{o.id}" in marcados]
        db.session.commit()
        flash("Parametrização salva.", "success")
        return redirect(url_for("main.matriz", modulo=modulo.codigo))
    vinculos = {(r.id, o.id) for r in regimes for o in r.obrigacoes}
    return render_template(
        "regimes/matriz.html", modulo=modulo, regimes=regimes, obrigacoes=obrigacoes,
        vinculos=vinculos,
    )


# ---------------------------------------------------------------- Regimes

@bp.route("/regimes")
def regimes_lista():
    return render_template(
        "regimes/lista.html", regimes=RegimeTributario.query.order_by(RegimeTributario.nome).all(),
        modulos=Modulo.ativos(),
    )


@bp.route("/regimes/novo", methods=["GET", "POST"], defaults={"id": None})
@bp.route("/regimes/<int:id>/editar", methods=["GET", "POST"])
def regime_form(id):
    regime = _get(RegimeTributario, id) if id else RegimeTributario(ativo=True)
    if request.method == "POST":
        nome = request.form.get("nome", "").strip()
        existente = RegimeTributario.query.filter_by(nome=nome).first()
        if not nome:
            flash("Informe o nome.", "danger")
        elif existente and existente.id != regime.id:
            flash("Já existe um regime com esse nome.", "danger")
        else:
            regime.nome = nome
            regime.descricao = request.form.get("descricao", "").strip() or None
            regime.ativo = request.form.get("ativo") == "on"
            if not id:
                db.session.add(regime)
            db.session.commit()
            flash("Regime salvo.", "success")
            return redirect(url_for("main.regimes_lista"))
    return render_template("regimes/form.html", regime=regime)


# ---------------------------------------------------------------- Responsáveis

@bp.route("/responsaveis")
def responsaveis_lista():
    return render_template(
        "responsaveis/lista.html", modulos=Modulo.ativos(),
        responsaveis=Responsavel.query.order_by(Responsavel.nome).all(),
    )


@bp.route("/responsaveis/novo", methods=["GET", "POST"], defaults={"id": None})
@bp.route("/responsaveis/<int:id>/editar", methods=["GET", "POST"])
def responsavel_form(id):
    resp = _get(Responsavel, id) if id else Responsavel(ativo=True)
    if request.method == "POST":
        nome = request.form.get("nome", "").strip()
        if not nome:
            flash("Informe o nome.", "danger")
        else:
            resp.nome = nome
            resp.email = request.form.get("email", "").strip() or None
            resp.ativo = request.form.get("ativo") == "on"
            if not id:
                db.session.add(resp)
            db.session.commit()
            flash("Responsável salvo.", "success")
            return redirect(url_for("main.responsaveis_lista"))
    return render_template("responsaveis/form.html", resp=resp)


# ---------------------------------------------------------------- Módulos

@bp.route("/modulos")
def modulos_lista():
    return render_template("modulos/lista.html", modulos=Modulo.query.order_by(Modulo.ordem).all())


@bp.route("/modulos/<int:id>/editar", methods=["GET", "POST"])
def modulo_form(id):
    modulo = _get(Modulo, id)
    if request.method == "POST":
        nome = request.form.get("nome", "").strip()
        rotulo = request.form.get("rotulo_controle", "").strip()
        if not nome or not rotulo:
            flash("Informe o nome e o rótulo do controle.", "danger")
        else:
            modulo.nome = nome
            modulo.rotulo_controle = rotulo
            modulo.ativo = request.form.get("ativo") == "on"
            db.session.commit()
            flash("Módulo salvo.", "success")
            return redirect(url_for("main.modulos_lista"))
    return render_template("modulos/form.html", modulo=modulo)


MESES_NOMES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro",
               "outubro", "novembro", "dezembro"]


def mes_de_referencia(hoje=None):
    """Mês da distribuição de lucros a preencher agora: o mês anterior (ano, mês)."""
    hoje = hoje or date.today()
    return (hoje.year - 1, 12) if hoje.month == 1 else (hoje.year, hoje.month - 1)


# ---------------------------------------------------------------- Importação de clientes

def _pasta_importacoes():
    pasta = os.path.join(current_app.instance_path, "importacoes")
    os.makedirs(pasta, exist_ok=True)
    return pasta


def _arquivo_importacao(token):
    """Caminho do arquivo enviado, a partir do token (nome gerado pelo sistema)."""
    if not re.fullmatch(r"[0-9a-f]{32}\.(xls|xlsx|csv)", token or ""):
        abort(404)
    caminho = os.path.join(_pasta_importacoes(), token)
    if not os.path.exists(caminho):
        flash("Arquivo da importação não encontrado. Envie a planilha novamente.", "warning")
        return None
    return caminho


def _limpar_importacoes_antigas():
    limite = time.time() - 24 * 3600
    for nome in os.listdir(_pasta_importacoes()):
        caminho = os.path.join(_pasta_importacoes(), nome)
        if os.path.getmtime(caminho) < limite:
            os.remove(caminho)


def _previa_importacao(caminho, aba):
    with open(caminho, "rb") as f:
        abas = importacao.ler_abas(f.read(), os.path.splitext(caminho)[1])
    validas = importacao.abas_validas(abas)
    if not validas:
        return None, [], None
    aba = aba if aba in validas else validas[0]
    registros, colunas = importacao.extrair_linhas(abas[aba])
    return importacao.analisar(registros, colunas), validas, aba


@bp.route("/importar", methods=["GET", "POST"])
def importar():
    if request.method == "POST":
        arquivo = request.files.get("arquivo")
        extensao = os.path.splitext(arquivo.filename or "")[1].lower() if arquivo else ""
        if extensao not in importacao.EXTENSOES:
            flash("Envie uma planilha .xls, .xlsx ou .csv.", "danger")
        else:
            _limpar_importacoes_antigas()
            token = secrets.token_hex(16) + extensao
            arquivo.save(os.path.join(_pasta_importacoes(), token))
            return redirect(url_for("main.importar_previa", token=token))
    return render_template("importar/envio.html")


@bp.route("/importar/<token>")
def importar_previa(token):
    caminho = _arquivo_importacao(token)
    if caminho is None:
        return redirect(url_for("main.importar"))
    try:
        previa, abas, aba = _previa_importacao(caminho, request.args.get("aba"))
    except Exception:  # arquivo corrompido ou em formato inesperado
        current_app.logger.exception("Falha ao ler planilha de importação")
        flash("Não foi possível ler a planilha. Confira se o arquivo abre no Excel.", "danger")
        return redirect(url_for("main.importar"))
    if previa is None:
        flash("Não encontrei as colunas Nome (ou Razão social) e CNPJ em nenhuma aba.", "danger")
        return redirect(url_for("main.importar"))
    return render_template("importar/previa.html", previa=previa, abas=abas, aba=aba, token=token,
                           modulo=importacao.modulo_padrao())


@bp.post("/importar/<token>/confirmar")
def importar_confirmar(token):
    caminho = _arquivo_importacao(token)
    if caminho is None:
        return redirect(url_for("main.importar"))
    previa, _, _ = _previa_importacao(caminho, request.form.get("aba"))
    modo = request.form.get("existentes")
    if modo not in importacao.MODOS_EXISTENTES:
        modo = "tudo" if request.form.get("atualizar") == "on" else "ignorar"
    inativar = []
    if request.form.get("ausentes_modo") == "inativar":  # "Manter todos ativos" (padrão) não inativa nada
        inativar = [int(x) for x in request.form.getlist("inativar") if x.isdigit()]
    resultado = importacao.aplicar(previa, importacao.modulo_padrao(), modo_existentes=modo,
                                   criar_novas=request.form.get("pular_novas") != "on", inativar=inativar)
    os.remove(caminho)
    partes = [f"{resultado['criadas']} empresa(s) cadastrada(s)"]
    if resultado["novas_puladas"]:
        partes.append(f"{resultado['novas_puladas']} nova(s) não cadastrada(s), como pedido")
    if resultado["atualizadas"]:
        partes.append(f"{resultado['atualizadas']} atualizada(s)")
    if resultado["grupos"]:
        partes.append(f"{resultado['grupos']} com grupo econômico definido")
    if resultado["ignoradas"]:
        partes.append(f"{resultado['ignoradas']} já existente(s) mantida(s)")
    if resultado["erros"]:
        partes.append(f"{resultado['erros']} com erro não importada(s)")
    if resultado["inativadas"]:
        partes.append(f"{resultado['inativadas']} que não estavam na planilha inativada(s)")
    elif previa.ausentes:
        partes.append(f"{len(previa.ausentes)} que não estavam na planilha mantida(s) ativa(s)")
    flash("Importação concluída: " + ", ".join(partes) + ".", "success")
    return redirect(url_for("main.empresas_lista"))


# ---------------------------------------------------------------- atualizar dados cadastrais (planilha)

def _previa_dados_cadastrais(caminho):
    from . import dados_cadastrais
    with open(caminho, "rb") as f:
        linhas, mapa = dados_cadastrais.ler(f.read(), os.path.splitext(caminho)[1])
    return dados_cadastrais.analisar(linhas, mapa) if linhas else None


@bp.route("/importar/dados-cadastrais", methods=["GET", "POST"])
def dados_cadastrais():
    """Envio da planilha (ex.: exportação do sistema contábil) para atualizar o cadastro dos clientes."""
    if request.method == "POST":
        arquivo = request.files.get("arquivo")
        extensao = os.path.splitext(arquivo.filename or "")[1].lower() if arquivo else ""
        if extensao not in importacao.EXTENSOES:
            flash("Envie uma planilha .xls, .xlsx ou .csv.", "danger")
        else:
            _limpar_importacoes_antigas()
            token = secrets.token_hex(16) + extensao
            arquivo.save(os.path.join(_pasta_importacoes(), token))
            return redirect(url_for("main.dados_cadastrais_previa", token=token))
    from .dados_cadastrais import ROTULOS_GRUPOS
    return render_template("importar/dados_envio.html", grupos=ROTULOS_GRUPOS)


@bp.route("/importar/dados-cadastrais/<token>")
def dados_cadastrais_previa(token):
    from .dados_cadastrais import CAMPOS, ROTULOS_GRUPOS
    caminho = _arquivo_importacao(token)
    if caminho is None:
        return redirect(url_for("main.dados_cadastrais"))
    try:
        previa = _previa_dados_cadastrais(caminho)
    except Exception:
        current_app.logger.exception("Falha ao ler planilha de dados cadastrais")
        flash("Não foi possível ler a planilha. Confira se o arquivo abre no Excel.", "danger")
        return redirect(url_for("main.dados_cadastrais"))
    if previa is None:
        flash("Não encontrei a coluna CNPJ (e as colunas de endereço, inscrição, e-mail ou telefone) na planilha.",
              "danger")
        return redirect(url_for("main.dados_cadastrais"))
    return render_template("importar/dados_previa.html", previa=previa, token=token, campos=CAMPOS,
                           grupos=ROTULOS_GRUPOS, contagem=previa.contagem_por_grupo())


@bp.post("/importar/dados-cadastrais/<token>/confirmar")
def dados_cadastrais_confirmar(token):
    from . import dados_cadastrais as dc
    caminho = _arquivo_importacao(token)
    if caminho is None:
        return redirect(url_for("main.dados_cadastrais"))
    previa = _previa_dados_cadastrais(caminho)
    grupos = [g for g in request.form.getlist("grupos") if g in dc.GRUPOS]
    if previa is None or not grupos:
        flash("Escolha ao menos uma informação para atualizar.", "warning")
        return redirect(url_for("main.dados_cadastrais_previa", token=token))
    resultado = dc.aplicar(previa, grupos, so_vazios=request.form.get("modo") == "vazios")
    db.session.commit()
    os.remove(caminho)
    flash(f"Dados cadastrais atualizados: {resultado['empresas']} cliente(s), {resultado['campos']} campo(s) "
          "alterado(s). Nenhum cliente foi criado ou inativado.", "success")
    return redirect(url_for("main.empresas_lista"))


# ---------------------------------------------------------------- limpar observações (administradores)

@bp.route("/clientes/observacoes", methods=["GET", "POST"])
def observacoes_limpar():
    """Apaga as observações do cadastro de todos os clientes (com cópia em Excel antes, se quiser)."""
    com_obs = (Empresa.query.filter(Empresa.observacoes.isnot(None), Empresa.observacoes != "")
               .order_by(Empresa.razao_social).all())
    if request.args.get("formato") == "xlsx":
        from io import BytesIO

        from flask import send_file
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font

        wb = Workbook()
        ws = wb.active
        ws.title = "Observações"
        ws.append(["Código", "Razão social", "CNPJ", "Observação"])
        for c in ws[1]:
            c.font = Font(bold=True)
        for e in com_obs:
            ws.append([int(e.codigo) if (e.codigo or "").isdigit() else e.codigo, e.razao_social, e.cnpj_formatado,
                       e.observacoes])
            ws.cell(ws.max_row, 4).alignment = Alignment(wrap_text=True, vertical="top")
        for letra, largura in zip("ABCD", (9, 45, 20, 80)):
            ws.column_dimensions[letra].width = largura
        buf = BytesIO()
        wb.save(buf)
        buf.seek(0)
        return send_file(buf, as_attachment=True, download_name=f"observacoes_clientes_{date.today():%Y-%m-%d}.xlsx",
                         mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    if request.method == "POST":
        if (request.form.get("confirmacao") or "").strip().upper() != "APAGAR":
            flash("Para apagar, digite APAGAR na caixa de confirmação.", "warning")
            return redirect(url_for("main.observacoes_limpar"))
        for e in com_obs:
            e.observacoes = None
        db.session.commit()
        flash(f"Observações apagadas de {len(com_obs)} cliente(s).", "success")
        return redirect(url_for("main.observacoes_limpar"))
    return render_template("empresas/observacoes_limpar.html", empresas=com_obs)
