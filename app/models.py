from datetime import date, datetime

from flask_login import UserMixin
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import MetaData
from werkzeug.security import check_password_hash, generate_password_hash

from .competencia import competencia_esperada, meses_entre

# Nomes previsíveis para constraints — necessários para alterá-las em migrações futuras.
db = SQLAlchemy(metadata=MetaData(naming_convention={
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}))

PERIODICIDADES = {
    "mensal": "Mensal",
    "trimestral": "Trimestral",
    "anual": "Anual",
    "eventual": "Eventual",
}

ESFERAS = {
    "federal": "Federal",
    "estadual": "Estadual",
    "municipal": "Municipal",
    "interna": "Interna (escritório)",
}

# Relação N:N — quais obrigações cada regime tributário exige.
regime_obrigacao = db.Table(
    "regime_obrigacao",
    db.Column("regime_id", db.Integer, db.ForeignKey("regime_tributario.id"), primary_key=True),
    db.Column("obrigacao_id", db.Integer, db.ForeignKey("obrigacao.id"), primary_key=True),
)


class Modulo(db.Model):
    """Área de atuação do escritório (Contábil, Fiscal, DP, Paralegal).

    Obrigações, responsável e controle de "concluído até" são sempre por módulo.
    Só módulos ativos aparecem nas telas.
    """

    id = db.Column(db.Integer, primary_key=True)
    codigo = db.Column(db.String(20), unique=True, nullable=False)  # usado na URL
    nome = db.Column(db.String(60), nullable=False)
    # Rótulo do controle de andamento: "Escriturada até", "Apurado até", "Folha fechada até"…
    rotulo_controle = db.Column(db.String(60), nullable=False, default="Concluído até")
    ordem = db.Column(db.Integer, nullable=False, default=0)
    ativo = db.Column(db.Boolean, default=False, nullable=False)

    obrigacoes = db.relationship("Obrigacao", back_populates="modulo", order_by="Obrigacao.nome")

    @staticmethod
    def ativos():
        return Modulo.query.filter_by(ativo=True).order_by(Modulo.ordem).all()


class RegimeTributario(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    nome = db.Column(db.String(80), unique=True, nullable=False)
    descricao = db.Column(db.String(255))
    ativo = db.Column(db.Boolean, default=True, nullable=False)

    obrigacoes = db.relationship(
        "Obrigacao", secondary=regime_obrigacao, back_populates="regimes", order_by="Obrigacao.nome"
    )
    empresas = db.relationship("Empresa", back_populates="regime")

    def obrigacoes_do_modulo(self, modulo):
        return [o for o in self.obrigacoes if o.modulo_id == modulo.id]


class GrupoEconomico(db.Model):
    """Empresas distintas (não filiais) que pertencem ao mesmo grupo de sócios/controle."""

    id = db.Column(db.Integer, primary_key=True)
    nome = db.Column(db.String(120), unique=True, nullable=False)

    empresas = db.relationship("Empresa", back_populates="grupo")

    @staticmethod
    def obter(texto, cache=None):
        """Grupo com esse nome (sem diferenciar maiúsculas/acentos maiúsculos); cria se não existir.

        Compara em Python: o lower() do SQLite não trata letras acentuadas ("Ç", "Õ").
        `cache` (dict) evita consultas repetidas e reaproveita grupos criados na mesma operação.
        """
        nome = " ".join((texto or "").split())
        if not nome:
            return None
        if cache is None:
            cache = {g.nome.casefold(): g for g in GrupoEconomico.query}
        chave = nome.casefold()
        if chave not in cache:
            cache[chave] = GrupoEconomico(nome=nome)
            db.session.add(cache[chave])
        return cache[chave]

    @staticmethod
    def remover_vazios():
        for grupo in GrupoEconomico.query.filter(~GrupoEconomico.empresas.any()):
            db.session.delete(grupo)


class Responsavel(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    nome = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(120))
    ativo = db.Column(db.Boolean, default=True, nullable=False)

    controles = db.relationship("EmpresaModulo", back_populates="responsavel")

    def empresas_ativas(self, modulo=None):
        return [c.empresa for c in self.controles
                if c.empresa.ativo and (modulo is None or c.modulo_id == modulo.id)]


class Obrigacao(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    modulo_id = db.Column(db.Integer, db.ForeignKey("modulo.id"), nullable=False)
    nome = db.Column(db.String(120), nullable=False)
    descricao = db.Column(db.String(255))
    periodicidade = db.Column(db.String(20), nullable=False, default="mensal")
    esfera = db.Column(db.String(20), nullable=False, default="federal")
    dia_vencimento = db.Column(db.Integer)  # dia do mês de vencimento (informativo)
    # Recolhimento de imposto: o registro pede forma de pagamento, valor do imposto e da quota.
    controla_imposto = db.Column(db.Boolean, default=False, nullable=False, server_default=db.false())
    ativo = db.Column(db.Boolean, default=True, nullable=False)

    modulo = db.relationship("Modulo", back_populates="obrigacoes")
    regimes = db.relationship(
        "RegimeTributario", secondary=regime_obrigacao, back_populates="obrigacoes"
    )

    __table_args__ = (db.UniqueConstraint("modulo_id", "nome"),)

    @property
    def periodicidade_label(self):
        return PERIODICIDADES.get(self.periodicidade, self.periodicidade)

    @property
    def esfera_label(self):
        return ESFERAS.get(self.esfera, self.esfera)


class Empresa(db.Model):
    """Cadastro do cliente — compartilhado por todos os módulos."""

    id = db.Column(db.Integer, primary_key=True)
    codigo = db.Column(db.String(20), index=True)  # código interno do escritório
    razao_social = db.Column(db.String(200), nullable=False)
    nome_fantasia = db.Column(db.String(200))
    cnpj = db.Column(db.String(14), unique=True, nullable=False)  # só dígitos
    inscricao_estadual = db.Column(db.String(30))
    inscricao_municipal = db.Column(db.String(30))
    email = db.Column(db.String(120))
    telefone = db.Column(db.String(60))  # pode ter telefone e celular
    endereco = db.Column(db.String(200))  # logradouro (rua, avenida…)
    numero = db.Column(db.String(20))
    complemento = db.Column(db.String(100))
    bairro = db.Column(db.String(100))
    cidade = db.Column(db.String(100))
    cep = db.Column(db.String(9))  # 00000-000
    regime_id = db.Column(db.Integer, db.ForeignKey("regime_tributario.id"))  # vazio = tributação em branco
    grupo_id = db.Column(db.Integer, db.ForeignKey("grupo_economico.id"), index=True)
    observacoes = db.Column(db.Text)
    ativo = db.Column(db.Boolean, default=True, nullable=False)

    regime = db.relationship("RegimeTributario", back_populates="empresas")
    grupo = db.relationship("GrupoEconomico", back_populates="empresas")
    controles = db.relationship(
        "EmpresaModulo", back_populates="empresa", cascade="all, delete-orphan"
    )
    ajustes = db.relationship(
        "EmpresaObrigacaoAjuste", back_populates="empresa", cascade="all, delete-orphan"
    )
    entregas = db.relationship(
        "Entrega", back_populates="empresa", cascade="all, delete-orphan",
        order_by="Entrega.competencia.desc()",
    )
    socios = db.relationship(
        "Socio", back_populates="empresa", cascade="all, delete-orphan", order_by="Socio.nome",
    )

    @property
    def cnpj_formatado(self):
        c = self.cnpj or ""
        if len(c) != 14:
            return c
        return f"{c[:2]}.{c[2:5]}.{c[5:8]}/{c[8:12]}-{c[12:]}"

    @property
    def nome_exibicao(self):
        return self.nome_fantasia or self.razao_social

    @property
    def lucro_real(self):
        """Tributada pelo Lucro Real (inclui variações como "Lucro Real Trimestral")."""
        return bool(self.regime and self.regime.nome.casefold().startswith("lucro real"))

    def controle(self, modulo, criar=False):
        """Registro de responsável/andamento da empresa no módulo."""
        for c in self.controles:
            if c.modulo_id == modulo.id:
                return c
        if criar:
            c = EmpresaModulo(modulo=modulo)
            self.controles.append(c)
            return c
        return None

    def obrigacoes_aplicaveis(self, modulo):
        """Obrigações ativas do módulo exigidas pela tributação (regime) da empresa."""
        if self.regime is None:
            return []
        return sorted((o for o in self.regime.obrigacoes_do_modulo(modulo) if o.ativo),
                      key=lambda o: o.nome)

    def ultima_entrega(self, obrigacao):
        entregas = [e for e in self.entregas if e.obrigacao_id == obrigacao.id]
        return max(entregas, key=lambda e: e.competencia, default=None)

    def entregas_do_modulo(self, modulo):
        return [e for e in self.entregas if e.obrigacao.modulo_id == modulo.id]

    def situacao_obrigacoes(self, modulo, hoje=None):
        """Lista de dicts com a situação de cada obrigação aplicável no módulo."""
        hoje = hoje or date.today()
        resultado = []
        for ob in self.obrigacoes_aplicaveis(modulo):
            ultima = self.ultima_entrega(ob)
            esperada = competencia_esperada(ob.periodicidade, hoje)
            if esperada is None:
                status = "eventual"
            elif ultima and ultima.competencia >= esperada:
                status = "em_dia"
            else:
                status = "pendente"
            resultado.append({
                "obrigacao": ob, "ultima": ultima, "esperada": esperada, "status": status,
            })
        return resultado


class EmpresaModulo(db.Model):
    """Controle da empresa dentro de um módulo: quem cuida e até quando está concluído.

    No Contábil, `concluido_ate` é o "escriturada até".
    """

    id = db.Column(db.Integer, primary_key=True)
    empresa_id = db.Column(db.Integer, db.ForeignKey("empresa.id"), nullable=False)
    modulo_id = db.Column(db.Integer, db.ForeignKey("modulo.id"), nullable=False)
    responsavel_id = db.Column(db.Integer, db.ForeignKey("responsavel.id"))
    concluido_ate = db.Column(db.Date)  # competência (dia 1 do mês)
    # situação além da competência: sem movimento, ex-cliente ou encerrada (None = normal)
    situacao = db.Column(db.String(20))

    SITUACOES = {"sem_movimento": "Sem movimento", "ex_cliente": "Ex-Cliente", "encerrada": "Encerrada"}

    empresa = db.relationship("Empresa", back_populates="controles")
    modulo = db.relationship("Modulo")
    responsavel = db.relationship("Responsavel", back_populates="controles")

    __table_args__ = (db.UniqueConstraint("empresa_id", "modulo_id"),)

    @property
    def sem_movimento(self):
        return self.situacao == "sem_movimento"

    @property
    def situacao_rotulo(self):
        return self.SITUACOES.get(self.situacao or "", "")

    def meses_atrasados(self, hoje=None):
        """Quantos meses faltam concluir até o mês anterior a hoje."""
        if self.concluido_ate is None:
            return None
        alvo = competencia_esperada("mensal", hoje or date.today())
        return max(0, meses_entre(self.concluido_ate, alvo))


class EmpresaObrigacaoAjuste(db.Model):
    """Exceção por empresa (incluir/dispensar obrigação). Recurso removido das telas em out/2026:
    as obrigações vêm só da tributação. A tabela fica para não perder registros antigos."""

    id = db.Column(db.Integer, primary_key=True)
    empresa_id = db.Column(db.Integer, db.ForeignKey("empresa.id"), nullable=False)
    obrigacao_id = db.Column(db.Integer, db.ForeignKey("obrigacao.id"), nullable=False)
    tipo = db.Column(db.String(10), nullable=False)  # "incluir" | "excluir"

    empresa = db.relationship("Empresa", back_populates="ajustes")
    obrigacao = db.relationship("Obrigacao")

    __table_args__ = (db.UniqueConstraint("empresa_id", "obrigacao_id"),)


class Entrega(db.Model):
    """Registro de que uma obrigação foi cumprida para uma competência."""

    id = db.Column(db.Integer, primary_key=True)
    empresa_id = db.Column(db.Integer, db.ForeignKey("empresa.id"), nullable=False)
    obrigacao_id = db.Column(db.Integer, db.ForeignKey("obrigacao.id"), nullable=False)
    competencia = db.Column(db.Date, nullable=False)  # dia 1 do mês
    data_entrega = db.Column(db.Date, nullable=False, default=date.today)
    responsavel_id = db.Column(db.Integer, db.ForeignKey("responsavel.id"))
    observacao = db.Column(db.String(255))
    # Só para obrigações com controla_imposto (IRPJ, CSLL…)
    forma_pagamento = db.Column(db.String(10))  # "unica" | "parcelado"
    valor_imposto = db.Column(db.Numeric(14, 2))
    valor_quota = db.Column(db.Numeric(14, 2))

    empresa = db.relationship("Empresa", back_populates="entregas")
    obrigacao = db.relationship("Obrigacao")
    responsavel = db.relationship("Responsavel")

    __table_args__ = (db.UniqueConstraint("empresa_id", "obrigacao_id", "competencia"),)

    FORMAS_PAGAMENTO = {"unica": "Quota única", "parcelado": "Parcelado"}

    @property
    def forma_pagamento_label(self):
        return self.FORMAS_PAGAMENTO.get(self.forma_pagamento, "")


class Socio(db.Model):
    """Sócio de uma empresa cliente (pessoa física ou jurídica)."""

    id = db.Column(db.Integer, primary_key=True)
    empresa_id = db.Column(db.Integer, db.ForeignKey("empresa.id"), nullable=False, index=True)
    nome = db.Column(db.String(200), nullable=False)
    documento = db.Column(db.String(14), nullable=False)  # CPF ou CNPJ, só dígitos
    percentual = db.Column(db.Numeric(6, 2))  # participação no capital (quotas), em %
    ativo = db.Column(db.Boolean, default=True, nullable=False)

    empresa = db.relationship("Empresa", back_populates="socios")
    distribuicoes = db.relationship(
        "DistribuicaoLucro", back_populates="socio", cascade="all, delete-orphan"
    )

    __table_args__ = (db.UniqueConstraint("empresa_id", "documento"),)

    @property
    def tipo_documento(self):
        return "CPF" if len(self.documento or "") == 11 else "CNPJ"


class DistribuicaoLucro(db.Model):
    """Valor de lucro distribuído a um sócio em um mês."""

    id = db.Column(db.Integer, primary_key=True)
    socio_id = db.Column(db.Integer, db.ForeignKey("socio.id"), nullable=False)
    ano = db.Column(db.Integer, nullable=False)
    mes = db.Column(db.Integer, nullable=False)  # 1 a 12
    valor = db.Column(db.Numeric(14, 2), nullable=False)

    socio = db.relationship("Socio", back_populates="distribuicoes")

    __table_args__ = (db.UniqueConstraint("socio_id", "ano", "mes"),)


class LalurSaldoInicial(db.Model):
    """Parte B do LALUR: saldos de abertura a compensar (antes da 1ª apuração no sistema)."""

    id = db.Column(db.Integer, primary_key=True)
    empresa_id = db.Column(db.Integer, db.ForeignKey("empresa.id"), nullable=False, unique=True)
    prejuizo_fiscal = db.Column(db.Numeric(14, 2), nullable=False, default=0)  # IRPJ
    base_negativa = db.Column(db.Numeric(14, 2), nullable=False, default=0)  # CSLL


class LalurApuracao(db.Model):
    """Parte A do LALUR: apuração do lucro real de um período (trimestre 1-4 ou anual = 0)."""

    id = db.Column(db.Integer, primary_key=True)
    empresa_id = db.Column(db.Integer, db.ForeignKey("empresa.id"), nullable=False, index=True)
    ano = db.Column(db.Integer, nullable=False)
    periodo = db.Column(db.Integer, nullable=False)  # 1 a 4 = trimestre; 0 = anual
    lucro_antes = db.Column(db.Numeric(14, 2))  # lucro líquido antes do IRPJ e da CSLL
    compensar = db.Column(db.Boolean, nullable=False, default=True)  # compensa prejuízos (30%)
    aliquota_csll = db.Column(db.Numeric(5, 2), nullable=False, default=9)
    irpj_deduzir = db.Column(db.Numeric(14, 2), nullable=False, default=0)  # retenções, antecipações
    csll_deduzir = db.Column(db.Numeric(14, 2), nullable=False, default=0)
    observacao = db.Column(db.Text)
    quotas = db.Column(db.Integer)  # pagamento do IRPJ/CSLL: 1 = quota única, 2 ou 3 quotas; None = não informado

    empresa = db.relationship("Empresa")
    lancamentos = db.relationship(
        "LalurLancamento", back_populates="apuracao", cascade="all, delete-orphan",
        order_by="(LalurLancamento.tipo, LalurLancamento.id)",
    )
    envios = db.relationship("LalurQuotaEnvio", back_populates="apuracao", cascade="all, delete-orphan",
                             order_by="LalurQuotaEnvio.numero")

    __table_args__ = (db.UniqueConstraint("empresa_id", "ano", "periodo"),)

    @property
    def periodo_label(self):
        return "Anual" if self.periodo == 0 else f"{self.periodo}º trimestre"


class LalurQuotaEnvio(db.Model):
    """Quota do IRPJ/CSLL já enviada ao cliente (some do lembrete do dia 10)."""

    id = db.Column(db.Integer, primary_key=True)
    apuracao_id = db.Column(db.Integer, db.ForeignKey("lalur_apuracao.id"), nullable=False)
    numero = db.Column(db.Integer, nullable=False)  # 1ª, 2ª ou 3ª quota
    enviado_em = db.Column(db.Date, nullable=False)
    enviado_por = db.Column(db.String(120))

    apuracao = db.relationship("LalurApuracao", back_populates="envios")

    __table_args__ = (db.UniqueConstraint("apuracao_id", "numero"),)


class LalurLancamento(db.Model):
    """Adição ou exclusão do lucro líquido, para IRPJ, CSLL ou ambos."""

    TIPOS = {"adicao": "Adição", "exclusao": "Exclusão"}
    TRIBUTOS = {"ambos": "IRPJ e CSLL", "irpj": "Só IRPJ", "csll": "Só CSLL"}

    id = db.Column(db.Integer, primary_key=True)
    apuracao_id = db.Column(db.Integer, db.ForeignKey("lalur_apuracao.id"), nullable=False, index=True)
    tipo = db.Column(db.String(10), nullable=False)
    tributo = db.Column(db.String(5), nullable=False, default="ambos")
    descricao = db.Column(db.String(200), nullable=False)
    valor = db.Column(db.Numeric(14, 2), nullable=False)

    apuracao = db.relationship("LalurApuracao", back_populates="lancamentos")


class ObrigacaoAnual(db.Model):
    """Aba Obrigações: datas de entrega das obrigações anuais (DEFIS, ECD, ECF, IBGE) por ano."""

    CAMPOS_DATA = ("defis", "ecd", "ecf", "ibge")

    id = db.Column(db.Integer, primary_key=True)
    empresa_id = db.Column(db.Integer, db.ForeignKey("empresa.id"), nullable=False)
    ano = db.Column(db.Integer, nullable=False)
    defis = db.Column(db.Date)
    ecd = db.Column(db.Date)
    ecf = db.Column(db.Date)
    ibge = db.Column(db.Date)
    observacao = db.Column(db.String(255))

    empresa = db.relationship("Empresa")

    __table_args__ = (db.UniqueConstraint("empresa_id", "ano"),)


class Usuario(UserMixin, db.Model):
    """Quem acessa o sistema. Pode estar ligado a um Responsável ("minhas empresas")."""

    id = db.Column(db.Integer, primary_key=True)
    nome = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)  # usado como login
    senha_hash = db.Column(db.String(255), nullable=False)
    admin = db.Column(db.Boolean, default=False, nullable=False)
    ativo = db.Column(db.Boolean, default=True, nullable=False)
    responsavel_id = db.Column(db.Integer, db.ForeignKey("responsavel.id"))
    # dono do sistema: vê o histórico de alterações; definido só pelo comando "flask definir-dono"
    dono = db.Column(db.Boolean, default=False, nullable=False, server_default=db.false())

    responsavel = db.relationship("Responsavel")

    SENHA_MINIMA = 8

    @property
    def is_active(self):
        return self.ativo

    def definir_senha(self, senha):
        self.senha_hash = generate_password_hash(senha)

    def confere_senha(self, senha):
        return check_password_hash(self.senha_hash, senha)


class RegistroAlteracao(db.Model):
    """Histórico: quem criou, alterou ou apagou o quê (visível só para o dono do sistema)."""

    id = db.Column(db.Integer, primary_key=True)
    quando = db.Column(db.DateTime, nullable=False, index=True)
    usuario_id = db.Column(db.Integer, index=True)
    usuario_nome = db.Column(db.String(120))
    acao = db.Column(db.String(20), nullable=False)  # criou | alterou | apagou | entrou
    tipo = db.Column(db.String(60), nullable=False)  # ex.: "Cadastro da empresa"
    objeto_id = db.Column(db.Integer)
    empresa_id = db.Column(db.Integer, index=True)
    empresa_nome = db.Column(db.String(200))
    detalhes = db.Column(db.Text)  # uma alteração por linha: "Campo: antes → depois"


class Alerta(db.Model):
    """Alerta pessoal: só quem criou vê; aparece a partir da data escolhida até ser concluído."""

    id = db.Column(db.Integer, primary_key=True)
    usuario_id = db.Column(db.Integer, db.ForeignKey("usuario.id"), nullable=False, index=True)
    texto = db.Column(db.String(500), nullable=False)
    data = db.Column(db.Date, nullable=False)
    hora = db.Column(db.Time)  # opcional: o alerta aparece a partir deste horário
    empresa_id = db.Column(db.Integer, db.ForeignKey("empresa.id"))
    criado_em = db.Column(db.DateTime, nullable=False)
    concluido_em = db.Column(db.DateTime)

    empresa = db.relationship("Empresa")
    usuario = db.relationship("Usuario")
    compartilhamentos = db.relationship("AlertaCompartilhamento", back_populates="alerta",
                                        cascade="all, delete-orphan")

    def compartilhamento_de(self, usuario_id):
        return next((c for c in self.compartilhamentos if c.usuario_id == usuario_id), None)

    def concluido_para(self, usuario_id):
        """Cada pessoa conclui o seu: quem criou, no próprio alerta; quem recebeu, no compartilhamento."""
        if self.usuario_id == usuario_id:
            return self.concluido_em
        c = self.compartilhamento_de(usuario_id)
        return c.concluido_em if c else None

    @property
    def momento(self):
        """Data e horário em que o alerta passa a aparecer (sem horário: início do dia)."""
        return datetime.combine(self.data, self.hora or datetime.min.time())

    @property
    def quando_rotulo(self):
        return self.data.strftime("%d/%m/%Y") + (self.hora.strftime(" %H:%M") if self.hora else "")


class AlertaCompartilhamento(db.Model):
    """Alerta compartilhado com outro usuário (só com quem o autor escolheu)."""

    __table_args__ = (db.UniqueConstraint("alerta_id", "usuario_id"),)

    id = db.Column(db.Integer, primary_key=True)
    alerta_id = db.Column(db.Integer, db.ForeignKey("alerta.id"), nullable=False, index=True)
    usuario_id = db.Column(db.Integer, db.ForeignKey("usuario.id"), nullable=False, index=True)
    concluido_em = db.Column(db.DateTime)  # cada pessoa marca o seu "concluído"

    alerta = db.relationship("Alerta", back_populates="compartilhamentos")
    usuario = db.relationship("Usuario")
