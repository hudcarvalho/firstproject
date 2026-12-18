"""Transferência de saldos de participantes (clientes/fornecedores) para o participante "estourado".

Empresas sem controle de clientes e fornecedores: o fiscal lança as notas em cada participante, mas a baixa dos
recebimentos/pagamentos é feita num participante só (ex.: 219 - CLIENTES/FORNECEDORES DIVERSOS). Os demais ficam com
saldo em aberto e esse fica com saldo invertido ("estourado").

Lê o balancete em PDF do sistema contábil (Conta | Classificação | Nome | Saldo anterior | Débito | Crédito | Saldo
atual; saldo entre parênteses = invertido) e gera o TXT de importação que zera todos os participantes de cada conta
contra o participante principal, na data final do balancete. Uma linha por lado do lançamento, no layout:

    sequência,data,débito,crédito,valor,código,histórico,,participante

Ex.: 1,31/12/2025,148,,132.14,1006,TRANSFERENCIA DE SALDO - FORNECEDOR X,,289554   (débito no fornecedor)
     2,31/12/2025,,148,132.14,1006,TRANSFERENCIA DE SALDO - FORNECEDOR X,,219      (crédito no principal)

Primeiro saem todas as linhas de débito e depois as de crédito de cada conta (como no arquivo-modelo do escritório).
O participante é o número do fim da classificação, sem os zeros à esquerda (01.1.2.01.000073324 -> 73324).
"""
import re
from dataclasses import dataclass
from decimal import Decimal
from io import BytesIO

from .excel_txt import FORMATOS_HISTORICO, formatar_historico, formatar_valor

CODIGO_PADRAO = "1006"
HISTORICO = "TRANSFERENCIA DE SALDO - {nome}"
MAX_PAGINAS = 300
ZERO = Decimal("0")

_CONTA = re.compile(r"^(\d+)\s+(\d{2}(?:\.\d+){3}\.(\d+))\s*(.*)$")
_PERIODO = re.compile(r"de\s+(\d{2}/\d{2}/\d{4})\s+a\s+(\d{2}/\d{2}/\d{4})")
_NUM = set("0123456789.,()-")


class ErroBalancete(Exception):
    pass


@dataclass
class Participante:
    conta: str
    classificacao: str
    codigo: str
    nome: str
    saldo: Decimal          # saldo atual como no balancete: positivo = natureza normal da conta, negativo = invertido

    @property
    def devedor(self):
        """Saldo em termos de débito: positivo = saldo devedor, negativo = credor."""
        return self.saldo if self.classificacao.startswith("01") else -self.saldo


def _valor(t):
    negativo = t.startswith("(") or t.endswith(")")
    t = t.strip("()-")
    if not re.fullmatch(r"[\d.]*\d,\d\d", t):
        return None
    v = Decimal(t.replace(".", "").replace(",", "."))
    return -v if negativo else v


def _colunas(palavras):
    """x da borda direita de cada coluna de valores, pelo cabeçalho (valores alinhados à direita)."""
    cab = {}
    for i, w in enumerate(palavras):
        t = w["text"]
        if t == "anterior" and i and palavras[i - 1]["text"] == "Saldo":
            cab["anterior"] = w["x1"]
            cab["inicio"] = palavras[i - 1]["x0"] - 60  # valores maiores começam antes do título da coluna
        elif t == "Débito":
            cab["debito"] = w["x1"]
        elif t == "Crédito":
            cab["credito"] = w["x1"]
        elif t == "atual" and i and palavras[i - 1]["text"] == "Saldo":
            cab["atual"] = w["x1"]
    return cab if {"anterior", "debito", "credito", "atual"} <= cab.keys() else None


def ler_balancete(conteudo):
    """PDF do balancete -> (data final 'DD/MM/AAAA' ou None, [Participante])."""
    import pdfplumber
    participantes, data_final = [], None
    try:
        pdf = pdfplumber.open(BytesIO(conteudo))
    except Exception:
        raise ErroBalancete("Não foi possível abrir o PDF.")
    with pdf:
        if len(pdf.pages) > MAX_PAGINAS:
            raise ErroBalancete(f"O PDF tem {len(pdf.pages)} páginas; o limite é {MAX_PAGINAS}.")
        for pagina in pdf.pages:
            palavras = pagina.extract_words()
            if data_final is None:
                m = _PERIODO.search(" ".join(w["text"] for w in palavras[:40]))
                if m:
                    data_final = m[2]
            cab = _colunas(palavras)
            if not cab:
                continue
            # agrupa os caracteres por linha; nomes compridos invadem a coluna do saldo anterior, então na área dos
            # valores só números ficam nos valores — as letras voltam para o nome
            linhas = {}
            for c in pagina.chars:
                linhas.setdefault(round(c["top"]), []).append(c)
            atual, topo_anterior = None, None
            for topo in sorted(linhas):
                nome, fim, numeros = "", None, []
                for c in sorted(linhas[topo], key=lambda c: c["x0"]):
                    if c["text"] in _NUM and c["x0"] >= cab["inicio"]:
                        numeros.append(c)
                        continue
                    if fim is not None and c["x0"] - fim > 1.2:
                        nome += " "
                    nome += c["text"]
                    fim = c["x1"]
                m = _CONTA.match(nome.strip())
                if m:
                    atual = {"conta": m[1], "classificacao": m[2], "codigo": str(int(m[3])), "nome": m[4],
                             "saldo": None}
                    participantes.append(atual)
                elif atual is None or topo - topo_anterior > 16:
                    atual = None  # cabeçalho/rodapé
                    continue
                else:
                    atual["nome"] += " " + nome.strip()  # nome quebrado em duas linhas
                topo_anterior = topo
                tokens = []
                for c in numeros:
                    if tokens and c["x0"] - tokens[-1][-1]["x1"] < 2.5:
                        tokens[-1].append(c)
                    else:
                        tokens.append([c])
                for t in tokens:
                    # o saldo atual é a última coluna (nunca invadida pelo nome)
                    if abs(t[-1]["x1"] - cab["atual"]) < abs(t[-1]["x1"] - cab["credito"]):
                        atual["saldo"] = _valor("".join(c["text"] for c in t))
    saida = []
    for p in participantes:
        if p["saldo"] is None:
            raise ErroBalancete(f"Não consegui ler o saldo atual do participante {p['codigo']} ({p['nome'][:40]}) "
                                f"da conta {p['conta']}.")
        p["nome"] = re.sub(r"\s+", " ", p["nome"]).strip()
        saida.append(Participante(**p))
    if not saida:
        raise ErroBalancete("Não encontrei participantes no PDF. Envie o balancete do sistema contábil com as colunas "
                            "Conta, Classificação, Nome, Saldo anterior, Débito, Crédito e Saldo atual.")
    return data_final, saida


def principal_sugerido(participantes):
    """O participante com o maior saldo invertido (o "estourado")."""
    invertidos = [p for p in participantes if p.saldo < 0]
    return min(invertidos, key=lambda p: p.saldo) if invertidos else None


FORMATOS = {**FORMATOS_HISTORICO, "manter": "Como está no balancete"}


def _historico(nome, formato="manter"):
    return formatar_historico(HISTORICO.format(nome=nome), formato).replace(",", ".")  # vírgula separa os campos


def montar(participantes, data, codigo=CODIGO_PADRAO, principais=None, formato="manter"):
    """Lançamentos por conta: [(conta, principal, [participantes zerados])] e as linhas do TXT."""
    principais = principais or {}
    contas = {}
    for p in participantes:
        contas.setdefault(p.conta, []).append(p)
    resumo, linhas = [], []
    for conta, lista in contas.items():
        escolhido = principais.get(conta)
        if escolhido:
            principal = next((p for p in lista if p.codigo == escolhido), None)
            if principal is None:
                raise ErroBalancete(f"O participante {escolhido} não aparece na conta {conta} do balancete.")
        else:
            principal = principal_sugerido(lista)
            if principal is None:
                raise ErroBalancete(f"Na conta {conta} nenhum participante está com saldo invertido; informe o "
                                    "participante principal.")
        zerar = [p for p in lista if p is not principal and p.saldo != 0]
        debitos, creditos = [], []
        for p in zerar:
            valor = formatar_valor(p.saldo)
            hist = _historico(p.nome, formato)
            if p.devedor > 0:   # saldo devedor: credita o participante e debita o principal
                debitos.append((conta, "", valor, hist, principal.codigo))
                creditos.append(("", conta, valor, hist, p.codigo))
            else:               # saldo credor: debita o participante e credita o principal
                debitos.append((conta, "", valor, hist, p.codigo))
                creditos.append(("", conta, valor, hist, principal.codigo))
        for deb, cred, valor, hist, part in debitos + creditos:
            linhas.append(f"{len(linhas) + 1},{data},{deb},{cred},{valor},{codigo},{hist},,{part}")
        final = sum((p.saldo for p in lista), ZERO)
        resumo.append({"conta": conta, "principal": principal, "zerados": len(zerar), "saldo_final": final,
                       "participantes": len(lista)})
    return resumo, linhas


def gerar(conteudo, codigo=CODIGO_PADRAO, data=None, principal=None, formato="manter"):
    """PDF do balancete -> (TXT em bytes, resumo). `principal` vale para todas as contas do balancete."""
    data_balancete, participantes = ler_balancete(conteudo)
    data = data or data_balancete
    if not data:
        raise ErroBalancete("Não encontrei a data final do balancete; informe a data do lançamento.")
    principais = {p.conta: principal for p in participantes} if principal else None
    resumo, linhas = montar(participantes, data, codigo, principais, formato)
    if not linhas:
        raise ErroBalancete("Não há saldos para transferir: todos os participantes já estão zerados.")
    texto = "".join(l + "\r\n" for l in linhas)
    return texto.encode("cp1252", errors="replace"), resumo
