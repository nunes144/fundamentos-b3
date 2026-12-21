"""Fase 5, etapa 3: a ponte empresa (CNPJ) <-> ação (código da B3) e o número de ações de cada empresa.

Cria quatro tabelas em data/fundamentos.duckdb:

acoes_negociadas: uma linha por código de negociação (ex.: EMBR3, EMBJ3) com o CNPJ da empresa, a classe
  (ON = ordinária, PN = preferencial, UNIT) e o período em que o código teve negócios na B3. Vem do
  formulário cadastral (FCA); só ficam os códigos que aparecem nas cotações da B3.

escalas: a escala em que cada balanço foi informado (UNIDADE ou MIL), lida dos arquivos originais da CVM.

capital_fre: o número de ações de cada formulário de referência (FRE), com a data de entrega da versão.

quantidade_acoes: o número de ações de cada balanço (ordinárias, preferenciais e em tesouraria), ao lado
  da escala do balanço, de duas fontes oficiais da CVM (coluna fonte):
    - 'DFP/ITR': a composição do capital informada no próprio balanço (só existe a partir de 2020);
    - 'FRE': para os balanços sem composição do capital (2010 a 2019), o capital social do formulário de
      referência mais recente que já estava público quando o balanço foi divulgado (data_fonte). Do FRE
      saem as ações do capital integralizado (ou subscrito, ou emitido; nunca o autorizado) e as ações em
      tesouraria no fim do último exercício. Como os arquivos trazem só a última versão de cada FRE, vale a
      data de entrega DESSA versão, e o FRE precisa ter chegado antes da 1ª versão do balanço: assim o
      número já era público nas duas regras (normal e conservadora). FRE com mais de 24 meses não é usado.

A unidade (ações ou milhares) é decidida depois, balanço a balanço, pelo P/VP (montar_indicadores.py).
A investigação que levou a essa regra (a unidade NÃO segue a escala do balanço) está no histórico do git.

Uso:
    python src/montar_acoes.py
"""
import duckdb

BANCO = "data/fundamentos.duckdb"


def mostrar(banco, titulo, sql):
    print(f"\n=== {titulo} ===")
    print(banco.sql(sql))


def main():
    banco = duckdb.connect(BANCO)
    if not banco.sql("SELECT * FROM duckdb_tables() WHERE table_name = 'cotacoes'").fetchall():
        raise SystemExit("Falta a tabela cotacoes. Rode antes: python src/carregar_precos_cadastro.py")
    if not banco.sql("SELECT * FROM duckdb_tables() WHERE table_name = 'fre_capital_social_bruta'").fetchall():
        raise SystemExit("Faltam as tabelas do FRE. Rode antes: python src/explorar_fre.py")

    print("1/4 Ponte empresa <-> ação (FCA x cotações da B3)...")
    banco.execute("""
        CREATE OR REPLACE TABLE acoes_negociadas AS
        WITH fca AS (
            SELECT DISTINCT CNPJ_Companhia AS cnpj, upper(trim(Codigo_Negociacao)) AS ticker,
                   Nome_Empresarial AS empresa, Valor_Mobiliario AS valor_mobiliario,
                   CAST(Data_Referencia AS DATE) AS data_fca
            FROM valores_mobiliarios_brutos
            WHERE Codigo_Negociacao IS NOT NULL AND trim(Codigo_Negociacao) <> ''
        ),
        negocios AS (
            SELECT ticker, MIN(data) AS primeiro_pregao, MAX(data) AS ultimo_pregao, COUNT(*) AS pregoes
            FROM cotacoes GROUP BY ticker
        )
        SELECT f.cnpj, f.ticker,
               arg_max(f.empresa, f.data_fca) AS empresa,
               arg_max(f.valor_mobiliario, f.data_fca) AS valor_mobiliario,
               CASE WHEN regexp_extract(f.ticker, '([0-9]+)$', 1) = '3' THEN 'ON'
                    WHEN regexp_extract(f.ticker, '([0-9]+)$', 1) IN ('4', '5', '6', '7', '8') THEN 'PN'
                    WHEN regexp_extract(f.ticker, '([0-9]+)$', 1) = '11' THEN 'UNIT'
                    ELSE 'OUTRA' END AS classe,
               MIN(f.data_fca) AS primeiro_fca, MAX(f.data_fca) AS ultimo_fca,
               any_value(n.primeiro_pregao) AS primeiro_pregao, any_value(n.ultimo_pregao) AS ultimo_pregao,
               any_value(n.pregoes) AS pregoes
        FROM fca AS f
        JOIN negocios AS n USING (ticker)
        GROUP BY f.cnpj, f.ticker
    """)

    print("2/4 Escala de cada balanço (UNIDADE ou MIL), lida dos arquivos originais...")
    banco.execute("""
        CREATE OR REPLACE TABLE escalas AS
        SELECT CASE WHEN filename LIKE '%dfp_cia_aberta%' THEN 'DFP' ELSE 'ITR' END AS tipo,
               CNPJ_CIA AS cnpj, CAST(DT_REFER AS DATE) AS data_referencia,
               any_value(ESCALA_MOEDA) AS escala, COUNT(DISTINCT ESCALA_MOEDA) AS escalas_diferentes
        FROM read_csv(['data/cvm/*/*/*_cia_aberta_BPA_con_*.csv', 'data/cvm/*/*/*_cia_aberta_BPA_ind_*.csv'],
                      sep=';', header=true, encoding='utf-8', all_varchar=true, quote='', escape='',
                      filename=true, union_by_name=true)
        GROUP BY ALL
    """)

    print("3/4 Capital social de cada formulário de referência (FRE)...")
    banco.execute("""
        CREATE OR REPLACE TABLE capital_fre AS
        WITH capital AS (
            SELECT CNPJ_Companhia AS cnpj, CAST(Data_Referencia AS DATE) AS ano_fre, ID_Documento AS id_doc,
                   TRY_CAST(Versao AS INTEGER) AS versao, Tipo_Capital AS tipo_capital,
                   TRY_CAST(Quantidade_Acoes_Ordinarias AS DOUBLE) AS ordinarias,
                   TRY_CAST(Quantidade_Acoes_Preferenciais AS DOUBLE) AS preferenciais,
                   CASE WHEN Tipo_Capital ILIKE '%integraliz%' THEN 1 WHEN Tipo_Capital ILIKE '%subscrit%' THEN 2
                        WHEN Tipo_Capital ILIKE '%emitid%' THEN 3 END AS prioridade,
                   TRY_CAST(Data_Autorizacao_Aprovacao AS DATE) AS data_aprovacao
            FROM fre_capital_social_bruta
        ),
        escolhido AS (
            SELECT * FROM capital
            WHERE prioridade IS NOT NULL AND coalesce(ordinarias, 0) + coalesce(preferenciais, 0) > 0
            QUALIFY ROW_NUMBER() OVER (PARTITION BY cnpj, ano_fre, id_doc
                                       ORDER BY prioridade, data_aprovacao DESC NULLS LAST, ordinarias DESC) = 1
        ),
        tesouraria AS (
            SELECT CNPJ_Companhia AS cnpj, ID_Documento AS id_doc, Especie_Acao AS especie,
                   TRY_CAST(Quantidade_Final AS DOUBLE) AS quantidade
            FROM fre_valor_mobiliario_tesouraria_movimentacao_bruta
            WHERE coalesce(Valor_Mobiliario, 'Ações') ILIKE 'a%'
            QUALIFY TRY_CAST(Data_Fim_Exercicio_Social AS DATE)
                    = MAX(TRY_CAST(Data_Fim_Exercicio_Social AS DATE)) OVER (PARTITION BY CNPJ_Companhia, ID_Documento)
        ),
        tesouraria_doc AS (
            SELECT cnpj, id_doc,
                   SUM(quantidade) FILTER (WHERE especie ILIKE 'ordin%') AS ordinarias,
                   SUM(quantidade) FILTER (WHERE especie ILIKE 'prefer%') AS preferenciais
            FROM tesouraria GROUP BY cnpj, id_doc
        ),
        entrega AS (
            SELECT CNPJ_CIA AS cnpj, ID_DOC AS id_doc, MIN(CAST(DT_RECEB AS DATE)) AS data_entrega
            FROM fre_documentos_bruta GROUP BY ALL
        )
        SELECT e.cnpj, e.ano_fre, e.id_doc, e.versao, e.tipo_capital, e.ordinarias, e.preferenciais,
               t.ordinarias AS ordinarias_tesouraria, t.preferenciais AS preferenciais_tesouraria,
               d.data_entrega
        FROM escolhido AS e
        JOIN entrega AS d USING (cnpj, id_doc)
        LEFT JOIN tesouraria_doc AS t USING (cnpj, id_doc)
    """)

    print("4/4 Quantidade de ações de cada balanço (DFP/ITR; FRE quando o balanço não traz)...")
    banco.execute("""
        CREATE OR REPLACE TABLE quantidade_acoes AS
        WITH do_balanco AS (
        SELECT CASE WHEN c.filename LIKE '%dfp_cia_aberta%' THEN 'DFP' ELSE 'ITR' END AS tipo,
               c.CNPJ_CIA AS cnpj, CAST(c.DT_REFER AS DATE) AS data_referencia,
               CAST(c.VERSAO AS INTEGER) AS versao,
               TRY_CAST(c.QT_ACAO_ORDIN_CAP_INTEGR AS DOUBLE) AS ordinarias,
               TRY_CAST(c.QT_ACAO_PREF_CAP_INTEGR AS DOUBLE)  AS preferenciais,
               TRY_CAST(c.QT_ACAO_ORDIN_TESOURO AS DOUBLE)    AS ordinarias_tesouraria,
               TRY_CAST(c.QT_ACAO_PREF_TESOURO AS DOUBLE)     AS preferenciais_tesouraria,
               e.escala
        FROM composicao_capital_bruta AS c
        LEFT JOIN escalas AS e
               ON e.tipo = CASE WHEN c.filename LIKE '%dfp_cia_aberta%' THEN 'DFP' ELSE 'ITR' END
              AND e.cnpj = c.CNPJ_CIA AND e.data_referencia = CAST(c.DT_REFER AS DATE)
        QUALIFY ROW_NUMBER() OVER (PARTITION BY tipo, cnpj, data_referencia ORDER BY versao DESC) = 1
        ),
        do_fre AS (
            SELECT b.tipo, b.cnpj, b.data_referencia, f.versao, f.ordinarias, f.preferenciais,
                   f.ordinarias_tesouraria, f.preferenciais_tesouraria, e.escala, f.data_entrega
            FROM balancos AS b
            ASOF JOIN capital_fre AS f ON f.cnpj = b.cnpj AND b.data_primeira_versao >= f.data_entrega
            LEFT JOIN escalas AS e
                   ON e.tipo = b.tipo AND e.cnpj = b.cnpj AND e.data_referencia = b.data_referencia
            WHERE f.data_entrega > b.data_primeira_versao - INTERVAL 24 MONTH
              AND NOT EXISTS (SELECT 1 FROM do_balanco AS d
                              WHERE d.tipo = b.tipo AND d.cnpj = b.cnpj AND d.data_referencia = b.data_referencia)
        )
        SELECT *, 'DFP/ITR' AS fonte, CAST(NULL AS DATE) AS data_fonte FROM do_balanco
        UNION ALL
        SELECT tipo, cnpj, data_referencia, versao, ordinarias, preferenciais, ordinarias_tesouraria,
               preferenciais_tesouraria, escala, 'FRE', data_entrega FROM do_fre
    """)

    mostrar(banco, "1. A ponte: códigos de negociação por classe", """
        SELECT classe, COUNT(*) AS codigos, COUNT(DISTINCT cnpj) AS empresas
        FROM acoes_negociadas GROUP BY classe ORDER BY codigos DESC
    """)

    mostrar(banco, "2. A Embraer na ponte", """
        SELECT cnpj, ticker, classe, primeiro_fca, ultimo_fca, primeiro_pregao, ultimo_pregao, pregoes
        FROM acoes_negociadas WHERE empresa ILIKE '%EMBRAER%' ORDER BY primeiro_pregao
    """)

    mostrar(banco, "3. Os códigos mais negociados que NÃO entraram na ponte (para ver o que fica de fora)", """
        SELECT c.ticker, any_value(c.nome) AS nome, any_value(c.especificacao) AS especificacao,
               ROUND(SUM(c.volume) / 1e9, 1) AS volume_bilhoes, MIN(year(c.data)) AS de, MAX(year(c.data)) AS ate
        FROM cotacoes AS c
        WHERE c.ticker NOT IN (SELECT ticker FROM acoes_negociadas)
        GROUP BY c.ticker ORDER BY SUM(c.volume) DESC LIMIT 12
    """)

    mostrar(banco, "4. Cobertura: empresas com balanço e receita de 12 meses que têm ação negociada no ano", """
        WITH datas AS (
            SELECT unnest(generate_series(DATE '2013-01-01', DATE '2026-01-01', INTERVAL 1 YEAR))::DATE AS d
        )
        SELECT year(datas.d) AS ano,
               COUNT(*) AS empresas_com_receita_12m,
               COUNT(*) FILTER (WHERE EXISTS (
                   SELECT 1 FROM acoes_negociadas AS a JOIN cotacoes AS c USING (ticker)
                   WHERE a.cnpj = k.cnpj AND c.data BETWEEN datas.d - INTERVAL 30 DAY AND datas.d
               )) AS com_acao_negociada
        FROM datas, LATERAL (SELECT * FROM conhecido_em(datas.d, 'normal') WHERE receita_12m IS NOT NULL) AS k
        GROUP BY ano ORDER BY ano
    """)

    mostrar(banco, "5. Escala dos balanços", """
        SELECT escala, COUNT(*) AS balancos, SUM(CASE WHEN escalas_diferentes > 1 THEN 1 ELSE 0 END) AS com_conflito
        FROM escalas GROUP BY escala ORDER BY balancos DESC
    """)

    mostrar(banco, "6. FRE: tipos de capital informados (usamos integralizado > subscrito > emitido)", """
        SELECT Tipo_Capital, COUNT(*) AS linhas FROM fre_capital_social_bruta GROUP BY ALL ORDER BY linhas DESC
    """)

    mostrar(banco, "7. Quantidade de ações por ano do balanço e fonte", """
        SELECT year(data_referencia) AS ano,
               COUNT(*) FILTER (WHERE fonte = 'DFP/ITR') AS do_balanco,
               COUNT(*) FILTER (WHERE fonte = 'FRE') AS do_fre,
               (SELECT COUNT(*) FROM balancos AS b WHERE year(b.data_referencia) = year(q.data_referencia)) AS balancos,
               CAST(median(datediff('day', data_fonte, data_referencia)) FILTER (WHERE fonte = 'FRE') AS INTEGER)
                   AS idade_mediana_fre_dias
        FROM quantidade_acoes AS q GROUP BY ano ORDER BY ano
    """)

    mostrar(banco, "8. Validação: nos balanços de 2020 em diante, o FRE bate com a composição do capital?", """
        WITH comparacao AS (
            SELECT d.ordinarias + coalesce(d.preferenciais, 0) AS no_balanco,
                   f.ordinarias + coalesce(f.preferenciais, 0) AS no_fre
            FROM quantidade_acoes AS d
            JOIN balancos AS b USING (tipo, cnpj, data_referencia)
            ASOF JOIN capital_fre AS f ON f.cnpj = d.cnpj AND b.data_primeira_versao >= f.data_entrega
            WHERE d.fonte = 'DFP/ITR' AND f.data_entrega > b.data_primeira_versao - INTERVAL 24 MONTH
              AND d.ordinarias + coalesce(d.preferenciais, 0) > 0
        )
        SELECT CASE WHEN abs(no_fre / no_balanco - 1) <= 0.02 THEN '1. igual (até 2%)'
                    WHEN abs(no_fre / no_balanco / 1000 - 1) <= 0.02 THEN '2. FRE em unidades, balanço em milhares'
                    WHEN abs(no_fre * 1000 / no_balanco - 1) <= 0.02 THEN '3. FRE em milhares, balanço em unidades'
                    WHEN abs(no_fre / no_balanco - 1) <= 0.20 THEN '4. diferença de 2% a 20%'
                    ELSE '5. diferença maior' END AS resultado,
               COUNT(*) AS balancos, ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (), 1) AS pct
        FROM comparacao GROUP BY resultado ORDER BY resultado
    """)

    mostrar(banco, "9. Embraer: número de ações em cada balanço anual e de onde veio", """
        SELECT data_referencia, fonte, data_fonte, ordinarias, ordinarias_tesouraria, escala
        FROM quantidade_acoes
        WHERE cnpj = '07.689.002/0001-89' AND tipo = 'DFP'
        ORDER BY data_referencia
    """)

    banco.close()
    print(f"\nTabelas acoes_negociadas, escalas, capital_fre e quantidade_acoes salvas em {BANCO}")


if __name__ == "__main__":
    main()