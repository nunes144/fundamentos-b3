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
  4. Retorno de cada ação até a próxima data de formação = retorno de preço + dividendos:
       - preço: fechamento da classe mais negociada (ON ou PN), ajustado por desdobramentos e grupamentos
         (tabela eventos). Ação que para de negociar fica com o último preço do mês (uma falência entra
         como perda, uma oferta de compra pelo preço pago);
       - dividendos: o que a empresa pagou no trimestre do mês (tabela dividendos, da DFC), dividido por 3
         e pelo valor de mercado na data de formação. Isso é medida de retorno, não critério de escolha:
         pode vir de um balanço divulgado depois, sem olhar o futuro nas decisões.
  5. Custo de negociação: 0,5% sobre a parte da carteira trocada no mês (compra + venda).

Duas referências de fora, ambas oficiais:
  - BOVA11, o fundo de índice que replica o Ibovespa (cotação da B3), que reinveste os dividendos;
  - Selic acumulada no mês (Banco Central, série 4390 do SGS): o que rendia deixar o dinheiro sem risco.
    O índice de Sharpe mede o retorno acima da Selic por unidade de risco.
O resultado só de preço continua calculado (coluna retorno_preco), para mostrar quanto vem dos dividendos.

A vantagem de cada carteira sobre o universo com peso igual (a referência certa, porque as carteiras também
têm peso igual) é testada com a estatística t da diferença mensal: acima de 2, é difícil que seja só sorte.

Três versões de cada carteira, para medir os dois efeitos que o projeto quer mostrar:
  - normal, sem viés:       a versão honesta (regra normal da Fase 4);
  - conservadora, sem viés: só usa um balanço depois da sua última versão (sem as correções tardias);
  - normal, COM viés:       o erro clássico: o universo só com as empresas que ainda existem hoje.

Uso:
    python src/backtest.py            # tudo (o passo 2 demora de 5 a 15 minutos)
    python src/backtest.py --reusar   # reaproveita os indicadores já calculados (bt_base) e refaz o resto
Antes: python src/montar_dividendos.py (tabela dividendos)
"""
import json
import os
import sys
import urllib.request
from datetime import date

import duckdb

BANCO = "data/fundamentos.duckdb"
INICIO = "2013-01-01"
VOLUME_MINIMO = 1e6   # R$ por dia, média de 30 dias
FRACAO = 0.2          # carteira = melhor quinto do universo
CUSTO = 0.005         # sobre a fração da carteira trocada no mês
DIAS_PRECO = 10
SELIC_URL = ("https://api.bcb.gov.br/dados/serie/bcdata.sgs.4390/dados?formato=json"
             "&dataInicial=01/01/2013&dataFinal={hoje}")
SELIC_ARQUIVO = "data/bcb/selic_mensal.json"


def baixar_selic():
    """Selic acumulada no mês (% ao mês), do Banco Central. Baixa de novo a cada execução."""
    os.makedirs(os.path.dirname(SELIC_ARQUIVO), exist_ok=True)
    url = SELIC_URL.format(hoje=date.today().strftime("%d/%m/%Y"))
    pedido = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(pedido, timeout=60) as resposta:
        dados = json.load(resposta)
    with open(SELIC_ARQUIVO, "w", encoding="utf-8") as arquivo:
        json.dump(dados, arquivo)
    return len(dados)


def mostrar(banco, titulo, sql, max_rows=60):
    print(f"\n=== {titulo} ===")
    banco.sql(sql).show(max_rows=max_rows, max_width=250)


def montar(banco, reusar):
    print("1/6 Datas de formação (último pregão de cada mês)...")
    banco.execute(f"""
        CREATE OR REPLACE TABLE bt_datas AS
        WITH fins AS (
            SELECT MAX(data) AS d FROM cotacoes WHERE data >= DATE '{INICIO}' GROUP BY year(data), month(data)
        )
        SELECT d, lag(d) OVER (ORDER BY d) AS d_anterior, lead(d) OVER (ORDER BY d) AS d_seguinte FROM fins
    """)

    existe = banco.sql("SELECT * FROM duckdb_tables() WHERE table_name = 'bt_base'").fetchall()
    if reusar and existe:
        print("2/6 Indicadores: reaproveitando a tabela bt_base já calculada")
        regras = ()
    else:
        print("2/6 Indicadores em cada data, nas duas regras (a parte demorada)...")
        banco.execute("DROP TABLE IF EXISTS bt_base")
        regras = ("normal", "conservadora")
    for regra in regras:
        criar = "CREATE TABLE bt_base AS" if regra == "normal" else "INSERT INTO bt_base"
        banco.execute(f"""
            {criar}
            SELECT '{regra}' AS regra, x.d, i.cnpj, i.empresa, i.plano_financeiro, i.valor_mercado,
                   i.volume_medio_diario, i.ev_ebit, i.roe, i.pl, i.pvp, i.alerta
            FROM bt_datas AS x, LATERAL (SELECT * FROM indicadores_em(x.d, '{regra}')) AS i
        """)

    print("3/6 Retorno de cada ação até a próxima data (preço + dividendos)...")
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
        ),
        dividendos_mes AS (
            SELECT p.d, p.cnpj, dv.pago_no_trimestre / 3 AS pago_no_mes
            FROM pares AS p
            JOIN dividendos AS dv ON dv.cnpj = p.cnpj
                 AND dv.trimestre_fim = last_day(date_trunc('quarter', p.d_seguinte) + INTERVAL 2 MONTH)
        ),
        valor_mercado AS (
            SELECT d, cnpj, MAX(valor_mercado) FILTER (WHERE regra = 'normal') AS valor_mercado
            FROM bt_base GROUP BY d, cnpj
        ),
        juntos AS (
            SELECT i.d, i.d_seguinte, i.cnpj, i.classe, i.preco_inicio, f.preco_fim, f.data_fim,
                   coalesce(a.fator, 1) AS fator_eventos,
                   coalesce(f.preco_fim * coalesce(a.fator, 1) / i.preco_inicio - 1, 0) AS retorno_preco,
                   coalesce(dm.pago_no_mes / nullif(vm.valor_mercado, 0), 0) AS dividendos
            FROM inicio AS i
            LEFT JOIN fim AS f USING (d, cnpj)
            LEFT JOIN ajuste AS a USING (d, cnpj)
            LEFT JOIN dividendos_mes AS dm USING (d, cnpj)
            LEFT JOIN valor_mercado AS vm USING (d, cnpj)
        )
        SELECT *, retorno_preco + dividendos AS retorno FROM juntos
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
                   SUM(c.peso * r.retorno) AS retorno_bruto,
                   SUM(c.peso * r.retorno_preco) AS retorno_bruto_preco,
                   SUM(c.peso * r.dividendos) AS dividendos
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
        SELECT b.*, g.giro, b.retorno_bruto - {CUSTO} * g.giro AS retorno,
               b.retorno_bruto_preco - {CUSTO} * g.giro AS retorno_preco
        FROM bruto AS b JOIN giro AS g USING (regra, variante, estrategia, d)
    """)

    print("6/6 Referências: BOVA11 (cotações da B3) e Selic (Banco Central)...")
    banco.execute("""
        CREATE OR REPLACE TABLE bt_bova11 AS
        SELECT CAST(strptime(substr(linha, 3, 8), '%Y%m%d') AS DATE) AS data,
               CAST(substr(linha, 109, 13) AS BIGINT) / 100.0 / CAST(substr(linha, 211, 7) AS INTEGER) AS preco
        FROM read_csv('data/b3/COTAHIST_A*.TXT', header=false, columns={'linha': 'VARCHAR'},
                      delim='\t', quote='', escape='', auto_detect=false)
        WHERE substr(linha, 1, 2) = '01' AND trim(substr(linha, 13, 12)) = 'BOVA11'
          AND substr(linha, 25, 3) = '010'
    """)
    banco.execute(f"""
        CREATE OR REPLACE TABLE bt_referencias AS
        WITH bova AS (
            SELECT x.d, x.d_seguinte,
                   (SELECT arg_max(preco, data) FROM bt_bova11
                    WHERE data > x.d - INTERVAL {DIAS_PRECO} DAY AND data <= x.d) AS inicio,
                   (SELECT arg_max(preco, data) FROM bt_bova11
                    WHERE data > x.d AND data <= x.d_seguinte) AS fim
            FROM bt_datas AS x WHERE x.d_seguinte IS NOT NULL
        ),
        selic AS (
            SELECT CAST(strptime(data, '%d/%m/%Y') AS DATE) AS mes, CAST(valor AS DOUBLE) / 100 AS taxa
            FROM read_json('{SELIC_ARQUIVO}', format = 'array', columns = {{'data': 'VARCHAR', 'valor': 'VARCHAR'}})
        )
        SELECT b.d, b.d_seguinte,
               CASE WHEN b.inicio > 0 AND b.fim > 0 THEN b.fim / b.inicio - 1 END AS bova11,
               s.taxa AS selic
        FROM bova AS b
        LEFT JOIN selic AS s ON s.mes = date_trunc('month', b.d_seguinte)
    """)


RESUMO = """
    WITH series AS (
        SELECT regra, variante, estrategia, d, {coluna} AS retorno, giro, acoes FROM bt_mensal
        UNION ALL
        SELECT 'normal', 'sem viés', 'BOVA11 (Ibovespa, com dividendos)', d, bova11, NULL, NULL
        FROM bt_referencias WHERE bova11 IS NOT NULL
        UNION ALL
        SELECT 'normal', 'sem viés', 'Selic', d, selic, NULL, NULL FROM bt_referencias WHERE selic IS NOT NULL
    ),
    com_selic AS (
        SELECT s.*, r.selic FROM series AS s JOIN bt_referencias AS r USING (d) WHERE r.selic IS NOT NULL
    ),
    acumulado AS (
        SELECT *, exp(SUM(ln(1 + retorno)) OVER w) AS valor
        FROM com_selic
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
           round(AVG(retorno - selic) * 12 / nullif(stddev_samp(retorno - selic) * sqrt(12), 0), 2) AS sharpe,
           round(100 * (exp(SUM(ln(1 + retorno))) - 1), 0) AS retorno_total_pct,
           round(AVG(acoes), 0) AS acoes_media, round(100 * AVG(giro), 0) AS giro_medio_pct
    FROM quedas
    GROUP BY regra, variante, estrategia
"""


def main():
    banco = duckdb.connect(BANCO)
    if not banco.sql("SELECT * FROM duckdb_functions() WHERE function_name = 'indicadores_em'").fetchall():
        raise SystemExit("Falta a consulta indicadores_em. Rode antes: python src/montar_indicadores.py")
    if not banco.sql("SELECT * FROM duckdb_tables() WHERE table_name = 'dividendos'").fetchall():
        raise SystemExit("Falta a tabela dividendos. Rode antes: python src/montar_dividendos.py")
    print(f"0/6 Selic mensal do Banco Central: {baixar_selic()} meses")
    montar(banco, reusar="--reusar" in sys.argv)
    banco.execute(f"CREATE OR REPLACE TABLE bt_resumo AS {RESUMO.format(coluna='retorno')}")
    banco.execute(f"CREATE OR REPLACE TABLE bt_resumo_preco AS {RESUMO.format(coluna='retorno_preco')}")

    mostrar(banco, "1. Universo e tamanho das carteiras (versão honesta: normal, sem viés), por ano", """
        SELECT year(d) AS ano, COUNT(DISTINCT d) AS meses,
               round(COUNT(*) FILTER (WHERE estrategia = 'universo (peso igual)') / COUNT(DISTINCT d)) AS universo,
               round(COUNT(*) FILTER (WHERE estrategia = 'valor') / COUNT(DISTINCT d)) AS valor,
               round(COUNT(*) FILTER (WHERE estrategia = 'qualidade') / COUNT(DISTINCT d)) AS qualidade,
               round(COUNT(*) FILTER (WHERE estrategia = 'valor + qualidade') / COUNT(DISTINCT d)) AS combinada
        FROM bt_carteiras WHERE regra = 'normal' AND variante = 'sem viés'
        GROUP BY ano ORDER BY ano
    """)

    mostrar(banco, "2. Resultado (normal, sem viés), retorno total (preço + dividendos), depois dos custos", """
        SELECT estrategia, meses, retorno_ao_ano_pct, volatilidade_pct, maior_queda_pct, sharpe,
               retorno_total_pct, acoes_media, giro_medio_pct
        FROM bt_resumo WHERE regra = 'normal' AND variante = 'sem viés'
        ORDER BY retorno_ao_ano_pct DESC
    """)

    mostrar(banco, "2b. Quanto vem dos dividendos (retorno ao ano, %, normal, sem viés)", """
        SELECT t.estrategia, p.retorno_ao_ano_pct AS so_preco, t.retorno_ao_ano_pct AS com_dividendos,
               round(t.retorno_ao_ano_pct - p.retorno_ao_ano_pct, 1) AS diferenca,
               (SELECT round(100 * 12 * AVG(m.dividendos), 1) FROM bt_mensal AS m
                WHERE m.regra = t.regra AND m.variante = t.variante AND m.estrategia = t.estrategia)
                   AS dividendos_ao_ano_pct,
               p.sharpe AS sharpe_so_preco, t.sharpe AS sharpe_com_dividendos
        FROM bt_resumo AS t JOIN bt_resumo_preco AS p USING (regra, variante, estrategia)
        WHERE t.regra = 'normal' AND t.variante = 'sem viés'
          AND t.estrategia NOT LIKE 'BOVA11%' AND t.estrategia <> 'Selic'
        ORDER BY com_dividendos DESC
    """)

    mostrar(banco, "3. Retorno em cada ano, % (normal, sem viés, com dividendos)", """
        WITH anual AS (
            SELECT year(d_seguinte) AS ano, estrategia, exp(SUM(ln(1 + retorno))) - 1 AS r
            FROM bt_mensal WHERE regra = 'normal' AND variante = 'sem viés' GROUP BY ALL
            UNION ALL
            SELECT year(d_seguinte), 'bova11', exp(SUM(ln(1 + bova11))) - 1
            FROM bt_referencias WHERE bova11 IS NOT NULL GROUP BY ALL
            UNION ALL
            SELECT year(d_seguinte), 'selic', exp(SUM(ln(1 + selic))) - 1
            FROM bt_referencias WHERE selic IS NOT NULL GROUP BY ALL
        )
        SELECT ano,
               round(100 * MAX(r) FILTER (WHERE estrategia = 'valor'), 1) AS valor,
               round(100 * MAX(r) FILTER (WHERE estrategia = 'qualidade'), 1) AS qualidade,
               round(100 * MAX(r) FILTER (WHERE estrategia = 'valor + qualidade'), 1) AS combinada,
               round(100 * MAX(r) FILTER (WHERE estrategia = 'universo (peso igual)'), 1) AS universo_igual,
               round(100 * MAX(r) FILTER (WHERE estrategia = 'universo (peso por valor de mercado)'), 1)
                   AS universo_valor,
               round(100 * MAX(r) FILTER (WHERE estrategia = 'bova11'), 1) AS bova11,
               round(100 * MAX(r) FILTER (WHERE estrategia = 'selic'), 1) AS selic,
               round(100 * (MAX(r) FILTER (WHERE estrategia = 'bova11')
                     - MAX(r) FILTER (WHERE estrategia = 'universo (peso por valor de mercado)')), 1)
                   AS bova11_menos_universo_valor
        FROM anual
        WHERE ano IN (SELECT year(d_seguinte) FROM bt_mensal)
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
        FROM bt_resumo WHERE estrategia NOT LIKE 'BOVA11%' AND estrategia <> 'Selic'
        GROUP BY estrategia ORDER BY estrategia
    """)

    mostrar(banco, "5. Auditoria: os 15 maiores retornos mensais de preço e o maior salto de um pregão para o outro", f"""
        WITH maiores AS (
            SELECT r.*, b.empresa
            FROM bt_retornos AS r
            JOIN bt_base AS b ON b.regra = 'normal' AND b.d = r.d AND b.cnpj = r.cnpj
            WHERE b.alerta IS NULL AND b.volume_medio_diario >= {VOLUME_MINIMO}
            ORDER BY abs(r.retorno_preco) DESC LIMIT 15
        ),
        diarios AS (
            SELECT m.d, m.cnpj, pc.data, pc.ticker, pc.preco, pc.distribuicao,
                   pc.preco / lag(pc.preco) OVER w AS salto, lag(pc.distribuicao) OVER w AS distribuicao_anterior,
                   lag(pc.ticker) OVER w AS ticker_anterior
            FROM maiores AS m
            JOIN precos_classe AS pc ON pc.cnpj = m.cnpj AND pc.classe = m.classe
                 AND pc.data >= m.d AND pc.data <= m.d_seguinte
            WINDOW w AS (PARTITION BY m.d, m.cnpj ORDER BY pc.data)
        ),
        pior_dia AS (
            SELECT * FROM diarios WHERE salto IS NOT NULL
            QUALIFY row_number() OVER (PARTITION BY d, cnpj ORDER BY abs(ln(salto)) DESC) = 1
        )
        SELECT left(m.empresa, 26) AS empresa, m.d, round(100 * m.retorno_preco, 1) AS retorno_pct,
               round(m.fator_eventos, 3) AS fator_eventos, p.data AS dia_do_salto,
               round(p.salto, 3) AS salto, p.distribuicao_anterior || '->' || p.distribuicao AS distribuicao,
               p.ticker_anterior || '->' || p.ticker AS ticker
        FROM maiores AS m LEFT JOIN pior_dia AS p USING (d, cnpj)
        ORDER BY abs(m.retorno_preco) DESC
    """)

    mostrar(banco, "6. Quantas ações do universo pararam de negociar durante o mês (ficaram com o último preço)", f"""
        SELECT year(r.d) AS ano, COUNT(*) FILTER (WHERE r.data_fim IS NULL OR r.data_fim < r.d_seguinte - 10)
                   AS pararam, COUNT(*) AS acoes_mes
        FROM bt_retornos AS r
        JOIN bt_base AS b ON b.regra = 'normal' AND b.d = r.d AND b.cnpj = r.cnpj
        WHERE b.alerta IS NULL AND b.volume_medio_diario >= {VOLUME_MINIMO}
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

    mostrar(banco, "8. A vantagem sobre o universo (peso igual) é real ou sorte? (normal, sem viés)", """
        WITH excesso AS (
            SELECT m.estrategia, m.d, m.d_seguinte, m.retorno, u.retorno AS retorno_universo,
                   m.retorno - u.retorno AS excesso
            FROM bt_mensal AS m
            JOIN bt_mensal AS u ON u.regra = m.regra AND u.variante = m.variante AND u.d = m.d
                 AND u.estrategia = 'universo (peso igual)'
            WHERE m.regra = 'normal' AND m.variante = 'sem viés' AND m.estrategia <> 'universo (peso igual)'
        ),
        anual AS (
            SELECT estrategia, year(d_seguinte) AS ano,
                   exp(SUM(ln(1 + retorno))) - exp(SUM(ln(1 + retorno_universo))) AS diferenca
            FROM excesso GROUP BY ALL
        )
        SELECT e.estrategia, COUNT(*) AS meses,
               round(100 * 12 * AVG(e.excesso), 1) AS vantagem_media_ao_ano_pct,
               round(AVG(e.excesso) / (stddev_samp(e.excesso) / sqrt(COUNT(*))), 2) AS estatistica_t,
               round(100 * AVG(CASE WHEN e.excesso > 0 THEN 1 ELSE 0 END), 0) AS pct_meses_ganhando,
               (SELECT COUNT(*) FILTER (WHERE a.diferenca > 0) || ' de ' || COUNT(*) FROM anual AS a
                WHERE a.estrategia = e.estrategia) AS anos_ganhando
        FROM excesso AS e GROUP BY e.estrategia ORDER BY vantagem_media_ao_ano_pct DESC
    """)

    mostrar(banco, "9. Auditoria dos dividendos: os 15 maiores rendimentos de um mês (universo)", f"""
        SELECT left(b.empresa, 30) AS empresa, r.d, round(100 * r.dividendos, 1) AS dividendos_mes_pct,
               round(dv.pago_no_trimestre / 1e9, 2) AS pago_trimestre_bi, round(b.valor_mercado / 1e9, 1) AS valor_mercado_bi,
               round(100 * r.retorno_preco, 1) AS retorno_preco_pct
        FROM bt_retornos AS r
        JOIN bt_base AS b ON b.regra = 'normal' AND b.d = r.d AND b.cnpj = r.cnpj
        LEFT JOIN dividendos AS dv ON dv.cnpj = r.cnpj
             AND dv.trimestre_fim = last_day(date_trunc('quarter', r.d_seguinte) + INTERVAL 2 MONTH)
        WHERE b.alerta IS NULL AND b.volume_medio_diario >= {VOLUME_MINIMO}
        ORDER BY r.dividendos DESC LIMIT 15
    """)

    mostrar(banco, "10. Empresas líquidas deixadas de fora por alerta (valor de mercado impossível)", f"""
        SELECT left(any_value(empresa), 30) AS empresa, any_value(alerta) AS alerta, MIN(d) AS primeiro_mes,
               MAX(d) AS ultimo_mes, COUNT(*) AS meses, round(median(valor_mercado) / 1e6, 0) AS valor_mercado_mi,
               round(median(volume_medio_diario) / 1e6, 1) AS volume_dia_mi, round(median(pvp), 3) AS pvp
        FROM bt_base
        WHERE regra = 'normal' AND alerta IS NOT NULL AND volume_medio_diario >= {VOLUME_MINIMO}
        GROUP BY cnpj ORDER BY primeiro_mes
    """)

    banco.close()
    print(f"\nTabelas bt_datas, bt_base, bt_retornos, bt_carteiras, bt_mensal, bt_referencias, bt_resumo e"
          f" bt_resumo_preco salvas em {BANCO}")
    print("Projeto de estudo: resultado passado não garante resultado futuro e nada aqui é recomendação.")


if __name__ == "__main__":
    main()
