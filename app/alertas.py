"""Meus alertas: cada usuário cria os seus (texto, data e, se quiser, uma empresa). Só quem criou vê,
além das pessoas com quem ele escolher compartilhar. A partir da data, o alerta aparece no topo do
sistema até ser marcado como concluído (cada pessoa conclui o seu)."""
from datetime import date, datetime, time

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user
from sqlalchemy import and_, or_

from . import acesso
from .models import Alerta, AlertaCompartilhamento, Empresa, Usuario, db

bp = Blueprint("alertas", __name__, url_prefix="/alertas")


def _visiveis(usuario):
    """Alertas do usuário: os que ele criou e os compartilhados com ele."""
    comp = AlertaCompartilhamento
    return Alerta.query.outerjoin(comp, and_(comp.alerta_id == Alerta.id, comp.usuario_id == usuario.id)).filter(
        or_(Alerta.usuario_id == usuario.id, comp.id.isnot(None)))


def _aberto_para(usuario, aberto=True):
    comp = AlertaCompartilhamento
    if aberto:
        return or_(and_(Alerta.usuario_id == usuario.id, Alerta.concluido_em.is_(None)),
                   and_(comp.usuario_id == usuario.id, comp.concluido_em.is_(None)))
    return or_(and_(Alerta.usuario_id == usuario.id, Alerta.concluido_em.isnot(None)),
               and_(comp.usuario_id == usuario.id, comp.concluido_em.isnot(None)))


def abertos(usuario, empresa_id=None):
    q = _visiveis(usuario).filter(_aberto_para(usuario))
    if empresa_id is not None:
        q = q.filter(Alerta.empresa_id == empresa_id)
    return q.order_by(Alerta.data, Alerta.hora, Alerta.id).all()


def _abertos_ate_hoje(usuario):
    return (_visiveis(usuario).filter(_aberto_para(usuario), Alerta.data <= date.today())
            .order_by(Alerta.data, Alerta.hora, Alerta.id).all())


def pendentes_hoje(usuario=None):
    """Alertas do usuário já vencidos (data e horário até agora) e ainda não concluídos."""
    agora = datetime.now()
    return [a for a in _abertos_ate_hoje(usuario or current_user) if a.momento <= agora]


def ainda_hoje(usuario=None):
    """Alertas de hoje com horário mais tarde: a tela avisa sozinha quando chegar a hora."""
    agora = datetime.now()
    return [a for a in _abertos_ate_hoje(usuario or current_user) if a.momento > agora]


def _hora(texto):
    texto = (texto or "").strip()
    if not texto:
        return None
    return time.fromisoformat(texto[:5])


def _meu(id_):
    """Alerta criado pelo usuário (adiar, excluir, compartilhar: só quem criou)."""
    alerta = db.session.get(Alerta, id_)
    if alerta is None or alerta.usuario_id != current_user.id:
        abort(404)  # alerta de outra pessoa: "não existe"
    return alerta


def _visivel(id_):
    """Alerta criado pelo usuário ou compartilhado com ele (concluir e reabrir)."""
    alerta = db.session.get(Alerta, id_)
    if alerta is None or (alerta.usuario_id != current_user.id and alerta.compartilhamento_de(current_user.id) is None):
        abort(404)
    return alerta


def _colegas():
    return Usuario.query.filter(Usuario.ativo.is_(True), Usuario.id != current_user.id).order_by(Usuario.nome).all()


def _definir_compartilhamento(alerta):
    """Usuários marcados no formulário ("compartilhar"); quem continua mantém o seu "concluído"."""
    validos = {u.id for u in _colegas()}
    escolhidos = {int(x) for x in request.form.getlist("compartilhar") if x.isdigit() and int(x) in validos}
    for c in list(alerta.compartilhamentos):
        if c.usuario_id not in escolhidos:
            alerta.compartilhamentos.remove(c)
    atuais = {c.usuario_id for c in alerta.compartilhamentos}
    for uid in escolhidos - atuais:
        alerta.compartilhamentos.append(AlertaCompartilhamento(usuario_id=uid))


def _empresa_do_form():
    """Empresa escolhida na lista ("código — razão social"), se o usuário tiver acesso a ela."""
    texto = (request.form.get("empresa") or "").strip()
    if not texto:
        return None, None
    codigo, _, nome = texto.partition(" — ")
    consulta = acesso.filtrar(Empresa.query)
    empresa = None
    if nome:
        empresa = consulta.filter(Empresa.razao_social == nome.strip()).first()
    empresa = empresa or consulta.filter(Empresa.codigo == codigo.strip()).first() \
        or consulta.filter(Empresa.razao_social.ilike(texto)).first()
    return empresa, (None if empresa else f"Empresa “{texto}” não encontrada.")


def _voltar():
    destino = request.form.get("voltar") or ""
    if destino.startswith("/") and not destino.startswith("//"):
        return redirect(destino)
    return redirect(url_for("alertas.lista"))


@bp.route("/", methods=["GET", "POST"])
def lista():
    if request.method == "POST":
        texto = " ".join((request.form.get("texto") or "").split())[:500]
        try:
            quando = date.fromisoformat(request.form.get("data", ""))
            hora = _hora(request.form.get("hora"))
        except ValueError:
            quando = hora = None
        empresa, erro = _empresa_do_form()
        if not texto or quando is None or erro:
            flash(erro or "Escreva o alerta e escolha a data.", "danger")
        else:
            alerta = Alerta(usuario_id=current_user.id, texto=texto, data=quando, hora=hora,
                            empresa_id=empresa.id if empresa else None, criado_em=datetime.now().replace(microsecond=0))
            db.session.add(alerta)
            _definir_compartilhamento(alerta)
            db.session.commit()
            nomes = ", ".join(c.usuario.nome for c in alerta.compartilhamentos)
            flash(f"Alerta criado para {quando:%d/%m/%Y}" + (f" às {hora:%H:%M}" if hora else "")
                  + (f", compartilhado com {nomes}" if nomes else "") + ".", "success")
        return _voltar()
    em_aberto = abertos(current_user)
    concluidos = sorted(_visiveis(current_user).filter(_aberto_para(current_user, aberto=False)).all(),
                        key=lambda a: a.concluido_para(current_user.id), reverse=True)[:50]
    empresas = acesso.filtrar(Empresa.query.filter_by(ativo=True)).order_by(Empresa.razao_social).all()
    empresa_inicial = None
    if request.args.get("empresa", type=int):
        e = db.session.get(Empresa, request.args.get("empresa", type=int))
        if e is not None and acesso.pode(e.id):
            empresa_inicial = e
    return render_template("alertas/lista.html", abertos=em_aberto, concluidos=concluidos, empresas=empresas,
                           hoje=date.today(), agora=datetime.now(), empresa_inicial=empresa_inicial,
                           colegas=_colegas(), pode_ver=acesso.pode)


def _marcar(alerta, quando):
    """Conclui/reabre só para quem clicou: no próprio alerta ou no compartilhamento recebido."""
    if alerta.usuario_id == current_user.id:
        alerta.concluido_em = quando
    else:
        alerta.compartilhamento_de(current_user.id).concluido_em = quando


@bp.post("/<int:id>/concluir")
def concluir(id):
    _marcar(_visivel(id), datetime.now().replace(microsecond=0))
    db.session.commit()
    return _voltar()


@bp.post("/<int:id>/reabrir")
def reabrir(id):
    _marcar(_visivel(id), None)
    db.session.commit()
    return _voltar()


@bp.post("/<int:id>/compartilhar")
def compartilhar(id):
    alerta = _meu(id)
    _definir_compartilhamento(alerta)
    db.session.commit()
    nomes = ", ".join(c.usuario.nome for c in alerta.compartilhamentos)
    flash(f"Alerta compartilhado com {nomes}." if nomes else "Alerta não está mais compartilhado.", "success")
    return _voltar()


@bp.post("/<int:id>/adiar")
def adiar(id):
    alerta = _meu(id)
    try:
        alerta.data = date.fromisoformat(request.form.get("data", ""))
        alerta.hora = _hora(request.form.get("hora"))
        for c in alerta.compartilhamentos:  # nova data: volta a avisar quem recebeu
            c.concluido_em = None
        db.session.commit()
        flash(f"Alerta adiado para {alerta.data:%d/%m/%Y}" + (f" às {alerta.hora:%H:%M}" if alerta.hora else "") + ".",
              "success")
    except ValueError:
        flash("Data inválida.", "danger")
    return _voltar()


@bp.post("/<int:id>/excluir")
def excluir(id):
    db.session.delete(_meu(id))
    db.session.commit()
    flash("Alerta excluído.", "success")
    return _voltar()
