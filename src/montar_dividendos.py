"""Fase 6, dividendos: quanto cada empresa pagou aos acionistas em cada trimestre, a partir dos balanços.

Por quê: os preços da B3 não incluem dividendos, então o backtest só media o retorno de preço. Na bolsa
brasileira os dividendos são grandes (o BOVA11, que os reinveste, rendeu cerca de 6 pontos por ano a mais
que o nosso universo só de preço).

De onde: a demonstração dos fluxos de caixa (DFC), já carregada na Fase 2. Nas atividades de financiamento
(contas 6.03...), as empresas informam o dinheiro que saiu para os acionistas: dividendos e juros sobre
capital próprio (JCP, a forma brasileira de dividendo que reduz o imposto da empresa). Os nomes e códigos
das linhas variam de empresa para empresa, então a busca é pelo nome:
  - entra: linha da conta 6.03 cujo nome fala em dividendo ou em juros sobre capital próprio;
  - não entra: dividendo RECEBIDO, e dividendo pago a acionistas NÃO controladores (são os sócios minoritários
    das controladas, não os acionistas da empresa);
  - se uma linha e uma subconta dela entram (ex.: 6.03.05 "Dividendos e JCP pagos" e 6.03.05.01 "Dividendos"),
    fica só a de cima, para não contar duas vezes.
Como na DRE, os balanços trimestrais trazem o acumulado do ano: o trimestre é a diferença entre dois
acumulados (1º = março; 2º = junho - março; 3º = setembro - junho; 4º = ano - setembro).

Uso no backtest: dividendos são parte do RETORNO de quem segurou a ação no período, não um critério de
escolha. Por isso podem vir de um balanço divulgado depois do mês (o dinheiro foi pago naquele trimestre),
sem olhar o futuro nas decisões.

Uso:
    python src/montar_dividendos.py
"""
import duckdb

BANCO = "data/fundamentos.duckdb"

MONTAR = """
    CREATE OR REPLACE TABLE dividendos AS
    WITH dfc AS (
        SELECT c.tipo, c.cnpj, c.data_referencia, c.conta, c.descricao, c.valor
        FROM contas AS c
        JOIN disponibilidade AS d USING (tipo, cnpj, data_referencia)
        WHERE c.demonstracao IN ('DFC_MI', 'DFC_MD')
          AND c.data_fim = c.data_referencia
          AND c.data_inicio = make_date(year(c.data_fim), 1, 1)
          AND month(c.data_fim) IN (3, 6, 9, 12) AND c.data_fim = last_day(c.data_fim)
    ),
    balancos_com_dfc AS (
        SELECT DISTINCT tipo, cnpj, data_referencia FROM dfc
    ),
    escolhidas AS (
        SELECT * FROM dfc
        WHERE conta LIKE '6.03.%'
          AND (descricao ILIKE '%dividend%' OR descricao ILIKE '%juros sobre%capital%'
               OR descricao ILIKE '%juros s/%capital%' OR descricao ILIKE '%JCP%')
          AND descricao NOT ILIKE '%receb%'
          AND descricao NOT ILIKE '%n_o controlador%' AND descricao NOT ILIKE '%n_o-controlador%'
          AND descricao NOT ILIKE '%minorit%'
    ),
    sem_duplicar AS (
        SELECT e.* FROM escolhidas AS e
        WHERE NOT EXISTS (
            SELECT 1 FROM escolhidas AS pai
            WHERE pai.tipo = e.tipo AND pai.cnpj = e.cnpj AND pai.data_referencia = e.data_referencia
              AND e.conta LIKE pai.conta || '.%'
        )
    ),
    acumulado AS (
        SELECT b.tipo, b.cnpj, b.data_referencia,
               coalesce(SUM(abs(CAST(s.valor AS DECIMAL(38, 4)))), 0) AS pago_no_ano,
               COUNT(s.conta) AS linhas
        FROM balancos_com_dfc AS b
        LEFT JOIN sem_duplicar AS s USING (tipo, cnpj, data_referencia)
        GROUP BY b.tipo, b.cnpj, b.data_referencia
        QUALIFY ROW_NUMBER() OVER (PARTITION BY b.cnpj, b.data_referencia ORDER BY b.tipo) = 1
    )
    SELECT a.cnpj, a.data_referencia AS trimestre_fim, a.linhas,
           CAST(CASE WHEN month(a.data_referencia) = 3 THEN a.pago_no_ano
                     ELSE a.pago_no_ano - ant.pago_no_ano END AS DOUBLE) AS pago_no_trimestre
    FROM acumulado AS a
    LEFT JOIN acumulado AS ant
           ON ant.cnpj = a.cnpj AND ant.data_referencia = last_day(a.data_referencia - INTERVAL 3 MONTH)
    WHERE month(a.data_referencia) = 3 OR ant.cnpj IS NOT NULL
"""


def mostrar(banco, titulo, sql, max_rows=40):
    print(f"\n=== {titulo} ===")
    banco.sql(sql).show(max_rows=max_rows, max_width=250)


def main():
    banco = duckdb.connect(BANCO)
    if not banco.sql("SELECT * FROM duckdb_tables() WHERE table_name = 'disponibilidade'").fetchall():
        raise SystemExit("Falta a tabela disponibilidade. Rode antes: python src/montar_point_in_time.py")
    print("Montando a tabela dividendos (pagos por trimestre, a partir da DFC)...")
    banco.execute(MONTAR)

    mostrar(banco, "1. As linhas da DFC que entraram (nomes mais comuns)", """
        SELECT lower(c.descricao) AS descricao, COUNT(*) AS linhas, COUNT(DISTINCT c.cnpj) AS empresas
        FROM contas AS c
        WHERE c.demonstracao IN ('DFC_MI', 'DFC_MD') AND c.conta LIKE '6.03.%'
          AND (c.descricao ILIKE '%dividend%' OR c.descricao ILIKE '%juros sobre%capital%'
               OR c.descricao ILIKE '%juros s/%capital%' OR c.descricao ILIKE '%JCP%')
          AND c.descricao NOT ILIKE '%receb%'
          AND c.descricao NOT ILIKE '%n_o controlador%' AND c.descricao NOT ILIKE '%n_o-controlador%'
          AND c.descricao NOT ILIKE '%minorit%'
        GROUP BY ALL ORDER BY linhas DESC LIMIT 15
    """)

    mostrar(banco, "2. Linhas com 'dividend' que ficaram de fora (para conferir as exclusões)", """
        SELECT lower(c.descricao) AS descricao, left(c.conta, 4) AS grupo, COUNT(*) AS linhas
        FROM contas AS c
        WHERE c.demonstracao IN ('DFC_MI', 'DFC_MD') AND c.descricao ILIKE '%dividend%'
          AND NOT (c.conta LIKE '6.03.%' AND c.descricao NOT ILIKE '%receb%'
                   AND c.descricao NOT ILIKE '%n_o controlador%' AND c.descricao NOT ILIKE '%n_o-controlador%'
                   AND c.descricao NOT ILIKE '%minorit%')
        GROUP BY ALL ORDER BY linhas DESC LIMIT 12
    """)

    mostrar(banco, "3. Conferência: trimestres com valor negativo (acumulado do ano que diminuiu)", """
        SELECT COUNT(*) AS trimestres, COUNT(*) FILTER (WHERE pago_no_trimestre < 0) AS negativos,
               round(100.0 * COUNT(*) FILTER (WHERE pago_no_trimestre < 0) / COUNT(*), 2) AS pct_negativos,
               COUNT(*) FILTER (WHERE pago_no_trimestre > 0) AS com_pagamento
        FROM dividendos
    """)

    mostrar(banco, "4. Dividendos + JCP pagos por ano, R$ bilhões (para comparar com o que as empresas divulgaram)", """
        SELECT year(d.trimestre_fim) AS ano,
               round(SUM(d.pago_no_trimestre) FILTER (WHERE b.empresa ILIKE 'PETROLEO BRASILEIRO%') / 1e9, 1) AS petrobras,
               round(SUM(d.pago_no_trimestre) FILTER (WHERE b.empresa ILIKE 'VALE S.A.%') / 1e9, 1) AS vale,
               round(SUM(d.pago_no_trimestre) FILTER (WHERE b.empresa ILIKE 'ITAU UNIBANCO HOLDING%') / 1e9, 1) AS itau,
               round(SUM(d.pago_no_trimestre) FILTER (WHERE b.empresa ILIKE 'AMBEV S.A.%') / 1e9, 1) AS ambev,
               round(SUM(d.pago_no_trimestre) FILTER (WHERE b.empresa ILIKE 'WEG S.A.%') / 1e9, 2) AS weg,
               round(SUM(d.pago_no_trimestre) FILTER (WHERE b.empresa ILIKE '%EMBRAER%') / 1e9, 2) AS embraer
        FROM dividendos AS d
        JOIN (SELECT DISTINCT cnpj, any_value(empresa) AS empresa FROM balancos GROUP BY cnpj) AS b USING (cnpj)
        WHERE year(d.trimestre_fim) >= 2013
        GROUP BY ano ORDER BY ano
    """)

    tem_backtest = banco.sql("SELECT * FROM duckdb_tables() WHERE table_name = 'bt_mensal'").fetchall()
    if tem_backtest:
        mostrar(banco, "5. A prova: dividendos do universo ÷ valor de mercado x diferença BOVA11 - universo (pontos/ano)", """
            WITH inicio_ano AS (
                SELECT year(d) + 1 AS ano, MAX(d) AS d FROM bt_datas WHERE month(d) = 12 GROUP BY ALL
            ),
            universo AS (
                SELECT i.ano, b.cnpj, b.valor_mercado
                FROM inicio_ano AS i
                JOIN bt_base AS b ON b.d = i.d AND b.regra = 'normal'
                WHERE b.alerta IS NULL AND b.volume_medio_diario >= 1e6
            ),
            pagos AS (
                SELECT u.ano, SUM(u.valor_mercado) AS valor_mercado,
                       SUM((SELECT coalesce(SUM(x.pago_no_trimestre), 0) FROM dividendos AS x
                            WHERE x.cnpj = u.cnpj AND year(x.trimestre_fim) = u.ano)) AS dividendos
                FROM universo AS u GROUP BY u.ano
            ),
            diferenca AS (
                SELECT year(m.d_seguinte) AS ano,
                       exp(SUM(ln(1 + r.bova11))) - exp(SUM(ln(1 + m.retorno))) AS bova_menos_universo
                FROM bt_mensal AS m JOIN bt_referencias AS r USING (d)
                WHERE m.regra = 'normal' AND m.variante = 'sem viés'
                  AND m.estrategia = 'universo (peso por valor de mercado)' AND r.bova11 IS NOT NULL
                GROUP BY ALL
            )
            SELECT p.ano, round(p.dividendos / 1e9, 0) AS dividendos_bi, round(p.valor_mercado / 1e12, 2) AS valor_tri,
                   round(100 * p.dividendos / p.valor_mercado, 1) AS rendimento_dividendos_pct,
                   round(100 * d.bova_menos_universo, 1) AS bova11_menos_universo_pct
            FROM pagos AS p LEFT JOIN diferenca AS d USING (ano)
            WHERE p.ano <= 2026 ORDER BY p.ano
        """)

    banco.close()
    print(f"\nTabela dividendos salva em {BANCO}")


if __name__ == "__main__":
    main()