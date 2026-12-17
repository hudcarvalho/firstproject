"""LALUR para a ECF: completa o TXT do sistema contábil com os blocos M e N (dados fictícios)."""
from decimal import Decimal as D
from io import BytesIO

from app import ecf_lalur
from app.models import Empresa, LalurApuracao, LalurLancamento, LalurSaldoInicial, RegimeTributario, db

CNPJ = "11222333000181"


def _ecf_sem_lalur(cnpj=CNPJ):
    tri = [("01012025", "31032025", "T01"), ("01042025", "30062025", "T02"), ("01072025", "30092025", "T03"),
           ("01102025", "31122025", "T04")]
    linhas = [f"|0000|LECF|0012|{cnpj}|EMPRESA TESTE LTDA|0|0|||01012025|31122025|N||0|||", "|0001|0|",
              "|0010||N|1|T|01|RRRR|||||||", "|0990|4|", "|L001|0|", "|L100|1.01|Caixa|A|5|01|1|10,00|D|||10,00|D|",
              "|L990|3|", "|M001|0|"]
    linhas += [f"|M030|{a}|{b}|{t}|" for a, b, t in tri] + ["|M990|6|", "|N001|0|"]
    linhas += [f"|N030|{a}|{b}|{t}|" for a, b, t in tri] + ["|N990|6|", "|9001|0|", "|9900|0000|1|||", "|9990|3|",
                                                            "|9999|99|"]
    return ("\r\n".join(linhas) + "\r\n").encode("latin-1")


def _empresa(app, compensar=True, lancamento=True):
    with app.app_context():
        real = RegimeTributario.query.filter_by(nome="Lucro Real").one()
        e = Empresa(codigo="77", razao_social="EMPRESA TESTE LTDA", cnpj=CNPJ, regime=real)
        db.session.add(e)
        db.session.flush()
        db.session.add(LalurSaldoInicial(empresa_id=e.id, prejuizo_fiscal=D("50000"), base_negativa=D("40000")))
        for p, lucro in ((1, "-10000"), (2, "-5000"), (3, "100000"), (4, "20000")):
            a = LalurApuracao(empresa_id=e.id, ano=2025, periodo=p, lucro_antes=D(lucro), compensar=compensar,
                              aliquota_csll=D(9), irpj_deduzir=D("100") if p == 3 else D(0), csll_deduzir=0)
            db.session.add(a)
            db.session.flush()
            if p == 3 and lancamento:
                db.session.add(LalurLancamento(apuracao_id=a.id, tipo="adicao", tributo="ambos",
                                               descricao="Multas", valor=D("1000")))
        db.session.commit()
        return e.id


def _gerar(app, eid, conteudo=None):
    with app.app_context():
        return ecf_lalur.gerar(conteudo or _ecf_sem_lalur(), db.session.get(Empresa, eid)).decode("latin-1").splitlines()


def _linha(linhas, inicio, depois_de=None):
    i = linhas.index(depois_de) if depois_de else 0
    return next(l for l in linhas[i:] if l.startswith(inicio))


def test_blocos_m_e_n(app):
    eid = _empresa(app)
    ls = _gerar(app, eid)
    # Parte B: abertura (12.2024) e prejuízo do ano (2025)
    assert "|M010|12.2024|PREJUIZO FISCAL REF. 2024|31122024|1.000||I|50000,00|D||" in ls
    assert "|M010|12.2024|BASE NEGATIVA REF. 2024|31122024|1.003||C|40000,00|D||" in ls
    assert "|M010|2025|PREJUÍZO FISCAL DO EXERCÍCIO DE 2025|31122025|1.000||I|0|D||" in ls
    assert "|M010|2025|BASE NEGATIVA DO EXERCÍCIO DE 2025|31122025|1.003||C|0|D||" in ls
    # T01: prejuízo vai para a conta 2025 (M410) e a base sai negativa no bloco N
    t1 = "|M030|01012025|31032025|T01|"
    assert _linha(ls, "|M300|2|", t1) == "|M300|2|Lucro Líquido Antes do IRPJ|L||-10000,00||"
    assert _linha(ls, "|M410|", t1) == "|M410|2025|I|10000,00|PF||PREJUÍZO FISCAL DO 1° TRIMESTRE DE 2025|N|"
    assert _linha(ls, "|N630|1|", "|N030|01012025|31032025|T01|").endswith("|-10000,00|")
    # T03: lucro 100.000 + multa 1.000; CSLL entra como adição no IRPJ; compensação de 30% da conta mais antiga
    t3 = "|M030|01072025|30092025|T03|"
    csll = D("101000") - min(D("40000"), D("30300"))  # base da CSLL
    csll_devida = (csll * D("0.09")).quantize(D("0.01"))
    assert _linha(ls, "|M300|2|", t3) == f"|M300|2|Lucro Líquido Antes do IRPJ|L||{100000 - csll_devida:.2f}||".replace(".", ",")
    assert _linha(ls, "|M300|9|", t3) == f"|M300|9|Contribuição Social Sobre o Lucro Líquido - CSLL|A|4|{csll_devida:.2f}||".replace(".", ",")
    assert _linha(ls, "|M300|92.01|", t3).endswith("|A|4|1000,00||")
    assert _linha(ls, "|M300|173|", t3) == ("|M300|173|(-) Compensação de Prejuízos Fiscais de Períodos Anteriores - "
                                           "Atividades em Geral|P|1|30300,00|DEDUÇÃO DE PREJUÍZOS ACUMULADOS|")
    assert _linha(ls, "|M305|", t3) == "|M305|12.2024|30300,00|C|"
    assert _linha(ls, "|M300|175|", t3) == "|M300|175|LUCRO REAL|L||70700,00||"
    # T04: compensação usa o resto da 12.2024 (19.700) e depois a conta 2025
    t4 = "|M030|01102025|31122025|T04|"
    i = ls.index(t4)
    m305 = [l for l in ls[i:] if l.startswith("|M305|")]
    assert m305 == ["|M305|12.2024|6000,00|C|"]  # 30% de 20.000 cabe na 12.2024 (19.700)
    # bloco N do T03: 15% + adicional (sobre o que passa de 60.000) - IRRF
    n3 = "|N030|01072025|30092025|T03|"
    assert _linha(ls, "|N630|3|", n3).endswith("|10605,00|") and _linha(ls, "|N630|4|", n3).endswith("|1070,00|")
    assert _linha(ls, "|N630|20|", n3).endswith("|100,00|") and _linha(ls, "|N630|26|", n3).endswith("|11575,00|")
    assert _linha(ls, "|N670|21|", n3).endswith(f"|{csll_devida:.2f}|".replace(".", ","))
    # bloco 9 refeito
    from collections import Counter
    c = Counter(l.split("|")[1] for l in ls)
    assert all(int(l.split("|")[3]) == c[l.split("|")[2]] for l in ls if l.startswith("|9900|"))
    assert ls[-1] == f"|9999|{len(ls)}|" and _linha(ls, "|M990|") == f"|M990|{c['M001'] + sum(v for k, v in c.items() if k.startswith('M') and k != 'M001')}|"
    assert "|L100|1.01|Caixa|A|5|01|1|10,00|D|||10,00|D|" in ls  # o resto do arquivo não muda


def test_sem_compensacao_no_periodo(app):
    eid = _empresa(app, compensar=False, lancamento=False)
    ls = _gerar(app, eid)
    assert not [l for l in ls if l.startswith("|M305|")]
    assert _linha(ls, "|M300|173|", "|M030|01072025|30092025|T03|").endswith("|P|4|0||")


def test_erros_e_tela(client, app):
    eid = _empresa(app)
    import pytest
    with pytest.raises(ecf_lalur.ErroECF, match="CNPJ"):
        _gerar(app, eid, _ecf_sem_lalur("45997418000153"))
    with app.app_context():
        LalurApuracao.query.filter_by(empresa_id=eid, periodo=4).delete()
        db.session.commit()
    with pytest.raises(ecf_lalur.ErroECF, match="4º trimestre"):
        _gerar(app, eid)
    assert "Exportar LALUR para ECF" in client.get("/empresas").get_data(as_text=True)  # menu Ferramentas
    html = client.get("/ferramentas/ecf-lalur").get_data(as_text=True)
    assert "EMPRESA TESTE LTDA" in html and 'name="empresa"' in html
    assert f"/ferramentas/ecf-lalur?empresa={eid}" in client.get(f"/lalur/{eid}?ano=2025").get_data(as_text=True)
    r = client.post("/ferramentas/ecf-lalur", data={"empresa": eid, "arquivo": (BytesIO(_ecf_sem_lalur()), "ECF77.TXT")},
                    content_type="multipart/form-data")
    assert "4º trimestre" in r.get_data(as_text=True)


def test_download(client, app):
    eid = _empresa(app)
    r = client.post("/ferramentas/ecf-lalur", data={"empresa": eid, "arquivo": (BytesIO(_ecf_sem_lalur()), "ECF77.TXT")},
                    content_type="multipart/form-data")
    assert r.status_code == 200 and "ECF77_com_LALUR.txt" in r.headers["Content-Disposition"]
    assert b"|M300|175|LUCRO REAL|" in r.data


def test_confere_resultado_do_bloco_l(app):
    """Trimestre de prejuízo: o lucro do LALUR tem de bater com o resultado contábil (L300), senão o PVA recusa."""
    import pytest
    eid = _empresa(app)
    base = _ecf_sem_lalur().decode("latin-1")
    bloco_l = ("|L030|01012025|31032025|T01|\r\n|L300|3.01|Receitas|A|2|04|3|5000,00|C|\r\n"
               "|L300|3.02|Despesas|A|2|04|3|{desp}|D|\r\n|L990|")
    for desp, ok in (("15000,00", True), ("14999,97", False)):
        conteudo = base.replace("|L990|", bloco_l.format(desp=desp)).encode("latin-1")
        if ok:
            assert _gerar(app, eid, conteudo)
        else:
            with app.app_context(), pytest.raises(ecf_lalur.ErroECF, match="1º trimestre: LALUR -10.000,00"):
                ecf_lalur.gerar(conteudo, db.session.get(Empresa, eid))
