"""Atualizar dados cadastrais dos clientes a partir de planilha (ex.: exportação do sistema contábil).

Só atualiza clientes que JÁ existem, localizados pelo CNPJ/CPF: nunca cria nem inativa empresa.
Campos: nome fantasia, inscrição estadual e municipal, endereço completo (logradouro, número,
complemento, bairro, cidade e CEP), e-mail e telefone. Célula vazia na planilha não apaga o que
já está no cadastro. As demais colunas da planilha são ignoradas.
"""
import re
from dataclasses import dataclass, field

from .competencia import so_digitos
from .importacao import _normalizar, ler_abas
from .models import Empresa

# campo do cadastro -> rótulo (na ordem da prévia)
CAMPOS = {
    "nome_fantasia": "Nome fantasia",
    "inscricao_estadual": "Inscrição estadual",
    "inscricao_municipal": "Inscrição municipal",
    "endereco": "Endereço",
    "numero": "Número",
    "complemento": "Complemento",
    "bairro": "Bairro",
    "cidade": "Cidade",
    "cep": "CEP",
    "email": "E-mail",
    "telefone": "Telefone",
}
GRUPOS = {  # o que a pessoa escolhe atualizar -> campos
    "nome_fantasia": ("nome_fantasia",),
    "inscricoes": ("inscricao_estadual", "inscricao_municipal"),
    "endereco": ("endereco", "numero", "complemento", "bairro", "cidade", "cep"),
    "email": ("email",),
    "telefone": ("telefone",),
}
ROTULOS_GRUPOS = {"nome_fantasia": "Nome fantasia", "inscricoes": "Inscrição estadual e municipal",
                  "endereco": "Endereço completo (endereço, número, complemento, bairro, cidade e CEP)",
                  "email": "E-mail", "telefone": "Telefone (e celular)"}
TAMANHOS = {"nome_fantasia": 200, "inscricao_estadual": 30, "inscricao_municipal": 30, "endereco": 200,
            "numero": 20, "complemento": 100, "bairro": 100, "cidade": 100, "cep": 9, "email": 120, "telefone": 60}

# cabeçalho normalizado -> coluna lida
CABECALHOS = {
    "cnpj": "cnpj", "cnpj/cpf": "cnpj", "cpf/cnpj": "cnpj", "documento": "cnpj",
    "codigo": "codigo", "cod": "codigo",
    "nome fantasia": "nome_fantasia", "fantasia": "nome_fantasia",
    "inscricao estadual": "inscricao_estadual", "ie": "inscricao_estadual",
    "inscricao municipal": "inscricao_municipal", "im": "inscricao_municipal", "ccm": "inscricao_municipal",
    "logradouro": "tipo_logradouro", "tipo de logradouro": "tipo_logradouro",
    "endereco": "endereco", "rua": "endereco",
    "numero": "numero", "nº": "numero", "no": "numero",
    "complemento": "complemento", "bairro": "bairro", "cidade": "cidade", "municipio": "cidade", "cep": "cep",
    "e-mail": "email", "email": "email",
    "ddd": "ddd", "telefone": "telefone", "fone": "telefone",
    "ddd celular": "ddd_celular", "celular": "celular",
}


def _limpar(valor):
    t = re.sub(r"\s+", " ", str(valor or "")).strip()
    if re.fullmatch(r"\d+\.0", t):  # número lido do Excel
        t = t[:-2]
    return "" if re.fullmatch(r"[-–\s.()/]*", t) else t


def _remontar(linhas):
    """CSV com quebra de linha dentro de um campo (sem aspas) parte o registro em várias linhas:
    junta as linhas até completar o número de colunas do cabeçalho."""
    if not linhas:
        return []
    n = len(linhas[0])
    saida, buf = [linhas[0]], None
    for linha in linhas[1:]:
        if buf is None:
            buf = list(linha) if linha else None
        elif linha:
            buf[-1] += "\n" + str(linha[0])
            buf += linha[1:]
        if buf is not None and len(buf) >= n:
            saida.append(buf)
            buf = None
    return saida


def _mapa(cabecalho):
    mapa = {}
    for i, c in enumerate(cabecalho):
        campo = CABECALHOS.get(_normalizar(c))
        if campo and campo not in mapa:
            mapa[campo] = i
    return mapa


def _telefone(ddd, numero):
    numero = _limpar(numero)
    if not re.search(r"\d{4}", numero):
        return ""
    ddd = so_digitos(ddd)
    return f"({ddd}) {numero}" if ddd else numero


def _valores(reg, mapa):
    """Linha da planilha -> {campo do cadastro: valor} (só o que veio preenchido)."""
    def pega(c):
        return _limpar(reg[mapa[c]]) if c in mapa and mapa[c] < len(reg) else ""

    v = {c: pega(c) for c in ("nome_fantasia", "inscricao_estadual", "inscricao_municipal", "numero",
                              "complemento", "bairro", "cidade")}
    tipo, rua = pega("tipo_logradouro"), pega("endereco")
    if rua and tipo and _normalizar(tipo) not in ("outros", "outro") and not _normalizar(rua).startswith(_normalizar(tipo)):
        rua = f"{tipo.upper() if rua.isupper() else tipo} {rua}"
    v["endereco"] = rua
    cep = so_digitos(pega("cep"))
    v["cep"] = f"{cep[:5]}-{cep[5:]}" if len(cep) == 8 else ""
    v["email"] = pega("email").lower()
    fones = [f for f in (_telefone(pega("ddd"), pega("telefone")), _telefone(pega("ddd_celular"), pega("celular"))) if f]
    v["telefone"] = " / ".join(dict.fromkeys(fones))
    return {c: x[:TAMANHOS[c]] for c, x in v.items() if x}


@dataclass
class Alteracao:
    empresa: Empresa
    mudancas: dict  # campo -> (atual, novo)
    observacao: str = ""


@dataclass
class Previa:
    alteracoes: list = field(default_factory=list)   # clientes com algo a atualizar
    sem_mudanca: int = 0                              # cadastrados, já iguais à planilha
    nao_cadastrados: int = 0                          # linhas da planilha sem cliente no sistema
    sem_documento: int = 0
    total_linhas: int = 0

    def contagem_por_grupo(self):
        return {g: sum(1 for a in self.alteracoes if any(c in a.mudancas for c in campos))
                for g, campos in GRUPOS.items()}


def _abas_csv(conteudo):
    """CSV com o separador escolhido pelo cabeçalho (o mais frequente entre ; , e tabulação)."""
    import csv
    import io
    for codificacao in ("utf-8-sig", "cp1252"):
        try:
            texto = conteudo.decode(codificacao)
            break
        except UnicodeDecodeError:
            continue
    primeira = texto.split("\n", 1)[0]
    separador = max(";,\t", key=primeira.count)
    return {"CSV": list(csv.reader(io.StringIO(texto, newline=""), delimiter=separador))}


def ler(conteudo, extensao):
    """Planilha -> (linhas [cabeçalho, registros…], mapa de colunas) da primeira aba com CNPJ."""
    abas = _abas_csv(conteudo) if extensao == ".csv" else ler_abas(conteudo, extensao)
    for linhas in abas.values():
        for k, linha in enumerate(linhas[:30]):  # o cabeçalho pode não estar na 1ª linha
            mapa = _mapa(linha)
            if "cnpj" in mapa and len(mapa) >= 3:
                return _remontar([list(l) for l in linhas[k:]]), mapa
    return None, None


def analisar(linhas, mapa):
    previa = Previa(total_linhas=len(linhas) - 1)
    por_doc = {}
    for reg in linhas[1:]:
        doc = so_digitos(reg[mapa["cnpj"]] if mapa["cnpj"] < len(reg) else "")
        if not doc:
            previa.sem_documento += 1
            continue
        por_doc.setdefault(doc, []).append(reg)
    empresas = {e.cnpj: e for e in Empresa.query}
    for doc, regs in por_doc.items():
        e = empresas.get(doc) or empresas.get(doc.zfill(14))
        if e is None:
            previa.nao_cadastrados += 1
            continue
        obs = ""
        if len(regs) > 1:
            # CNPJ repetido na planilha: a linha com o mesmo código do cadastro; senão, a mais completa
            codigo = (e.codigo or "").strip()
            iguais = [r for r in regs if "codigo" in mapa and _limpar(r[mapa["codigo"]]) == codigo and codigo]
            reg = iguais[0] if iguais else max(reversed(regs), key=lambda r: len(_valores(r, mapa)))
            usado = _limpar(reg[mapa["codigo"]]) if "codigo" in mapa else ""
            obs = f"CNPJ aparece {len(regs)} vezes na planilha; usada a linha" + (f" de código {usado}" if usado else "") + "."
        else:
            reg = regs[0]
        mudancas = {}
        valores = _valores(reg, mapa)
        for campo in CAMPOS:  # na ordem natural do cadastro
            if campo not in valores:
                continue
            novo, atual = valores[campo], getattr(e, campo) or ""
            if novo != atual:
                mudancas[campo] = (atual, novo)
        if mudancas:
            previa.alteracoes.append(Alteracao(e, mudancas, obs))
        else:
            previa.sem_mudanca += 1
    previa.alteracoes.sort(key=lambda a: a.empresa.razao_social.lower())
    return previa


def aplicar(previa, grupos, so_vazios=False):
    """Grava as alterações dos grupos escolhidos. `so_vazios`: só preenche o que está em branco."""
    campos = {c for g in grupos for c in GRUPOS.get(g, ())}
    empresas = campos_alterados = 0
    for a in previa.alteracoes:
        mudou = False
        for campo, (atual, novo) in a.mudancas.items():
            if campo in campos and (not so_vazios or not atual):
                setattr(a.empresa, campo, novo)
                campos_alterados += 1
                mudou = True
        empresas += mudou
    return {"empresas": empresas, "campos": campos_alterados}
