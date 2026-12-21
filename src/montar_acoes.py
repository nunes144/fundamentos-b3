"""Fase 5, etapa 3: a ponte empresa (CNPJ) <-> ação (código da B3) e o número de ações de cada empresa.

Cria três tabelas em data/fundamentos.duckdb:

acoes_negociadas: uma linha por código de negociação (ex.: EMBR3, EMBJ3) com o CNPJ da empresa, a classe
  (ON = ordinária, PN = preferencial, UNIT) e o período em que o código teve negócios na B3. Vem do
  formulário cadastral (FCA); só ficam os códigos que aparecem nas cotações da B3.

escalas: a escala em que cada balanço foi informado (UNIDADE ou MIL), lida dos arquivos originais da CVM.

quantidade_acoes: o número de ações de cada balanço (ordinárias, preferenciais e em tesouraria), como a
  empresa informou na composição do capital, ao lado da escala do balanço.

Antes de calcular o valor de mercado, uma investigação: a quantidade de ações vem em unidades ou em
milhares? (A Embraer informa 740.465, e ela tem cerca de 740 milhões de ações.) A hipótese testada é que a
quantidade segue a escala do balanço. A conferência usa o P/VP (valor de mercado / patrimônio líquido),
que costuma ficar entre 0,1 e 20: para cada hipótese de unidade, quantos balanços dão um P/VP plausível?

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

    print("1/3 Ponte empresa <-> ação (FCA x cotações da B3)...")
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

    print("2/3 Escala de cada balanço (UNIDADE ou MIL), lida dos arquivos originais...")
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

    print("3/3 Quantidade de ações de cada balanço...")
    banco.execute("""
        CREATE OR REPLACE TABLE quantidade_acoes AS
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

    mostrar(banco, "6. Embraer: quantidade de ações informada e escala do balanço", """
        SELECT q.data_referencia, q.tipo, q.ordinarias, q.ordinarias_tesouraria, q.escala
        FROM quantidade_acoes AS q
        WHERE q.cnpj = '07.689.002/0001-89'
        ORDER BY q.data_referencia DESC LIMIT 8
    """)

    mostrar(banco, "7. A investigação: P/VP plausível (entre 0,1 e 20) em cada hipótese de unidade", """
        WITH base AS (
            SELECT q.tipo, q.cnpj, q.data_referencia, q.escala,
                   (coalesce(q.ordinarias, 0) + coalesce(q.preferenciais, 0)
                    - coalesce(q.ordinarias_tesouraria, 0) - coalesce(q.preferenciais_tesouraria, 0)) AS acoes,
                   s.patrimonio_liquido
            FROM quantidade_acoes AS q
            JOIN saldos AS s USING (tipo, cnpj, data_referencia)
            WHERE s.patrimonio_liquido > 0
        ),
        preco AS (
            SELECT b.*, (SELECT arg_max(c.preco_fechamento, c.data)
                         FROM acoes_negociadas AS a JOIN cotacoes AS c USING (ticker)
                         WHERE a.cnpj = b.cnpj AND a.classe IN ('ON', 'PN')
                           AND c.data BETWEEN b.data_referencia - INTERVAL 10 DAY AND b.data_referencia) AS preco
            FROM base AS b
            WHERE b.acoes > 0
        )
        SELECT escala, COUNT(*) AS balancos_com_preco,
               ROUND(100.0 * AVG(CASE WHEN preco * acoes / patrimonio_liquido BETWEEN 0.1 AND 20 THEN 1 ELSE 0 END), 1)
                   AS pct_plausivel_se_unidades,
               ROUND(100.0 * AVG(CASE WHEN preco * acoes * 1000 / patrimonio_liquido BETWEEN 0.1 AND 20 THEN 1 ELSE 0 END), 1)
                   AS pct_plausivel_se_milhares
        FROM preco
        WHERE preco IS NOT NULL
        GROUP BY escala ORDER BY balancos_com_preco DESC
    """)

    banco.close()
    print(f"\nTabelas acoes_negociadas, escalas e quantidade_acoes salvas em {BANCO}")


if __name__ == "__main__":
    main()