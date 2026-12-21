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
| 2 | Carregar as demonstrações (balanço, resultado, caixa) em tabelas organizadas | |
| 3 | Conferências de qualidade dos dados | |
| 4 | Consultas "point-in-time": o que se sabia em cada data | |
| 5 | Indicadores (margem, ROE, endividamento) e múltiplos com os preços da B3 | |
| 6 | Backtest de estratégias (valor, qualidade) sem viés de sobrevivência | |
| 7 | Consultas e painel para o analista | |

## Fase 1: dados da CVM

```powershell
python src/baixar_cvm.py      # baixa os zips de DFP (anual) e ITR (trimestral) desde 2010
python src/explorar_cvm.py    # cria o banco data/fundamentos.duckdb e explora os documentos com SQL
```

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