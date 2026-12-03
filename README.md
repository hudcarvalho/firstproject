# Controle de Rotina — Escritório Contábil

Sistema web para acompanhar a rotina dos clientes de um escritório contábil:
até quando cada empresa foi escriturada, quais obrigações ela tem e se estão em dia.

## Módulos

O sistema é organizado por **módulos** (áreas do escritório): **Contábil**, **Fiscal**,
**Departamento Pessoal** e **Paralegal**. Por enquanto só o **Contábil** está ativo;
os demais ficam ocultos até serem ativados em *Cadastros → Módulos*.

- O **cadastro do cliente** (dados, CNPJ, tributação) é único e compartilhado.
- Cada módulo tem, por empresa, o seu **responsável** e o seu **controle de andamento**
  (no Contábil, "Escriturada até"; no Fiscal, "Apurado até"; no DP, "Folha fechada até").
- **Obrigações** pertencem a um módulo, e a parametrização Obrigações × Tributação é feita
  por módulo. As obrigações de exemplo do Fiscal e do DP já vêm cadastradas, prontas para
  quando esses módulos forem ativados.
- As telas da rotina ficam sob o código do módulo (`/contabil/`, `/empresas/1/contabil`…);
  ao ativar outro módulo ele ganha o mesmo painel, tela da empresa e parametrização.
  Funcionalidades específicas de cada área podem ser acrescentadas depois sobre essa base.

## Funcionalidades

- **Página inicial**: a lista de **Clientes** (também no menu e no nome "Controle de Rotina").
- **Painel (por módulo)**, no menu do módulo (*Contábil → Painel*): lista das empresas ativas com tributação, responsável,
  "escriturada até" (com indicador de atraso) e quantidade de obrigações pendentes.
  Filtros por responsável (inclusive "sem responsável"), tributação e busca por nome/CNPJ.
- **Clientes (empresas)**: cadastro com razão social, nome fantasia, CNPJ (validado),
  inscrições, contato, **grupo econômico**, **tributação**, observações e, para cada módulo ativo,
  **responsável** e competência concluída. Na lista, clicar no título **Código** ordena do
  menor para o maior (de novo, do maior para o menor) e em **Razão social**, de A a Z (de novo,
  de Z a A); em **Escriturada até**, da competência mais antiga para a mais recente (de novo, o
  inverso), sempre com as sem data no fim (primeiro as "sem movimento", depois as em branco). O
  filtro "— em branco —" traz só as sem data e com movimento. A coluna **Escriturada até** mostra o mês/ano informado em cada empresa (em branco
  se ainda não foi preenchido) e tem filtro por competência e por **Sem movimento** (marcação
  feita na tela da empresa, junto de "Escriturada até", ou em Editar cadastro); ativas/inativas são escolhidas em
  **Mostrar**, acima da tabela. Nas telas da empresa (Contábil, Distribuição de Lucros, Editar
  cadastro), o botão **← Voltar aos clientes** retorna à lista com os mesmos filtros, ordem e
  posição da rolagem.
- **Tela da empresa**: situação de cada obrigação (última competência cumprida,
  competência esperada, em dia/pendente), atualização rápida da escrituração,
  registro de cumprimento de obrigações, histórico e **observações** (particularidades da
  empresa, editáveis na própria tela).
- **Parametrização**:
  - Obrigações (nome, periodicidade, esfera, dia de vencimento, ativa/inativa);
  - Obrigações × Tributação (grade para marcar quais obrigações cada regime exige);
  - Regimes tributários;
  - Responsáveis;
  - Módulos (ativar/desativar e nome do controle de andamento);
  - Usuários.
- **Login**: todo acesso exige usuário e senha (ver "Usuários e acesso").
- **Distribuição de Lucros** (aba na tela da empresa, ao lado de Contábil): sócios
  (nome, CPF/CNPJ validados e % de quotas, com soma dos ativos) com cadastro, inativação e reativação; grade com os 12 meses por
  sócio, total anual por sócio, total por mês e total geral, com seleção do ano.
- **Exportar distribuição de lucros (Excel)** (*Contábil → Exportar distribuição de lucros*, ou
  botão "Exportar Excel" na aba do cliente): escolhe ano e meses e baixa uma planilha .xlsx com
  uma linha por sócio e mês: CODIGO, RAZÃO SOCIAL, CNPJ, Nome do sócio, Sócio CPF/CNPJ,
  Distribuição e REF. (mês/ano).
- **LALUR** (aba na tela da empresa, só para o **Lucro Real**): apuração trimestral (ou anual)
  com lucro líquido antes do IRPJ/CSLL, adições e exclusões (para IRPJ, CSLL ou ambos, com
  sugestões de descrição), compensação de prejuízo fiscal / base negativa limitada a 30% do lucro
  ajustado, IRPJ 15% + adicional de 10% sobre o que passar de R$ 20.000,00/mês, CSLL (alíquota
  editável, padrão 9%) e deduções de retenções/antecipações. Parte B com saldos de abertura e
  saldos de prejuízo fiscal e base negativa encadeados automaticamente período a período; ao final,
  o **lucro líquido do período** (lucro antes do IRPJ/CSLL menos IRPJ e CSLL devidos); resumo
  do ano com todos os trimestres lado a lado. Exporta em **PDF** e **Excel** todos os períodos
  apurados do exercício ou um período só (barra "Exportar" no resumo e botões na tela do período).
  No Excel, o cálculo vem em **fórmulas** (com a explicação de cada uma ao lado): dados informados em
  amarelo, adições/exclusões somadas da aba própria, alíquotas e limites na aba "Parâmetros" e saldos
  da Parte B encadeados entre as colunas.
- **Lucro por grupo econômico** (*Contábil → Lucro por grupo econômico*, ou o atalho na lista de
  clientes ao filtrar um grupo): para o grupo e o ano escolhidos, lista as empresas ativas do Lucro Real
  (inclusive Lucro Real Trimestral) com o lucro
  antes do IRPJ/CSLL informado no LALUR em cada trimestre (1º a 4º TRI), total por empresa e total do
  grupo; exporta em **Excel** (com fórmulas de soma) e **PDF**.
- **Converter PDF em Excel** (*Ferramentas → Converter PDF em Excel*): envia um PDF (até 10 MB e
  150 páginas) e baixa a planilha .xlsx. Modo "Layout da página" (todo o texto, colunas pelo
  alinhamento — balancetes, razões, demonstrativos) ou "Somente tabelas com linhas/bordas"; valores
  1.234,56 / (1.234,56) / 1.234,56- viram números; opção de uma aba por página. O arquivo não fica
  guardado. Só PDFs com texto (escaneados precisam de OCR antes). Usa a biblioteca `pdfplumber`.
  No modo **Automático**, o **extrato mensal do Itaú** é reconhecido e sai organizado: aba *Resumo*
  (saldos, entradas e saídas calculados × impressos pelo banco, e movimentação por tipo), aba
  *Extrato* (data, histórico, favorecido/remetente, tipo, entrada, saída, saldo por fórmula e, no fim
  de cada dia, o saldo do banco — conta corrente + aplicação automática — com "Confere") e aba
  *Investimentos CDB* (carteira com rendimento e IR/IOF estimado). As movimentações internas da
  aplicação automática não entram como lançamento. O extrato **Mensal / Por Período do Bradesco**
  também é reconhecido: mesmas abas, com a coluna Dcto., o complemento (remetente/destinatário) como
  favorecido, conferência com o saldo impresso em cada linha e abas *Invest Fácil* (saldos diários) e
  *Últimos lançamentos* (posteriores ao período).
  Também são reconhecidos o extrato do **Santander** (app Santander Empresas: lançamentos do mais novo
  para o mais antigo são postos em ordem cronológica e conferidos linha a linha; saldo anterior calculado
  a partir do lançamento mais antigo) e o extrato da **Stone** enviado em **planilha** (.xls/.xlsx
  exportado pela Stone: a tarifa de cada movimentação vira uma linha própria "Tarifa Stone" para o saldo
  conferir com o "Saldo depois" da Stone).
  Do Itaú, além do extrato mensal, é reconhecido o **"Lançamentos do período"** do Itaú Empresas
  (Data, Lançamentos, Razão Social, CNPJ/CPF, Valor, Saldo): textos quebrados em até três linhas são
  remontados, a razão social e o CNPJ/CPF viram o favorecido e a conferência usa o "SALDO TOTAL
  DISPONÍVEL DIA" de cada dia.
  Também o outro formato do Itaú "lançamentos período" (colunas data | lançamentos | ag/origem |
  valor | saldo, com datas "02 / set" e linhas de mês), conferido com o saldo total disponível do dia.
  O **extrato por período da Caixa** (Internet Banking) também é reconhecido: valores e saldos com
  C/D (D = devedor, negativo), conferência linha a linha, adquirente e bandeira dos recebimentos de
  cartão por extenso (ex.: "CIEL MS CD" → "Cielo · Maestro (débito)") e os "Lançamentos do Dia" em
  aba própria.
  Também são reconhecidos o **Banco do Brasil** (extrato de conta corrente, com o favorecido da
  linha de detalhe), o **C6 Bank** (exportado pelo app, conferido com o saldo do dia), o **Nubank PJ**
  (totais por dia e saldo do dia; o rendimento líquido do resumo vira um lançamento no fim do
  período), o **Safra** (lançamentos agrupados por dia, do mais novo ao mais antigo, com os saldos da
  Poupança Plus em aba própria) e o **BMP** (Extrato Geral, com tipo, favorecido/DOC e ID da
  transação). PDFs com estrutura danificada são regravados automaticamente antes da leitura.
  O **Resumo da Folha de Pagamento** (relatório mensal da folha, por CNPJ e competência) sai em
  três abas: *Eventos* (seção Folha/Férias/Rescisão, vencimento ou desconto, código, descrição,
  referência e valor — uma linha por evento, com filtro), *Totais* (soma dos eventos por seção
  conferida com os totais impressos no relatório e com o total geral de vencimentos e descontos)
  e *Resumo geral* (INSS, FGTS, IRRF, totais, funcionários e provisões). Vários resumos enviados
  juntos (ex.: CNPJs ou meses diferentes) ficam em abas com a competência e o final do CNPJ.
- **Acesso por responsável**: administradores (Cadastros → Usuários → "Administrador") veem e
  alteram tudo. Os demais usuários veem só as empresas em que o Responsável vinculado ao seu
  usuário é o responsável (lista de clientes, Obrigações, Distribuição, LALUR, quotas, painel e
  relatórios); não cadastram empresas nem trocam o responsável. Sem responsável vinculado, não veem
  nenhuma empresa.
- **Quotas do IRPJ/CSLL** (*Contábil → Quotas do IRPJ/CSLL (LALUR)*): na apuração de cada período
  do LALUR informa-se se o imposto foi pago em quota única, 2 ou 3 quotas. A tela de quotas filtra
  por ano, período, número de quotas e envio ao cliente. Todo dia 10 do mês de vencimento, um
  lembrete aparece no topo do sistema e só some quando a quota é marcada como enviada.
- **Obrigações** (menu ao lado de Clientes): todos os clientes ativos em formato de planilha
  (CÓDIGO, EMPRESA, CNPJ, TRIBUTAÇÃO, DEFIS, ECD, ECF, IBGE, OBSERVAÇÃO), por ano. As datas e a
  observação são digitadas direto na tabela e salvas ao sair do campo; filtros por código, nome,
  CNPJ e tributação e exportação em Excel no mesmo formato.
  **Importar recibos**: PDFs ou .zip com os recibos da DEFIS, ECD, ECF e o comprovante do IBGE
  (inclusive impresso sem texto) — o sistema identifica pelo conteúdo a declaração, a empresa
  (CNPJ) e a data da entrega, mostra a prévia e grava a data no ano da entrega.
- **Converter Excel em TXT** (*Ferramentas → Converter Excel em TXT*): planilha de lançamentos
  (Data | conta débito | conta crédito | Lançamento | Valor | Participante) vira o TXT de importação
  `sequência,data,débito,crédito,valor,código,histórico,,participante` (ex.:
  `1,02/01/2026,571,858,22.84,1006,IOF,,0`), com o código (padrão 1006) editável na tela.
- **Importação de clientes** (*Cadastros → Importar clientes*, administradores): lê planilhas
  .xls, .xlsx ou .csv com as colunas Código, Nome/Razão social, CNPJ, Regime, Responsável,
  Grupo econômico e Observações. Para empresas já cadastradas, permite manter, atualizar só o
  grupo econômico ou atualizar tudo; opcionalmente não cadastra as novas. Mostra uma prévia
  antes de gravar; não duplica CNPJs já cadastrados; responsável "NOVO" fica em branco; cria os
  responsáveis que não existirem; interpreta o regime (em mudanças como
  "SIMPLES/ PRESUMIDO EM 2026" vale o último) e usa "A definir" quando não dá para saber,
  guardando o texto original nas observações.

Na primeira execução o banco é criado com os regimes (Simples Nacional, Lucro
Presumido, Lucro Real, MEI, Imune/Isenta) e as obrigações, todos editáveis pelas telas.
No módulo Contábil:

| Tributação | Obrigações |
|---|---|
| Lucro Real (e Lucro Real Trimestral) | ECD e ECF (anuais); IRPJ e CSLL (trimestrais) |
| Lucro Presumido | ECD e ECF (anuais) |
| Simples Nacional | ECD e DEFIS (anuais) |

IRPJ e CSLL são marcadas como **recolhimento de imposto**: ao registrar, o sistema pede a
forma de pagamento (quota única ou parcelado), o valor do imposto e, se parcelado, o valor da
quota. Obrigações trimestrais ficam registradas no último mês do trimestre e as anuais em
dezembro, qualquer que seja o mês informado.

### Como a situação "em dia / pendente" é calculada

Para cada obrigação, conforme a periodicidade, o sistema considera a última
competência já encerrada na data de hoje:

| Periodicidade | Competência esperada |
|---|---|
| Mensal | mês anterior |
| Trimestral | último mês do trimestre anterior (03, 06, 09, 12) |
| Anual | dezembro do ano anterior |
| Eventual | não controla |

Se a última competência registrada for igual ou posterior à esperada, a obrigação está em dia.

## Como rodar

Pré-requisito: [Python 3.10+](https://www.python.org/downloads/) (no Windows, marque
"Add Python to PATH" na instalação).

### Jeito mais simples

- **Windows**: dê dois cliques em `iniciar.bat`.
- **Linux/macOS**: execute `./iniciar.sh`.

Na primeira vez ele prepara o ambiente e instala as dependências (leva alguns minutos). Depois
é só abrir o endereço que aparece na janela, por exemplo `http://127.0.0.1:8000`.
**Deixe a janela aberta** enquanto o sistema estiver em uso.

### Manualmente

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows  (Linux/macOS: source .venv/bin/activate)
pip install -r requirements.txt
python serve.py                    # servidor de produção, porta 8000
```

Para desenvolvimento, `python run.py` sobe em modo debug em http://127.0.0.1:5000.

## Usuários e acesso

- No **primeiro acesso** o sistema pede para criar o **administrador**.
- O administrador cadastra os demais em *Cadastros → Usuários*. Cada usuário pode ser ligado a
  um **Responsável**, o que habilita o atalho **Minhas empresas** no menu do módulo.
- Perfis:
  - **Administrador**: tudo, inclusive parametrização (obrigações, matriz), regimes,
    responsáveis, módulos e usuários.
  - **Usuário**: painel, clientes, registro de obrigações e atualização da escrituração;
    vê a parametrização, mas não altera.
- Cada um troca a própria senha no menu com o seu nome (canto superior direito).
- Após 5 senhas erradas seguidas, o login daquele e-mail fica bloqueado por 10 minutos.
- **Esqueceu a senha do administrador?** No computador onde o sistema roda:

  ```bash
  flask --app run redefinir-senha email@do.admin      # pede a nova senha
  flask --app run criar-admin                          # cria outro administrador
  ```

## Usar na rede do escritório

1. Escolha um computador que fique ligado durante o expediente e rode `iniciar.bat` nele.
2. A janela mostra o endereço na rede, por exemplo `http://192.168.0.10:8000`.
   Os colegas acessam esse endereço pelo navegador.
3. Se não abrir nos outros computadores, libere a porta **8000** no Firewall do Windows
   (na primeira execução o Windows costuma perguntar — escolha "Permitir" em rede privada).
4. Para o endereço não mudar, peça para fixar o IP desse computador no roteador.
5. **Backup**: os dados ficam em `instance/controle.db`. Copie esse arquivo regularmente
   (e guarde também `instance/secret_key`).

## Hospedar na internet

### Grátis: PythonAnywhere

O plano gratuito (Beginner) do [PythonAnywhere](https://www.pythonanywhere.com) roda o
sistema com os dados guardados no próprio servidor. Limitações: o site precisa ser
**renovado uma vez por mês** (um clique na aba *Web*), o endereço é
`https://SEUUSUARIO.pythonanywhere.com` e há 512 MB de espaço (o sistema usa ~75 MB).

1. Crie a conta **Beginner** em pythonanywhere.com.
2. Na aba **Web**: *Add a new web app → Next → Manual configuration → Python 3.13*
   (ou a versão mais nova oferecida) → *Next*.
3. Na aba **Consoles**, abra um **Bash** e rode:

   ```bash
   git clone https://github.com/hudcarvalho/firstproject.git
   cd firstproject
   bash deploy/pythonanywhere_setup.sh
   ```

   O script instala tudo, pede os dados do **administrador** (criado antes de o site ir ao
   ar) e configura o arquivo WSGI. No fim ele mostra os valores para conferir na aba Web.
4. Na aba **Web**, preencha **Virtualenv** e **Static files** como o script indicou, ligue
   **Force HTTPS** e clique em **Reload**.
5. Acesse `https://SEUUSUARIO.pythonanywhere.com` e entre com o administrador.

**Manutenção**
- Todo mês: aba *Web* → botão para estender o prazo do site.
- Backup: aba *Files* → baixe `firstproject/instance/controle.db`.
- Atualizações: automáticas (veja abaixo). Se precisar publicar pelo console:
  `cd ~/firstproject && git fetch && git reset --hard origin/main && bash deploy/pythonanywhere_setup.sh`,
  depois **Reload** na aba *Web* (os dados em `instance/` não são afetados).

**Publicação automática (GitHub Actions)**

A cada atualização da `main`, o workflow `.github/workflows/deploy.yml` roda os testes e, se
passarem, envia os arquivos alterados ao PythonAnywhere pela API, recarrega o site e confere se
ele voltou ao ar (`/saude`). As migrações do banco rodam sozinhas ao recarregar.

Configuração (uma vez):
1. No PythonAnywhere: *Account → API token → Create a new API token* e copie o token.
2. No GitHub: *Settings → Secrets and variables → Actions → New repository secret*:
   - `PA_USERNAME` = seu usuário do PythonAnywhere
   - `PA_API_TOKEN` = o token copiado
3. (Conta na região europeia: crie também a *variable* `PA_HOST` = `eu.pythonanywhere.com`.)

Para publicar manualmente: aba *Actions → Testes e publicação → Run workflow*.
Se uma atualização mudar o `requirements.txt`, a publicação automática para e pede o comando
de console acima (uma vez), porque as novas dependências precisam ser instaladas no servidor.

### Pago: Render

O repositório já traz o arquivo `render.yaml` para o [Render](https://render.com):

1. Crie uma conta no Render e conecte o GitHub.
2. *New → Blueprint* e selecione este repositório. Ele cria o site e um banco PostgreSQL.
3. Ao final, abra o endereço `https://….onrender.com` e faça o primeiro acesso.

Os planos (`plan:`) do `render.yaml` podem ser ajustados no painel do Render; há custo mensal.
Em outras hospedagens, basta configurar:

| Variável | Valor |
|---|---|
| `DATABASE_URL` | URL do PostgreSQL (`postgres://…`) |
| `SECRET_KEY` | texto aleatório longo |
| `COOKIE_SECURE` | `1` (site com HTTPS) |
| `PROXY_FIX` | `1` (atrás do proxy da hospedagem) |
| `PORT` | normalmente definido pela hospedagem |

e usar `python serve.py` como comando de inicialização. O endereço `/saude` responde `ok`
para monitoramento.

## Banco de dados e migrações

A estrutura do banco é criada e atualizada automaticamente ao iniciar, pelas migrações em
`migrations/` (Alembic). Assim, atualizar o sistema **não apaga os dados**.

- Bancos criados pela versão com módulos (antes do login) são aproveitados automaticamente.
- Bancos da primeira versão (sem módulos) não são compatíveis: apague `instance/controle.db`.

Para desenvolvedores, ao alterar `app/models.py`:

```bash
flask --app run db migrate -m "descrição"   # gera a migração em migrations/versions
python run.py                               # aplica ao iniciar
```

## Testes

```bash
pip install -r requirements-dev.txt
python -m pytest
```

## Estrutura

```
app/
  __init__.py      # criação do app, configuração e preparo do banco
  auth.py          # login, primeiro acesso, senhas, usuários e permissões
  cli.py           # comandos criar-admin e redefinir-senha
  models.py        # Modulo, Empresa, EmpresaModulo, RegimeTributario, Obrigacao,
                   # Responsavel, Entrega, Usuario, Socio, DistribuicaoLucro, GrupoEconomico
  competencia.py   # utilitários de competência e validação de CNPJ
  routes.py        # telas
  seed.py          # dados iniciais
  templates/       # HTML (Bootstrap 5, servido localmente em static/vendor)
migrations/        # migrações do banco (Alembic)
tests/
serve.py           # servidor de produção (Waitress)
run.py             # servidor de desenvolvimento
iniciar.bat / iniciar.sh
render.yaml        # hospedagem no Render
```
