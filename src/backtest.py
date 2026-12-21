"""Fase 6: backtest de estratégias de valor e qualidade, sem olhar o futuro e sem viés de sobrevivência.

Como funciona, mês a mês, de janeiro de 2013 até hoje:
  1. No último pregão de cada mês (data de formação), a consulta indicadores_em(data, regra) da Fase 5
     dá o que se sabia de cada empresa naquela data.
  2. Universo: empresas sem alerta e com volume médio diário de pelo menos R$ 1 milhão (dá para comprar e
     vender de verdade). Empresas que depois faliram ou saíram da bolsa estão no universo enquanto existiam.
  3. Carteiras, cada uma com o melhor quinto (20%) do universo pelo critério, peso igual entre as ações:
       - valor:              menor EV/EBIT (só EV/EBIT positivo; bancos ficam de fora, não têm EV/EBIT);
       - qualidade:          maior ROE;
       - valor + qualidade:  menor soma das duas posições (EV/EBIT e ROE), como a "fórmula mágica";
     e duas referências do próprio universo: peso igual e peso pelo valor de mercado.
  4. Retorno de cada ação até a próxima data de formação: preço de fechamento da classe mais negociada
     (ON ou PN), ajustado por desdobramentos e grupamentos (tabela eventos). Ação que para de negociar
     fica com o último preço do mês (uma falência entra como perda, uma oferta de compra pelo preço pago).
  5. Custo de negociação: 0,5% sobre a parte da carteira trocada no mês (compra + venda).

Limitação importante: os preços da B3 não incluem dividendos. Todos os retornos (estratégias e universo)
são só de preço, e por isso a comparação justa é com o universo calculado do mesmo jeito. O Ibovespa
aparece como referência, mas é um índice de retorno total (reinveste dividendos): fica em vantagem.

Três versões de cada carteira, para medir os dois efeitos que o projeto quer mostrar:
  - normal, sem viés:       a versão honesta (regra normal da Fase 4);
  - conservadora, sem viés: só usa um balanço depois da sua última versão (sem as correções tardias);
  - normal, COM viés:       o erro clássico: o universo só com as empresas que ainda existem hoje.

Uso:
    python src/backtest.py
"""
import duckdb

BANCO = "data/fundamentos.duckdb"
INICIO = "2013-01-01"
VOLUME_MINIMO = 1e6   # R$ por dia, média de 30 dias
FRACAO = 0.2          # carteira = melhor quinto do universo
CUSTO = 0.005         # sobre a fração da carteira trocada no mês
DIAS_PRECO = 10


def mostrar(banco, titulo, sql, max_rows=60):
    print(f"\n=== {titulo} ===")
    banco.sql(sql).show(max_rows=max_rows, max_width=250)


def montar(banco):
    print("1/6 Datas de formação (último pregão de cada mês)...")
    banco.execute(f"""
        CREATE OR REPLACE TABLE bt_datas AS
        WITH fins AS (
            SELECT MAX(data) AS d FROM cotacoes WHERE data >= DATE '{INICIO}' GROUP BY year(data), month(data)
        )
        SELECT d, lag(d) OVER (ORDER BY d) AS d_anterior, lead(d) OVER (ORDER BY d) AS d_seguinte FROM fins
    """)

    print("2/6 Indicadores em cada data, nas duas regras (a parte demorada)...")
    banco.execute("DROP TABLE IF EXISTS bt_base")
    for regra in ("normal", "conservadora"):
        criar = "CREATE TABLE bt_base AS" if regra == "normal" else "INSERT INTO bt_base"
        banco.execute(f"""
            {criar}
            SELECT '{regra}' AS regra, x.d, i.cnpj, i.empresa, i.plano_financeiro, i.valor_mercado,
                   i.volume_medio_diario, i.ev_ebit, i.roe, i.pl, i.pvp, i.alerta
            FROM bt_datas AS x, LATERAL (SELECT * FROM indicadores_em(x.d, '{regra}')) AS i
        """)

    print("3/6 Retorno de cada ação até a próxima data...")
    banco.execute(f"""
        CREATE OR REPLACE TABLE bt_retornos AS
        WITH pares AS (
            SELECT DISTINCT b.d, x.d_seguinte, b.cnpj
            FROM bt_base AS b JOIN bt_datas AS x USING (d) WHERE x.d_seguinte IS NOT NULL
        ),
        volume_classe AS (
            SELECT p.d, p.cnpj, pc.classe, SUM(pc.volume) AS volume
            FROM pares AS p
            JOIN precos_classe AS pc ON pc.cnpj = p.cnpj AND pc.data > p.d - INTERVAL 30 DAY AND pc.data <= p.d
            GROUP BY ALL
        ),
        classe AS (
            SELECT d, cnpj, arg_max(classe, volume) AS classe FROM volume_classe GROUP BY d, cnpj
        ),
        inicio AS (
            SELECT p.d, p.d_seguinte, p.cnpj, c.classe, arg_max(pc.preco, pc.data) AS preco_inicio
            FROM pares AS p
            JOIN classe AS c USING (d, cnpj)
            JOIN precos_classe AS pc ON pc.cnpj = p.cnpj AND pc.classe = c.classe
                 AND pc.data > p.d - INTERVAL {DIAS_PRECO} DAY AND pc.data <= p.d
            GROUP BY ALL
        ),
        fim AS (
            SELECT i.d, i.cnpj, arg_max(pc.preco, pc.data) AS preco_fim, MAX(pc.data) AS data_fim
            FROM inicio AS i
            JOIN precos_classe AS pc ON pc.cnpj = i.cnpj AND pc.classe = i.classe
                 AND pc.data > i.d AND pc.data <= i.d_seguinte
            GROUP BY ALL
        ),
        ajuste AS (
            SELECT f.d, f.cnpj, product(e.fator_acoes ORDER BY e.data) AS fator
            FROM fim AS f
            JOIN inicio AS i USING (d, cnpj)
            JOIN eventos AS e ON e.cnpj = f.cnpj AND e.classe = i.classe AND e.data > f.d AND e.data <= f.data_fim
            GROUP BY ALL
        )
        SELECT i.d, i.d_seguinte, i.cnpj, i.classe, i.preco_inicio, f.preco_fim, f.data_fim,
               coalesce(a.fator, 1) AS fator_eventos,
               coalesce(f.preco_fim * coalesce(a.fator, 1) / i.preco_inicio - 1, 0) AS retorno
        FROM inicio AS i
        LEFT JOIN fim AS f USING (d, cnpj)
        LEFT JOIN ajuste AS a USING (d, cnpj)
    """)

    print("4/6 Carteiras...")
    banco.execute(f"""
        CREATE OR REPLACE TABLE bt_carteiras AS
        WITH vivas AS (
            SELECT cnpj FROM bt_base WHERE regra = 'normal' AND d = (SELECT MAX(d) FROM bt_datas)
        ),
        universo AS (
            SELECT b.*, v.variante
            FROM bt_base AS b, (VALUES ('sem viés'), ('com viés')) AS v(variante)
            WHERE b.alerta IS NULL AND b.volume_medio_diario >= {VOLUME_MINIMO}
              AND (v.variante = 'sem viés' OR (b.regra = 'normal' AND b.cnpj IN (SELECT cnpj FROM vivas)))
        ),
        valor AS (
            SELECT regra, variante, d, cnpj, 'valor' AS estrategia FROM universo WHERE ev_ebit > 0
            QUALIFY row_number() OVER (PARTITION BY regra, variante, d ORDER BY ev_ebit, cnpj)
                    <= ceil({FRACAO} * COUNT(*) OVER (PARTITION BY regra, variante, d))
        ),
        qualidade AS (
            SELECT regra, variante, d, cnpj, 'qualidade' AS estrategia FROM universo WHERE roe IS NOT NULL
            QUALIFY row_number() OVER (PARTITION BY regra, variante, d ORDER BY roe DESC, cnpj)
                    <= ceil({FRACAO} * COUNT(*) OVER (PARTITION BY regra, variante, d))
        ),
        posicoes AS (
            SELECT *, row_number() OVER (PARTITION BY regra, variante, d ORDER BY ev_ebit, cnpj)
                      + row_number() OVER (PARTITION BY regra, variante, d ORDER BY roe DESC, cnpj) AS soma
            FROM universo WHERE ev_ebit > 0 AND roe IS NOT NULL
        ),
        combinada AS (
            SELECT regra, variante, d, cnpj, 'valor + qualidade' AS estrategia FROM posicoes
            QUALIFY row_number() OVER (PARTITION BY regra, variante, d ORDER BY soma, cnpj)
                    <= ceil({FRACAO} * COUNT(*) OVER (PARTITION BY regra, variante, d))
        ),
        iguais AS (
            SELECT regra, variante, d, cnpj, estrategia FROM valor
            UNION ALL SELECT regra, variante, d, cnpj, estrategia FROM qualidade
            UNION ALL SELECT regra, variante, d, cnpj, estrategia FROM combinada
            UNION ALL SELECT regra, variante, d, cnpj, 'universo (peso igual)' FROM universo
        )
        SELECT regra, variante, estrategia, d, cnpj,
               1.0 / COUNT(*) OVER (PARTITION BY regra, variante, estrategia, d) AS peso
        FROM iguais
        UNION ALL
        SELECT regra, variante, 'universo (peso por valor de mercado)', d, cnpj,
               valor_mercado / SUM(valor_mercado) OVER (PARTITION BY regra, variante, d)
        FROM universo
    """)

    print("5/6 Retorno mensal de cada carteira, com custo...")
    banco.execute(f"""
        CREATE OR REPLACE TABLE bt_mensal AS
        WITH bruto AS (
            SELECT c.regra, c.variante, c.estrategia, c.d, x.d_seguinte, COUNT(*) AS acoes,
                   SUM(c.peso * r.retorno) AS retorno_bruto
            FROM bt_carteiras AS c
            JOIN bt_datas AS x USING (d)
            JOIN bt_retornos AS r USING (d, cnpj)
            WHERE x.d_seguinte IS NOT NULL
            GROUP BY ALL
        ),
        giro AS (
            SELECT c.regra, c.variante, c.estrategia, c.d,
                   1 - COUNT(p.cnpj) / COUNT(*) AS giro
            FROM bt_carteiras AS c
            JOIN bt_datas AS x USING (d)
            LEFT JOIN bt_carteiras AS p
                   ON p.regra = c.regra AND p.variante = c.variante AND p.estrategia = c.estrategia
                  AND p.cnpj = c.cnpj AND p.d = x.d_anterior
            GROUP BY ALL
        )
        SELECT b.*, g.giro, b.retorno_bruto - {CUSTO} * g.giro AS retorno
        FROM bruto AS b JOIN giro AS g USING (regra, variante, estrategia, d)
    """)

    print("6/6 Ibovespa como referência...")
    banco.execute(f"""
        CREATE OR REPLACE TABLE bt_ibovespa AS
        WITH precos AS (
            SELECT x.d, x.d_seguinte,
                   (SELECT arg_max(preco_fechamento, data) FROM cotacoes
                    WHERE ticker = 'IBOV11' AND data > x.d - INTERVAL {DIAS_PRECO} DAY AND data <= x.d) AS inicio,
                   (SELECT arg_max(preco_fechamento, data) FROM cotacoes
                    WHERE ticker = 'IBOV11' AND data > x.d AND data <= x.d_seguinte) AS fim
            FROM bt_datas AS x WHERE x.d_seguinte IS NOT NULL
        )
        SELECT d, d_seguinte, fim / inicio - 1 AS retorno FROM precos WHERE inicio > 0 AND fim > 0
    """)


RESUMO = """
    WITH series AS (
        SELECT regra, variante, estrategia, d, retorno, giro, acoes FROM bt_mensal
        UNION ALL
        SELECT 'normal', 'sem viés', 'Ibovespa (com dividendos)', d, retorno, NULL, NULL FROM bt_ibovespa
    ),
    acumulado AS (
        SELECT *, exp(SUM(ln(1 + retorno)) OVER w) AS valor
        FROM series
        WINDOW w AS (PARTITION BY regra, variante, estrategia ORDER BY d ROWS UNBOUNDED PRECEDING)
    ),
    quedas AS (
        SELECT *, 1 - valor / MAX(valor) OVER (PARTITION BY regra, variante, estrategia ORDER BY d
                                              ROWS UNBOUNDED PRECEDING) AS queda
        FROM acumulado
    )
    SELECT regra, variante, estrategia, COUNT(*) AS meses,
           round(100 * (exp(SUM(ln(1 + retorno)) * 12 / COUNT(*)) - 1), 1) AS retorno_ao_ano_pct,
           round(100 * stddev_samp(retorno) * sqrt(12), 1) AS volatilidade_pct,
           round(100 * MAX(queda), 1) AS maior_queda_pct,
           round((exp(SUM(ln(1 + retorno)) * 12 / COUNT(*)) - 1) / (stddev_samp(retorno) * sqrt(12)), 2)
               AS retorno_por_risco,
           round(100 * (exp(SUM(ln(1 + retorno))) - 1), 0) AS retorno_total_pct,
           round(AVG(acoes), 0) AS acoes_media, round(100 * AVG(giro), 0) AS giro_medio_pct
    FROM quedas
    GROUP BY regra, variante, estrategia
"""


def main():
    banco = duckdb.connect(BANCO)
    if not banco.sql("SELECT * FROM duckdb_functions() WHERE function_name = 'indicadores_em'").fetchall():
        raise SystemExit("Falta a consulta indicadores_em. Rode antes: python src/montar_indicadores.py")
    montar(banco)
    banco.execute(f"CREATE OR REPLACE TABLE bt_resumo AS {RESUMO}")

    mostrar(banco, "1. Universo e tamanho das carteiras (versão honesta: normal, sem viés), por ano", """
        SELECT year(d) AS ano, COUNT(DISTINCT d) AS meses,
               round(COUNT(*) FILTER (WHERE estrategia = 'universo (peso igual)') / COUNT(DISTINCT d)) AS universo,
               round(COUNT(*) FILTER (WHERE estrategia = 'valor') / COUNT(DISTINCT d)) AS valor,
               round(COUNT(*) FILTER (WHERE estrategia = 'qualidade') / COUNT(DISTINCT d)) AS qualidade,
               round(COUNT(*) FILTER (WHERE estrategia = 'valor + qualidade') / COUNT(DISTINCT d)) AS combinada
        FROM bt_carteiras WHERE regra = 'normal' AND variante = 'sem viés'
        GROUP BY ano ORDER BY ano
    """)

    mostrar(banco, "2. Resultado (normal, sem viés), retornos só de preço, depois dos custos", """
        SELECT estrategia, meses, retorno_ao_ano_pct, volatilidade_pct, maior_queda_pct, retorno_por_risco,
               retorno_total_pct, acoes_media, giro_medio_pct
        FROM bt_resumo WHERE regra = 'normal' AND variante = 'sem viés'
        ORDER BY retorno_ao_ano_pct DESC
    """)

    mostrar(banco, "3. Retorno em cada ano, % (normal, sem viés)", """
        SELECT year(d_seguinte) AS ano,
               round(100 * (exp(SUM(ln(1 + retorno)) FILTER (WHERE estrategia = 'valor')) - 1), 1) AS valor,
               round(100 * (exp(SUM(ln(1 + retorno)) FILTER (WHERE estrategia = 'qualidade')) - 1), 1) AS qualidade,
               round(100 * (exp(SUM(ln(1 + retorno)) FILTER (WHERE estrategia = 'valor + qualidade')) - 1), 1)
                   AS combinada,
               round(100 * (exp(SUM(ln(1 + retorno)) FILTER (WHERE estrategia = 'universo (peso igual)')) - 1), 1)
                   AS universo_igual,
               round(100 * (exp(SUM(ln(1 + retorno))
                     FILTER (WHERE estrategia = 'universo (peso por valor de mercado)')) - 1), 1) AS universo_valor,
               (SELECT round(100 * (exp(SUM(ln(1 + i.retorno))) - 1), 1) FROM bt_ibovespa AS i
                WHERE year(i.d_seguinte) = year(m.d_seguinte)) AS ibovespa
        FROM bt_mensal AS m WHERE regra = 'normal' AND variante = 'sem viés'
        GROUP BY ano ORDER BY ano
    """)

    mostrar(banco, "4. Os dois efeitos: viés de sobrevivência e correções tardias (retorno ao ano, %)", """
        SELECT estrategia,
               MAX(retorno_ao_ano_pct) FILTER (WHERE regra = 'normal' AND variante = 'sem viés') AS honesta,
               MAX(retorno_ao_ano_pct) FILTER (WHERE regra = 'normal' AND variante = 'com viés') AS com_vies,
               round(MAX(retorno_ao_ano_pct) FILTER (WHERE regra = 'normal' AND variante = 'com viés')
                     - MAX(retorno_ao_ano_pct) FILTER (WHERE regra = 'normal' AND variante = 'sem viés'), 1)
                   AS efeito_vies,
               MAX(retorno_ao_ano_pct) FILTER (WHERE regra = 'conservadora' AND variante = 'sem viés')
                   AS conservadora,
               round(MAX(retorno_ao_ano_pct) FILTER (WHERE regra = 'normal' AND variante = 'sem viés')
                     - MAX(retorno_ao_ano_pct) FILTER (WHERE regra = 'conservadora' AND variante = 'sem viés'), 1)
                   AS efeito_correcoes
        FROM bt_resumo WHERE estrategia NOT LIKE 'Ibovespa%'
        GROUP BY estrategia ORDER BY estrategia
    """)

    mostrar(banco, "5. Auditoria: os 10 maiores retornos mensais de ações do universo (procurar erro de dado)", """
        SELECT left(b.empresa, 28) AS empresa, r.d, r.classe, r.preco_inicio, r.preco_fim, r.data_fim,
               round(r.fator_eventos, 4) AS fator_eventos, round(100 * r.retorno, 1) AS retorno_pct
        FROM bt_retornos AS r
        JOIN bt_base AS b ON b.regra = 'normal' AND b.d = r.d AND b.cnpj = r.cnpj
        WHERE b.alerta IS NULL AND b.volume_medio_diario >= 1e6
        ORDER BY abs(r.retorno) DESC LIMIT 10
    """)

    mostrar(banco, "6. Quantas ações do universo pararam de negociar durante o mês (ficaram com o último preço)", """
        SELECT year(r.d) AS ano, COUNT(*) FILTER (WHERE r.data_fim IS NULL OR r.data_fim < r.d_seguinte - 10)
                   AS pararam, COUNT(*) AS acoes_mes
        FROM bt_retornos AS r
        JOIN bt_base AS b ON b.regra = 'normal' AND b.d = r.d AND b.cnpj = r.cnpj
        WHERE b.alerta IS NULL AND b.volume_medio_diario >= 1e6
        GROUP BY ano ORDER BY ano
    """)

    mostrar(banco, "7. A carteira valor + qualidade mais recente (normal, sem viés)", """
        SELECT c.d, left(b.empresa, 34) AS empresa, round(b.ev_ebit, 1) AS ev_ebit, round(100 * b.roe, 1) AS roe_pct,
               round(b.valor_mercado / 1e9, 1) AS valor_mercado_bi, round(b.volume_medio_diario / 1e6, 1) AS volume_dia_mi
        FROM bt_carteiras AS c
        JOIN bt_base AS b ON b.regra = c.regra AND b.d = c.d AND b.cnpj = c.cnpj
        WHERE c.regra = 'normal' AND c.variante = 'sem viés' AND c.estrategia = 'valor + qualidade'
          AND c.d = (SELECT MAX(d) FROM bt_datas)
        ORDER BY b.ev_ebit
    """)

    banco.close()
    print(f"\nTabelas bt_datas, bt_base, bt_retornos, bt_carteiras, bt_mensal, bt_ibovespa e bt_resumo salvas em {BANCO}")
    print("Projeto de estudo: resultado passado não garante resultado futuro e nada aqui é recomendação.")


if __name__ == "__main__":
    main()