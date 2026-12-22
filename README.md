# Fundamentos B3

Banco de dados com os balanços de todas as companhias abertas do Brasil desde 2010, montado a partir dos
dados oficiais da CVM e guardando **quando cada número ficou público**. Com ele, dá para perguntar "o que
se sabia sobre cada empresa em uma data qualquer" e testar estratégias de investimento sem olhar o futuro e
sem viés de sobrevivência.

**Página com os resultados:** [nunes144.github.io/fundamentos-b3](https://nunes144.github.io/fundamentos-b3/)

> Projeto de estudo. Nada aqui é recomendação de investimento.

## O problema que o projeto resolve

No projeto anterior ([assistente-carteira](https://github.com/nunes144/assistente-carteira)), as ações
foram escolhidas entre as grandes de hoje: como elas sobreviveram e cresceram, o backtest parece melhor do
que seria na época (viés de sobrevivência). Para um teste honesto, é preciso:

- **todas as empresas**, inclusive as que faliram ou saíram da bolsa;
- **a data em que cada número ficou público:** o balanço de dezembro só sai em março;
- **todas as versões:** empresas corrigem balanços antigos, e o teste precisa usar a versão que existia na
  data, não a corrigida depois.

São milhões de linhas, de vários anos e versões, que precisam ser cruzadas por empresa, data e conta
contábil. Por isso, um banco de dados.

## Regras do projeto

1. **Só fonte oficial vira número:** balanços e formulários da CVM, preços da B3, Selic do Banco Central.
2. **Nada de olhar o futuro:** toda consulta usa só o que estava público na data.
3. **O código confere os dados:** cada carga passa por testes (ex.: ativo = passivo + patrimônio líquido).

## Planejamento

| Fase | Conteúdo | Situação |
|---|---|---|
| 1 | Baixar os balanços da CVM (DFP e ITR, 2010 em diante), criar o banco e explorar os documentos | feita |
| 2 | Carregar as demonstrações (balanço, resultado, caixa) em tabelas organizadas | feita |
| 3 | Conferências de qualidade dos dados | feita |
| 4 | Consultas "point-in-time": o que se sabia em cada data | feita |
| 5 | Indicadores (margem, ROE, endividamento) e múltiplos com os preços da B3 | feita |
| 6 | Backtest de estratégias (valor, qualidade) sem viés de sobrevivência, com dividendos | feita |
| 7 | Painel do analista (app local) e página pública com os resultados | feita |

## Fase 1: dados da CVM

```powershell
python src/baixar_cvm.py      # baixa os zips de DFP (anual) e ITR (trimestral) desde 2010
python src/explorar_cvm.py    # cria o banco data/fundamentos.duckdb e explora os documentos com SQL
```

Os CSV da CVM vêm em codificações diferentes (a maioria no padrão do Windows, cp1252) e não usam aspas
para delimitar campos (há contas como `"Swaps" não realizados`). O download padroniza tudo em UTF-8, e a
leitura trata aspas como texto comum.

| Dado | Fonte |
|---|---|
| Balanços anuais (DFP) e trimestrais (ITR) de todas as companhias abertas | **CVM**, Portal de Dados Abertos (dados.cvm.gov.br) |

**O que os dados mostraram (dez/2026):**

- **1.228 companhias** entregaram balanços desde 2010; **572 (47%) pararam de entregar** antes de 2026
  (saíram da bolsa, fecharam o capital, foram compradas ou faliram). Um teste só com as empresas de hoje
  ignora quase metade delas.
- **Os números demoram para ficar públicos:** o balanço anual sai, na mediana, **82 dias** depois de 31/12
  (90% em até 94 dias); o trimestral, **43 dias** (mediana) depois do fim do trimestre (90% em até 47).
- **Correções são comuns:** 3.149 balanços anuais e 4.435 trimestrais foram reapresentados (até a 9ª versão).
  Algumas vieram anos depois: o balanço de 2011 do Itaú Unibanco teve uma 2ª versão entregue em 2020.
- **Limitação da fonte:** os arquivos de demonstrações da CVM trazem **só a versão mais recente** de cada
  balanço (0 de 445 documentos de 2025 com mais de uma versão). O índice registra a data de todas as
  versões, mas os números das versões antigas não estão nos arquivos.
- **Nem toda companhia aberta tem ações negociadas:** algumas são registradas na CVM só para emitir dívida.
  O filtro pelas ações com preço na B3 entra na Fase 5.

**Tecnologia:** [DuckDB](https://duckdb.org), um banco de dados SQL que roda dentro do Python, sem
servidor, guardado num único arquivo; lê os CSV da CVM direto com SQL.

## Fase 2: as demonstrações no banco

```powershell
python src/carregar_demonstracoes.py   # cria as tabelas balancos e contas (cerca de 1,5 minuto)
```

| Tabela | Uma linha por... | Linhas |
|---|---|---|
| `documentos` | versão de balanço entregue à CVM (Fase 1) | — |
| `balancos` | balanço (empresa + anual/trimestral + data), com a data da 1ª e da última versão | 42.846 |
| `contas` | número de um balanço (ex.: receita da empresa X no 2º tri de 2023), em reais | 11,38 milhões |

**Decisões.** Usa o balanço consolidado (a empresa com as controladas); o individual entra só quando não há
consolidado. Todos os valores em reais (a CVM informa parte deles em milhares). Só entra o exercício atual
de cada balanço: a coluna de comparação com o ano anterior é descartada, porque o mesmo número já vem no
balanço anterior. Na DRE trimestral ficam o trimestre e o acumulado do ano, com as datas de início e fim. Linhas
repetidas idênticas entram uma vez só: alguns arquivos da CVM trazem a mesma demonstração copiada até 4
vezes (cerca de 30 mil linhas, concentradas em 2022 a 2024).

**Conferências.**
- 99,99% dos balanços do índice têm números carregados (faltam 5 de 42.846).
- Em 100% dos balanços, a versão dos números é a última versão do índice: confirma que a CVM guarda só os
  números da versão mais recente.
- **Tamanho da limitação das versões:** 20% dos balanços anuais e 10% dos trimestrais foram corrigidos
  depois da 1ª versão; corrigidos mais de 90 dias depois, 4,0% dos anuais (437) e 2,2% dos trimestrais (715).
  Para esses, o número que temos pode não ser o que o mercado viu na época.
- Exemplo, Embraer em 2025 (R$ milhões): ativo total 71.092; patrimônio líquido 20.975; receita 41.883;
  resultado antes do financeiro e dos tributos 3.348; lucro 1.992.

## Fase 3: qualidade dos dados

```powershell
python src/conferir_qualidade.py      # cria a tabela problemas (menos de 1 minuto)
python src/investigar_duplicados.py   # investigação: de onde vêm os números repetidos
```

Cada balanço passa por 8 testes em SQL. Um **erro** tira o balanço das fases seguintes; um **aviso** fica
registrado, mas o balanço é usado.

| Teste | Gravidade | Balanços |
|---|---|---|
| A mesma conta aparece com valores diferentes no mesmo balanço | erro | 25 |
| Consolidado e individual no mesmo balanço | erro | 0 |
| Entregue antes do fim do período (data impossível) | erro | 2 |
| Ativo total diferente do passivo total (que inclui o patrimônio líquido), tolerância de 0,1% | erro | 7 |
| Falta o ativo total ou o passivo total | erro | 7 |
| Receita de janeiro a setembro diferente da soma dos 3 trimestres (tolerância de 1%) | aviso | 662 |
| Ativo total 500 vezes maior ou menor que a mediana da empresa (escala trocada) | aviso | 727 |
| Balanço anual sem demonstração do resultado | aviso | 10 |

**Resultado:** 97,9% dos balanços anuais e 96,3% dos trimestrais aprovados sem ressalva; **reprovados: 17
anuais (0,2%) e 24 trimestrais (0,1%)**. A Embraer passou em todos (64 balanços, 1 aviso).

**O que a investigação ensinou.** Na primeira rodada, 115 balanços foram reprovados por números repetidos.
Olhando o arquivo original da CVM, a causa era a demonstração inteira gravada até 4 vezes, com os mesmos
valores: 111 balanços tinham só cópias idênticas, e 22 tinham conflitos de verdade (a mesma conta com
valores diferentes). A carga passou a guardar uma cópia só, e o teste passou a reprovar apenas os conflitos.
Os erros restantes são reais: passivo total informado como zero (BR Partners, CESP), balanço "entregue"
antes do fim do trimestre (Athena Saúde) e, sobretudo, securitizadoras e holdings sem ações na bolsa, que
saem de qualquer forma no filtro da Fase 5.

## Fase 4: a "máquina do tempo" (point-in-time)

```powershell
python src/montar_point_in_time.py    # tabelas e consulta conhecido_em, com o teste de não olhar o futuro
```

A consulta `conhecido_em(data, regra)` devolve, para cada empresa, **só o que estava público na data**: o
último balanço divulgado (ativo total, caixa, empréstimos, patrimônio líquido) e a receita, o EBIT e o lucro
dos **últimos 12 meses**. Exemplo de uso em SQL:

```sql
SELECT empresa, receita_12m, lucro_12m, patrimonio_liquido
FROM conhecido_em(DATE '2020-02-01', 'normal')
ORDER BY receita_12m DESC
LIMIT 10;
```

**Como funciona.**
- **Trimestres a partir do acumulado.** Os balanços trimestrais informam o resultado acumulado no ano; o
  código separa cada trimestre (2º = junho − março, 4º = ano − setembro) e soma os 4 últimos. Cada
  trimestre só vale a partir da data em que o último documento usado na conta ficou público.
- **Duas regras de versão:** `normal` (o número vale a partir da 1ª versão do balanço) e `conservadora` (só a
  partir da última versão, cujos números temos).
- **Só balanços aprovados na Fase 3**, e empresas cujo último balanço tem mais de 15 meses saem da consulta
  (pararam de divulgar): elas aparecem enquanto existiam e somem depois.
- **Teste automático de não olhar o futuro:** para 5 datas e as 2 regras, o código apaga tudo o que foi
  divulgado depois da data, remonta as tabelas só com o que sobrou e confere que a resposta é idêntica.
  **Resultado: 10 de 10 OK.**

**O que a máquina do tempo mostra.**

- **Embraer, antes e depois do balanço anual de 2024** (divulgado em 27/02/2025): em 20/02/2025, o último
  balanço conhecido era o de setembro de 2024, com receita de 12 meses de R$ 31,4 bilhões e lucro de
  R$ 2,7 bilhões; em 06/03/2025, já era o de dezembro, com receita de R$ 35,4 bilhões e lucro de
  R$ 1,9 bilhão. Um teste que usasse o balanço de dezembro já em fevereiro estaria olhando o futuro.
- **O viés de sobrevivência, ano a ano:** das 675 empresas com balanço conhecido em janeiro de 2012,
  **324 (48%) já não divulgam hoje**; em 2016, 251 de 642 (39%).

| Início de | Empresas conhecidas | Com receita de 12 meses | Já não divulgam hoje |
|---|---|---|---|
| 2012 | 675 | 0 | 324 |
| 2014 | 655 | 614 | 286 |
| 2016 | 642 | 606 | 251 |
| 2018 | 620 | 584 | 206 |
| 2020 | 627 | 583 | 184 |
| 2022 | 754 | 625 | 176 |
| 2024 | 733 | 688 | 103 |
| 2026 | 715 | 678 | 33 |

  Em janeiro de 2012 ainda não há 12 meses completos, provavelmente porque os dados abertos não trazem os
  balanços trimestrais de 2010 (são 33 arquivos de índice, e não 34): sem o acumulado até setembro de 2010,
  o 4º trimestre de 2010 não pode ser separado. Os testes de estratégia começam em 2013.
- **Bancos e financeiras** usam outro plano de contas da CVM: o patrimônio líquido está na conta 2.05, 2.07
  ou 2.08 (141 empresas), não na 2.03, e o lucro pode estar na 3.09 ou na 3.13. Por isso o patrimônio e o
  lucro são buscados pelo **nome** da conta de nível 2 ("Patrimônio Líquido", "Lucro/Prejuízo ... do
  Período"), e esses balanços ficam marcados como `plano_financeiro`. As somas de 12 meses são feitas em
  decimal exato, para o resultado não variar de uma execução para outra.
- **Normal × conservadora** em 30/06/2020: de 627 empresas, 25 têm um balanço diferente como "último
  conhecido" e 36 têm lucro de 12 meses diferente (6%). É o tamanho do efeito das correções tardias, que
  será medido no backtest.

## Fase 5: preços, número de ações e indicadores

```powershell
python src/baixar_b3_fca.py             # cotações da B3 (COTAHIST), cadastro (FCA) e formulário de referência (FRE)
python src/carregar_precos_cadastro.py  # tabela cotacoes e cadastros brutos
python src/explorar_fre.py              # explora o FRE e guarda as tabelas brutas de capital social
python src/montar_acoes.py              # ponte empresa-ação e número de ações de cada balanço
python src/montar_indicadores.py        # valor de mercado e indicadores, com o teste de não olhar o futuro
```

| Dado | Fonte |
|---|---|
| Preço de fechamento, volume e número de distribuição de cada ação, todo pregão desde 2010 | **B3**, cotações históricas (COTAHIST) |
| Códigos de negociação de cada empresa (a ponte CNPJ ↔ ação) | **CVM**, formulário cadastral (FCA) |
| Número de ações de 2020 em diante | **CVM**, composição do capital dos balanços (DFP/ITR) |
| Número de ações de 2010 a 2019 e ações em tesouraria | **CVM**, formulário de referência (FRE) |

A consulta `indicadores_em(data, regra)` devolve, para cada empresa com ação negociada na data, **só com o
que estava público**: valor de mercado, volume médio diário e os indicadores abaixo.

```sql
SELECT empresa, valor_mercado / 1e9 AS valor_mercado_bi, pl, pvp, roe
FROM indicadores_em(DATE '2016-01-10', 'normal')
WHERE alerta IS NULL
ORDER BY valor_mercado DESC
LIMIT 10;
```

| Indicador | Fórmula |
|---|---|
| Valor de mercado | ações ON em circulação × preço ON + ações PN × preço PN |
| P/L | valor de mercado ÷ lucro 12 meses |
| P/VP | valor de mercado ÷ patrimônio líquido |
| EV/EBIT | (valor de mercado + dívida líquida) ÷ EBIT 12 meses |
| ROE | lucro 12 meses ÷ patrimônio líquido |
| Margens EBIT e líquida | EBIT ou lucro 12 meses ÷ receita 12 meses |
| Dívida líquida ÷ patrimônio | (empréstimos de curto e longo prazo − caixa) ÷ patrimônio |

Múltiplos só com denominador positivo (P/L de empresa com prejuízo fica vazio). Em bancos, dívida líquida,
EV/EBIT e margem EBIT ficam vazios.

**O que deu trabalho (e como cada problema apareceu nos dados).** O valor de mercado parece uma conta
simples, preço × número de ações, mas cada parte escondia um problema. Todos foram achados por auditorias
que procuram números impossíveis, investigados com scripts que só leem o banco
(`investigar_indicadores.py`, `investigar_valor_mercado.py`, `investigar_contagem.py`) e corrigidos com uma regra explicada no código.

1. **A ponte empresa ↔ ação estava incompleta.** O FCA não traz todos os códigos (faltavam VALE5, AMBV4,
   SUZB5...). O código ISIN de cada papel tem o código do emissor nas posições 3 a 6 (BR**VALE**ACNPA3):
   papéis do mesmo emissor de uma empresa da ponte entram também. Ganho: 55 códigos de 43 empresas.
2. **O número de ações vem em unidades ou em milhares, sem aviso.** A hipótese de que segue a escala do
   balanço foi **rejeitada**: nos balanços "em milhares", só 34,5% davam P/VP plausível lendo o número de
   ações em milhares. A regra adotada usa o próprio P/VP: as duas leituras diferem 1.000 vezes e a faixa
   plausível (0,1 a 20) cobre só 200 vezes, então no máximo uma cabe. O FRE, por sua vez, informa sempre
   em unidades: quando o balanço está em milhares, o FRE é exatamente 1.000 vezes maior em 4.455 casos, e
   o contrário aparece em 2.
3. **Bancos com P/VP de 0,2.** Era o plano de contas financeiro (Fase 4). Depois da correção: Itaú com
   P/VP 2,1 e ROE 20%; Bradesco com P/VP 0,8 e ROE 13,5%.
4. **Antes de 2020 não existe número de ações nos balanços.** A composição do capital só aparece nos dados
   abertos em 2020. Para 2010 a 2019, o número vem do FRE (cerca de 90% dos balanços de 2012 a 2019): o capital
   integralizado (nunca o autorizado) menos a tesouraria, do FRE mais recente **cuja versão já tinha sido
   entregue antes da 1ª versão do balanço**. Como o arquivo traz só a última versão do FRE, vale a data
   de entrega dessa versão. Validação: de 2020 em diante, o FRE bate com o balanço (ou com ele × 1.000)
   em 81% dos casos.
5. **Desdobramentos e grupamentos.** Num grupamento de 50 para 1, o preço sobe 50 vezes de um pregão para
   o outro, mas o número de ações só cai no documento seguinte. A soma da bolsa chegou a **R$ 106,8
   trilhões** em 2018. A investigação achou Kepler Weber (50:1), Santander (55:1), Banco da Amazônia
   (100:1). A correção usa um campo da B3 que separa evento de notícia: o **número de distribuição**, que
   muda quando a ação fica "ex" algum direito. Salto de preço acima de 25% **com** mudança de
   distribuição é evento (de 16 a 51 por ano), e o número de ações é ajustado pelo inverso do salto. Se o
   evento cai entre a data do balanço e a sua entrega, o código verifica se o número informado já mudou:
   82 balanços informaram o número de antes do evento e 10 o de depois (como a Magazine Luiza, que
   desdobrou 4 para 1 em outubro de 2020 e informou o número novo no balanço de setembro).
6. **Contagens velhas.** Número de ações com mais de 24 meses não é usado.
7. **A contagem de antes do IPO.** Antes de abrir o capital, a empresa tem poucas ações (a Auren informava
   1.000, a Smartfit 23 mil); no IPO emite centenas de milhões, sem salto de preço. Até sair o primeiro
   balanço depois da oferta, o valor de mercado ficava perto de zero. Quem achou foi a auditoria de
   dividendos da Fase 6 (a Auren aparecia pagando 861.558% num mês). Regra: uma contagem com data anterior
   ao primeiro pregão da empresa na B3 não é usada, e a empresa fica sem valor de mercado por 1 a 4 meses.
8. **Números impossíveis.** A coluna `alerta` marca, e o backtest deixa de fora:
   - **P/VP acima de 100**: quase sempre um número errado no documento original, como os 5 trilhões de
     ações da Ampla num FRE entregue em 2017;
   - **volume diário acima de 50% do valor de mercado**: a empresa inteira trocaria de mãos a cada dois
     pregões, por um mês. A mediana do universo é 0,45% e 99% das linhas ficam abaixo de 9,3%: o que passa
     de 50% é valor de mercado errado (Recrusul, Viver, Ecorodovias em 2021).

   **P/VP baixo não é alerta.** A primeira tentativa marcou P/VP abaixo de 0,1, e a investigação mostrou
   que isso tirava do universo empresas reais em crise: Oi (valia R$ 1,3 bi com R$ 24,5 bi de patrimônio),
   Americanas, Hapvida, Metalúrgica Gerdau. Tirar justamente as ações que despencaram seria viés de
   sobrevivência. A regra foi trocada pela do giro, que separa erro de crise: essas empresas giravam de 2%
   a 8% do valor por dia.

**Resultado: o tamanho da bolsa no tempo** (empresas com indicadores no começo de cada ano, sem as linhas
com alerta):

| Ano | Empresas | Valor de mercado total (R$ tri) | Maior empresa (R$ bi) | P/L mediano | P/VP mediano |
|---|---|---|---|---|---|
| 2013 | 218 | 1,93 | 261 | 13,6 | 1,44 |
| 2015 | 223 | 1,92 | 258 | 10,1 | 1,03 |
| 2016 | 215 | 1,61 | 268 | 8,8 | 0,70 |
| 2018 | 250 | 3,07 | 339 | 15,4 | 1,38 |
| 2020 | 253 | 4,55 | 408 | 17,4 | 2,08 |
| 2021 | 281 | 5,02 | 523 | 16,3 | 1,93 |
| 2022 | 309 | 4,13 | 406 | 8,5 | 1,47 |
| 2024 | 298 | 4,39 | 501 | 10,6 | 1,22 |
| 2026 | 277 | 4,49 | 414 | 8,8 | 1,04 |

A curva conta a história conhecida: a bolsa encolhe na recessão de 2015 e 2016 (P/VP mediano de 0,70),
cresce até o pico de 2021 e recua em 2022.

**Conferências.**
- Embraer em 30/12/2025: 707,7 milhões de ações em circulação a R$ 88,60, valor de mercado de
  **R$ 62,7 bilhões**, P/L 35,3, P/VP 2,98.
- As 10 maiores em 30/11/2026: Petrobras, Itaú, Ambev, Vale, WEG, Bradesco, Itaúsa, Axia, Vivo e Sabesp.
- **Teste de não olhar o futuro**, também com preços, eventos e número de ações: **10 de 10 OK**.

**Limitações conhecidas.**
- Alguns papéis negociados ainda ficam fora da ponte (CSNA3, BPAC11, KROT3, CMIN3...): o FCA não os liga a
  um CNPJ e o emissor do ISIN não resolve. Essas empresas não entram no backtest.
- Logo depois do IPO, o patrimônio do último balanço também é de antes da oferta: o P/VP fica alto até o
  balanço seguinte (ex.: Track & Field no começo de 2021).
- O número de ações do FRE pode ter até 24 meses; entre a entrega e o balanço seguinte, emissões de ações
  que não passam por um salto de preço (aumentos de capital, recompras) não aparecem.
- Vale com P/L de 422 em novembro de 2026: a conferir com o resultado divulgado pela empresa.

## Fase 6: backtest

```powershell
python src/montar_dividendos.py   # dividendos e JCP pagos por trimestre, da demonstração dos fluxos de caixa
python src/backtest.py            # tudo (de 5 a 15 minutos, quase todo no cálculo dos indicadores)
python src/backtest.py --reusar   # reaproveita os indicadores já calculados (1 a 3 minutos)
```

**Como funciona.** No último pregão de cada mês, de janeiro de 2013 a dezembro de 2026 (167 meses):

1. a consulta `indicadores_em` da Fase 5 dá o que se sabia de cada empresa **naquele dia**;
2. o **universo** são as empresas sem alerta e com volume médio de pelo menos R$ 1 milhão por dia (de 106
   a 212 empresas por mês), incluindo as que depois faliram ou saíram da bolsa;
3. cada carteira tem o **melhor quinto** do universo, com peso igual (de 17 a 41 ações):

| Carteira | Critério |
|---|---|
| Valor | menor EV/EBIT |
| Qualidade | maior ROE |
| Valor + qualidade | menor soma das posições nos dois rankings (a "fórmula mágica", adaptada) |

4. retorno do mês = **retorno de preço + dividendos**:
   - preço: fechamento da classe mais negociada, ajustado por desdobramentos e grupamentos; ação que para
     de negociar fica com o último preço (falência entra como perda);
   - dividendos: o que a empresa pagou no trimestre (dividendos + JCP), dividido por 3 e pelo valor de
     mercado no começo do mês;
5. custo de 0,5% sobre a parte da carteira trocada no mês.

Referências: o universo com peso igual e com peso por valor de mercado (calculados do mesmo jeito), o
**BOVA11** (fundo que replica o Ibovespa, cotação da B3) e a **Selic** acumulada no mês (Banco Central,
série 4390 do SGS).

**De onde vêm os dividendos.** Os preços da B3 não incluem dividendos. A fonte é a **demonstração dos
fluxos de caixa** (DFC) de cada balanço, já carregada na Fase 2: nas atividades de financiamento (contas
6.03), as linhas cujo nome fala em dividendo ou juros sobre capital próprio. Ficam de fora dividendos
**recebidos** e os pagos a acionistas **não controladores** (sócios das controladas), e uma subconta não é
somada junto com a conta de cima. Como a DFC é acumulada no ano, o trimestre é a diferença entre dois
balanços. Dividendo é **medida de retorno, não critério de escolha**: pode vir de um balanço divulgado
depois do mês (o dinheiro foi pago naquele trimestre) sem que a decisão de compra olhe o futuro.

Conferência: os números contam a história de cada empresa. A Petrobras não pagou nada de 2015 a 2017 e
pagou R$ 194 bi em 2022; a Vale suspendeu os dividendos em 2019, depois de Brumadinho, e pagou R$ 73 bi em
2021; o Itaú pagou menos em 2020, com o limite do Banco Central na pandemia. O rendimento de dividendos do
universo ficou em 5,0% ao ano na média de 2014 a 2025.

**Resultado** (regra normal, sem viés, depois dos custos, **com dividendos**):

| Carteira | Retorno ao ano | Volatilidade | Maior queda | Sharpe |
|---|---|---|---|---|
| **Valor** | **14,2%** | 25,1% | 40,9% | **0,28** |
| Valor + qualidade | 10,7% | 22,9% | 48,7% | 0,15 |
| Selic | 10,0% | 1,1% | 0% | — |
| Qualidade | 7,7% | 21,3% | 36,1% | 0,01 |
| BOVA11 (Ibovespa) | 7,6% | 21,5% | 37,7% | 0,01 |
| Universo, peso por valor de mercado | 6,7% | 20,6% | 36,1% | −0,04 |
| Universo, peso igual | 4,7% | 24,5% | 42,3% | −0,07 |

**Quanto vem dos dividendos** (retorno ao ano):

| Carteira | Só preço | Com dividendos | Dividendos ao ano |
|---|---|---|---|
| Valor | 7,2% | 14,2% | 6,4% |
| Valor + qualidade | 3,8% | 10,7% | 6,5% |
| Qualidade | 2,1% | 7,7% | 5,4% |
| Universo, peso por valor de mercado | 1,8% | 6,7% | 4,7% |
| Universo, peso igual | 1,1% | 4,7% | 3,5% |

**A vantagem sobre o universo é real ou sorte?** Diferença mensal contra o universo com peso igual (a
referência certa, porque as carteiras também têm peso igual):

| Carteira | Vantagem média ao ano | Estatística t | Meses ganhando | Anos ganhando |
|---|---|---|---|---|
| **Valor** | **+8,8 p.p.** | **3,51** | 63% | 12 de 14 |
| Valor + qualidade | +5,2 p.p. | 2,08 | 61% | 8 de 14 |
| Qualidade | +2,0 p.p. | 0,84 | 54% | 9 de 14 |

**Os dois efeitos que motivaram o projeto** (retorno ao ano, pontos percentuais):

| Carteira | Viés de sobrevivência (só empresas vivas hoje − honesta) | Correções tardias (normal − conservadora) |
|---|---|---|
| Valor | 0,0 | −0,1 |
| Valor + qualidade | +1,8 | −0,2 |
| Qualidade | +0,6 | +0,5 |
| Universo, peso igual | +1,6 | 0,0 |

**Conferências.**
- **O universo se comporta como a bolsa de verdade.** Com dividendos, o BOVA11 rendeu em média só 1,1
  ponto ao ano a mais que o universo com peso por valor de mercado (sem dividendos eram 5,9 pontos), e a
  diferença ficou entre −2 e +2 pontos em 8 dos 14 anos. O que sobra vem da composição: o Ibovespa pesa
  as ações pela liquidez, não pelo valor de mercado total.
- **Auditoria dos dividendos:** os maiores rendimentos de um mês mostraram o erro da contagem de antes do
  IPO (Fase 5, item 7). Depois da correção, os maiores são casos reais, como a Syn em 2021, que vendeu
  ativos e devolveu o dinheiro aos acionistas.
- **Auditoria dos maiores retornos mensais de preço:** nos 15 maiores (de +111% a +292%), o maior salto de
  um pregão para o outro foi de 2,8 vezes, sem mudança no número de distribuição. São movimentos reais
  (Ambipar em 2024, Casas Bahia em 2025, empresas em recuperação judicial), não grupamentos esquecidos.
- Só de 0 a 11 ações por ano pararam de negociar no meio do mês.

**Conclusões.**
1. **Valor (EV/EBIT baixo) ganhou do universo por 8,8 pontos ao ano, com estatística t de 3,5**, em 12 de 14
   anos. Os dividendos aumentaram a vantagem (era 6,3 pontos só com preço): ações baratas pagam mais.
2. **Valor foi a única carteira que ganhou da Selic com folga** (14,2% contra 10,0% ao ano), mas com quedas
   de até 41% no caminho. A combinação valor + qualidade ficou perto da Selic; qualidade sozinha (ROE) não
   mostrou vantagem.
3. **De 2013 a 2026, a bolsa brasileira rendeu menos que a Selic, com muito mais risco:** o BOVA11 rendeu
   7,6% ao ano, contra 10,0% da Selic.
4. **O viés de sobrevivência e as correções tardias são pequenos neste universo** (até 1,8 e 0,5 ponto ao
   ano). Explicações prováveis, ainda não medidas: o filtro de liquidez já tira boa parte das empresas que
   estão morrendo, e parte das saídas da bolsa é por compra, com prêmio, e não por falência.
5. **Os erros de dados aparecem nas auditorias, não no resultado final.** Uma contagem de ações errada fez
   o universo com peso igual render 73% ao ano. O número absurdo levou à causa (Fase 5, itens 7 e 8).

**Limitações.**
- **Data do dividendo:** a DFC registra quando o dinheiro foi pago, não a data "ex" (quando o preço cai).
  No total de vários anos isso se compensa, mas mês a mês há erro, e quem vende entre as duas datas fica
  sem o dividendo no cálculo.
- **Holdings** (Metalúrgica Gerdau, Simpar): a DFC consolidada pode incluir dividendos que as controladas
  pagam a outros sócios.
- **Contagens antigas do FRE com volume baixo** escapam do alerta de giro: Aliansce e Enauta em 2013 e 2014
  aparecem com valor de mercado perto de zero e dividendos de 15% a 32% ao mês (6 meses, num universo de
  cerca de 110 empresas).
- **O 4º trimestre de 2026** ainda não tem balanço: os dividendos dos últimos meses estão subestimados.
- **Três estratégias testadas:** com mais de um teste, a chance de uma delas parecer boa por sorte aumenta.
  A estatística t de 3,5 do valor passa com folga mesmo com essa correção (o limite fica perto de 2,4).
- **Uma só escolha de parâmetros** (quinto do universo, R$ 1 milhão por dia, rebalanceamento mensal, custo
  de 0,5%): outras escolhas podem dar outros números.
- **Execução no fechamento do dia da formação**, com o preço usado também no sinal: um investidor real
  operaria um pouco depois.
- Empresas fora da ponte empresa-ação (como CSN e BTG) não entram.

## Fase 7: painel do analista

```powershell
pip install streamlit                # uma vez
streamlit run src/painel.py          # painel local: abre em http://localhost:8501
python src/exportar_painel.py        # exporta os dados da página pública (docs/dados.js)
```

Duas formas de ver o banco, com **as mesmas consultas** (`src/consultas_painel.py`), para mostrarem sempre os
mesmos números:

| | Painel local (Streamlit) | Página pública (GitHub Pages) |
|---|---|---|
| Onde | no computador, lendo o banco direto | [nunes144.github.io/fundamentos-b3](https://nunes144.github.io/fundamentos-b3/) |
| Datas | qualquer fim de mês desde 2013, nas duas regras de versão | a data mais recente |
| Para quê | explorar e conferir | mostrar o projeto |

As quatro partes:

- **Ficha da empresa:** os indicadores na data, qual era o último balanço conhecido e quando saiu, o histórico
  mês a mês (cada ponto só com o que se sabia naquele dia), os dividendos por ano e as passagens pelas carteiras.
- **Triagem:** o universo da data com os indicadores e a posição de cada empresa nos rankings de valor, qualidade
  e valor + qualidade, com o mesmo desempate do backtest, e a coluna "entra em", que diz em quais carteiras a
  empresa estaria. No painel local, com filtro de liquidez e exportação para CSV.
- **Backtest:** as curvas de R$ 1 investido em 2013 (com dividendos ou só preço), o resumo, a estatística t, os
  dois efeitos e o retorno ano a ano.
- **Carteira atual:** as carteiras valor, valor + qualidade e qualidade mais recentes, com o **motivo** de cada
  ação (posição em EV/EBIT e em ROE) e o que entrou e saiu em relação ao mês anterior.

**Por que mostrar o motivo.** O princípio do projeto é que o modelo sugere, o código confere e o analista
decide. A carteira é a saída de uma regra, não uma recomendação, e o motivo permite questioná-la: em dezembro de
2026, a CVC estava em 3º lugar em valor (EV/EBIT de 2,6) e em 156º de 168 em qualidade (ROE de −64%), barata
porque dá prejuízo. É o tipo de caso que a carteira valor + qualidade tenta evitar.

**Conferências.** A triagem escolhe exatamente as mesmas ações das carteiras do backtest (testado em várias
datas), e a página pública mostra os mesmos números do README (valor com 14,2% ao ano e estatística t de 3,51).

**A página pública.** O banco tem vários GB e não vai para o GitHub. `exportar_painel.py` grava em
`docs/dados.js` só o que a página mostra (backtest, carteiras, triagem e a ficha das empresas do universo), e o
GitHub Pages publica a pasta `docs`. Para atualizar: rodar o backtest, exportar e fazer commit de `docs/dados.js`.