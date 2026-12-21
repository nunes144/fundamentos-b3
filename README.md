# Fundamentos B3

Banco de dados com os balanços de todas as companhias abertas do Brasil desde 2010, montado a partir dos
dados oficiais da CVM e guardando **quando cada número ficou público**. Com ele, dá para perguntar "o que
se sabia sobre cada empresa em uma data qualquer" e testar estratégias de investimento sem olhar o futuro e
sem viés de sobrevivência.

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

1. **Só fonte oficial vira número:** balanços da CVM, preços da B3.
2. **Nada de olhar o futuro:** toda consulta usa só o que estava público na data.
3. **O código confere os dados:** cada carga passa por testes (ex.: ativo = passivo + patrimônio líquido).

## Planejamento

| Fase | Conteúdo | Situação |
|---|---|---|
| 1 | Baixar os balanços da CVM (DFP e ITR, 2010 em diante), criar o banco e explorar os documentos | feita |
| 2 | Carregar as demonstrações (balanço, resultado, caixa) em tabelas organizadas | feita |
| 3 | Conferências de qualidade dos dados | feita |
| 4 | Consultas "point-in-time": o que se sabia em cada data | feita |
| 5 | Indicadores (margem, ROE, endividamento) e múltiplos com os preços da B3 | |
| 6 | Backtest de estratégias (valor, qualidade) sem viés de sobrevivência | |
| 7 | Consultas e painel para o analista | |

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
- **Normal × conservadora** em 30/06/2020: de 627 empresas, 25 têm um balanço diferente como "último
  conhecido" e 36 têm lucro de 12 meses diferente (6%). É o tamanho do efeito das correções tardias, que
  será medido no backtest.