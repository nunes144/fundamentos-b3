"""Fase 7: as consultas do painel do analista, num lugar só.

O app Streamlit (painel.py) e a página estática (exportar_painel.py) usam estas mesmas funções, para os dois
mostrarem exatamente os mesmos números. Todas só leem o banco (conexão read_only) e devolvem tabelas do
pandas. Precisam das tabelas das Fases 5 e 6 (indicadores_em, bt_base, bt_mensal, dividendos...).
"""
import duckdb

BANCO = "data/fundamentos.duckdb"
VOLUME_MINIMO = 1e6  # o mesmo filtro de liquidez do backtest
FRACAO = 0.2         # carteira = melhor quinto do universo, como no backtest

ESTRATEGIAS = ["valor", "valor + qualidade", "qualidade", "universo (peso igual)",
               "universo (peso por valor de mercado)"]


def conectar():
    return duckdb.connect(BANCO, read_only=True)


# ---------- listas para os menus ----------

def datas(banco):
    """Datas de formação do backtest (último pregão de cada mês), da mais recente para a mais antiga."""
    return [linha[0] for linha in banco.sql("SELECT d FROM bt_datas ORDER BY d DESC").fetchall()]


def empresas(banco):
    """Empresas que já estiveram no universo do backtest, com o nome mais recente."""
    return banco.sql("""
        SELECT cnpj, arg_max(empresa, d) AS empresa, MIN(d) AS primeiro_mes, MAX(d) AS ultimo_mes
        FROM bt_base WHERE regra = 'normal'
        GROUP BY cnpj ORDER BY empresa
    """).df()


# ---------- ficha da empresa ----------

def ficha_na_data(banco, cnpj, data, regra="normal"):
    """Tudo o que se sabia da empresa na data: último balanço, 12 meses, ações, preço e indicadores."""
    return banco.sql("SELECT * FROM indicadores_em(CAST(? AS DATE), ?) WHERE cnpj = ?",
                     params=[data, regra, cnpj]).df()


def ficha_historico(banco, cnpj):
    """Indicadores no último pregão de cada mês, cada um com o que se sabia naquele dia."""
    return banco.sql("""
        SELECT d AS data, valor_mercado / 1e9 AS valor_mercado_bi, pl, pvp, ev_ebit, 100 * roe AS roe_pct,
               volume_medio_diario / 1e6 AS volume_dia_mi, alerta
        FROM bt_base WHERE regra = 'normal' AND cnpj = ? ORDER BY d
    """, params=[cnpj]).df()


def ficha_dividendos(banco, cnpj):
    """Dividendos e JCP pagos por ano (DFC) e o rendimento sobre o valor de mercado no começo do ano."""
    return banco.sql("""
        WITH pagos AS (
            SELECT year(trimestre_fim) AS ano, SUM(pago_no_trimestre) AS pago, COUNT(*) AS trimestres
            FROM dividendos WHERE cnpj = ? GROUP BY ano
        ),
        inicio AS (
            SELECT year(d) + 1 AS ano, arg_max(valor_mercado, d) AS valor_mercado
            FROM bt_base WHERE regra = 'normal' AND cnpj = ? AND month(d) = 12 GROUP BY ALL
        )
        SELECT p.ano, p.trimestres, p.pago / 1e9 AS pago_bi, i.valor_mercado / 1e9 AS valor_mercado_inicio_bi,
               100 * p.pago / i.valor_mercado AS rendimento_pct
        FROM pagos AS p LEFT JOIN inicio AS i USING (ano)
        WHERE p.ano >= 2013 ORDER BY p.ano
    """, params=[cnpj, cnpj]).df()


def ficha_carteiras(banco, cnpj):
    """Em quantos meses a empresa esteve em cada carteira (versão honesta) e quando foi a última vez."""
    return banco.sql("""
        SELECT estrategia, COUNT(*) AS meses, MIN(d) AS primeira_vez, MAX(d) AS ultima_vez
        FROM bt_carteiras
        WHERE regra = 'normal' AND variante = 'sem viés' AND cnpj = ? AND estrategia NOT LIKE 'universo%'
        GROUP BY estrategia ORDER BY meses DESC
    """, params=[cnpj]).df()


# ---------- triagem ----------

def triagem(banco, data, regra="normal", volume_minimo=VOLUME_MINIMO, incluir_financeiras=True):
    """Universo da data com os indicadores e a posição de cada empresa nos rankings do backtest.

    posicao_valor: 1 = menor EV/EBIT positivo; posicao_qualidade: 1 = maior ROE;
    posicao_combinada: 1 = menor soma das duas (só quem tem as duas), como na carteira valor + qualidade.
    Empates são desfeitos pelo CNPJ, exatamente como no backtest.
    """
    return banco.sql("""
        WITH universo AS (
            SELECT * FROM indicadores_em(CAST(? AS DATE), ?)
            WHERE alerta IS NULL AND volume_medio_diario >= ? AND (? OR NOT plano_financeiro)
        ),
        posicoes AS (
            SELECT *,
                   CASE WHEN ev_ebit > 0 THEN row_number() OVER (PARTITION BY ev_ebit > 0 ORDER BY ev_ebit, cnpj) END
                       AS posicao_valor,
                   CASE WHEN roe IS NOT NULL THEN
                        row_number() OVER (PARTITION BY roe IS NOT NULL ORDER BY roe DESC, cnpj) END
                       AS posicao_qualidade
            FROM universo
        ),
        soma AS (
            SELECT *,
                   CASE WHEN ev_ebit > 0 AND roe IS NOT NULL THEN
                        row_number() OVER (PARTITION BY ev_ebit > 0 AND roe IS NOT NULL ORDER BY ev_ebit, cnpj)
                        + row_number() OVER (PARTITION BY ev_ebit > 0 AND roe IS NOT NULL ORDER BY roe DESC, cnpj)
                   END AS soma_posicoes
            FROM posicoes
        )
        SELECT cnpj, empresa, plano_financeiro AS financeira, valor_mercado / 1e9 AS valor_mercado_bi,
               volume_medio_diario / 1e6 AS volume_dia_mi, pl, pvp, ev_ebit, 100 * roe AS roe_pct,
               100 * margem_ebit AS margem_ebit_pct, 100 * margem_liquida AS margem_liquida_pct,
               divida_liquida_pl, posicao_valor, posicao_qualidade,
               CASE WHEN soma_posicoes IS NOT NULL THEN row_number() OVER (
                   PARTITION BY soma_posicoes IS NOT NULL ORDER BY soma_posicoes, cnpj) END AS posicao_combinada,
               divulgado_em AS balanco_divulgado_em, data_balanco
        FROM soma
        ORDER BY posicao_combinada NULLS LAST, posicao_valor NULLS LAST
    """, params=[data, regra, volume_minimo, incluir_financeiras]).df()


# ---------- backtest ----------

def backtest_resumo(banco, coluna="retorno"):
    """A tabela-resumo do backtest (versão honesta): com dividendos (retorno) ou só preço (retorno_preco)."""
    tabela = "bt_resumo" if coluna == "retorno" else "bt_resumo_preco"
    return banco.sql(f"""
        SELECT estrategia, retorno_ao_ano_pct, volatilidade_pct, maior_queda_pct, sharpe, retorno_total_pct,
               acoes_media, giro_medio_pct
        FROM {tabela} WHERE regra = 'normal' AND variante = 'sem viés'
        ORDER BY retorno_ao_ano_pct DESC
    """).df()


def backtest_curvas(banco, coluna="retorno"):
    """Quanto vale cada R$ 1 investido em janeiro de 2013, mês a mês (uma coluna por estratégia)."""
    curvas = banco.sql(f"""
        WITH series AS (
            SELECT estrategia, d, d_seguinte, {coluna} AS r FROM bt_mensal
            WHERE regra = 'normal' AND variante = 'sem viés'
            UNION ALL SELECT 'BOVA11', d, d_seguinte, bova11 FROM bt_referencias WHERE bova11 IS NOT NULL
            UNION ALL SELECT 'Selic', d, d_seguinte, selic FROM bt_referencias WHERE selic IS NOT NULL
        )
        SELECT d_seguinte AS data, estrategia,
               exp(SUM(ln(1 + r)) OVER (PARTITION BY estrategia ORDER BY d ROWS UNBOUNDED PRECEDING)) AS valor
        FROM series
    """).df()
    return curvas.pivot(index="data", columns="estrategia", values="valor").sort_index()


def backtest_anual(banco):
    """Retorno de cada ano, % (com dividendos), por estratégia, BOVA11 e Selic."""
    anual = banco.sql("""
        WITH series AS (
            SELECT estrategia, d_seguinte, retorno AS r FROM bt_mensal WHERE regra = 'normal' AND variante = 'sem viés'
            UNION ALL SELECT 'BOVA11', d_seguinte, bova11 FROM bt_referencias WHERE bova11 IS NOT NULL
            UNION ALL SELECT 'Selic', d_seguinte, selic FROM bt_referencias WHERE selic IS NOT NULL
        )
        SELECT year(d_seguinte) AS ano, estrategia, 100 * (exp(SUM(ln(1 + r))) - 1) AS retorno_pct
        FROM series GROUP BY ALL
    """).df()
    return anual.pivot(index="ano", columns="estrategia", values="retorno_pct").sort_index()


def backtest_vantagem(banco):
    """A vantagem sobre o universo com peso igual: média ao ano, estatística t, meses e anos ganhando."""
    return banco.sql("""
        WITH excesso AS (
            SELECT m.estrategia, m.d_seguinte, m.retorno, u.retorno AS retorno_universo, m.retorno - u.retorno AS x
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
        SELECT e.estrategia, 100 * 12 * AVG(e.x) AS vantagem_ao_ano_pct,
               AVG(e.x) / (stddev_samp(e.x) / sqrt(COUNT(*))) AS estatistica_t,
               100 * AVG(CASE WHEN e.x > 0 THEN 1 ELSE 0 END) AS pct_meses_ganhando,
               (SELECT COUNT(*) FILTER (WHERE a.diferenca > 0) || ' de ' || COUNT(*) FROM anual AS a
                WHERE a.estrategia = e.estrategia) AS anos_ganhando
        FROM excesso AS e GROUP BY e.estrategia ORDER BY vantagem_ao_ano_pct DESC
    """).df()


def backtest_efeitos(banco):
    """Viés de sobrevivência e correções tardias, em pontos de retorno ao ano."""
    return banco.sql("""
        SELECT estrategia,
               MAX(retorno_ao_ano_pct) FILTER (WHERE regra = 'normal' AND variante = 'sem viés') AS honesta,
               MAX(retorno_ao_ano_pct) FILTER (WHERE regra = 'normal' AND variante = 'com viés')
                 - MAX(retorno_ao_ano_pct) FILTER (WHERE regra = 'normal' AND variante = 'sem viés') AS efeito_vies,
               MAX(retorno_ao_ano_pct) FILTER (WHERE regra = 'normal' AND variante = 'sem viés')
                 - MAX(retorno_ao_ano_pct) FILTER (WHERE regra = 'conservadora' AND variante = 'sem viés')
                   AS efeito_correcoes
        FROM bt_resumo WHERE estrategia NOT LIKE 'BOVA11%' AND estrategia <> 'Selic'
        GROUP BY estrategia ORDER BY estrategia
    """).df()


# ---------- carteira atual ----------

def carteira_atual(banco, estrategia):
    """A carteira na data de formação mais recente (versão honesta), com o motivo de cada ação estar nela.

    Os rankings são os mesmos do backtest: posição em EV/EBIT (1 = mais barata) e em ROE (1 = mais rentável),
    entre as empresas do universo da data.
    """
    return banco.sql("""
        WITH ultima AS (SELECT MAX(d) AS d FROM bt_carteiras),
        universo AS (
            SELECT b.* FROM bt_base AS b, ultima
            WHERE b.regra = 'normal' AND b.d = ultima.d AND b.alerta IS NULL AND b.volume_medio_diario >= ?
        ),
        posicoes AS (
            SELECT cnpj,
                   CASE WHEN ev_ebit > 0 THEN row_number() OVER (PARTITION BY ev_ebit > 0 ORDER BY ev_ebit, cnpj) END
                       AS posicao_valor,
                   CASE WHEN roe IS NOT NULL THEN
                        row_number() OVER (PARTITION BY roe IS NOT NULL ORDER BY roe DESC, cnpj) END
                       AS posicao_qualidade,
                   COUNT(*) OVER () AS universo
            FROM universo
        )
        SELECT c.d AS data, b.empresa, b.valor_mercado / 1e9 AS valor_mercado_bi, b.ev_ebit, 100 * b.roe AS roe_pct,
               b.pl, b.pvp, p.posicao_valor, p.posicao_qualidade, p.universo,
               b.volume_medio_diario / 1e6 AS volume_dia_mi, 100 * c.peso AS peso_pct
        FROM bt_carteiras AS c
        JOIN ultima ON c.d = ultima.d
        JOIN bt_base AS b ON b.regra = c.regra AND b.d = c.d AND b.cnpj = c.cnpj
        LEFT JOIN posicoes AS p ON p.cnpj = c.cnpj
        WHERE c.regra = 'normal' AND c.variante = 'sem viés' AND c.estrategia = ?
        ORDER BY p.posicao_valor NULLS LAST, p.posicao_qualidade
    """, params=[VOLUME_MINIMO, estrategia]).df()


def carteira_mudancas(banco, estrategia):
    """O que entrou e o que saiu da carteira na última data de formação, comparada com a anterior."""
    return banco.sql("""
        WITH ultimas AS (SELECT DISTINCT d FROM bt_carteiras ORDER BY d DESC LIMIT 2),
        atual AS (SELECT MAX(d) AS d FROM ultimas), anterior AS (SELECT MIN(d) AS d FROM ultimas),
        agora AS (
            SELECT cnpj FROM bt_carteiras WHERE regra = 'normal' AND variante = 'sem viés' AND estrategia = ?
              AND d = (SELECT d FROM atual)
        ),
        antes AS (
            SELECT cnpj FROM bt_carteiras WHERE regra = 'normal' AND variante = 'sem viés' AND estrategia = ?
              AND d = (SELECT d FROM anterior)
        )
        SELECT 'entrou' AS mudanca, arg_max(b.empresa, b.d) AS empresa FROM agora
        JOIN bt_base AS b USING (cnpj) WHERE cnpj NOT IN (SELECT cnpj FROM antes) GROUP BY cnpj
        UNION ALL
        SELECT 'saiu', arg_max(b.empresa, b.d) FROM antes
        JOIN bt_base AS b USING (cnpj) WHERE cnpj NOT IN (SELECT cnpj FROM agora) GROUP BY cnpj
        ORDER BY mudanca, empresa
    """, params=[estrategia, estrategia]).df()