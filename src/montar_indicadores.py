"""Fase 5, etapa 4: valor de mercado e indicadores de cada empresa em qualquer data, sem olhar o futuro.

1. Ponte completa empresa <-> ação (tabela acoes). O formulário cadastral (FCA) não traz todos os códigos:
   faltavam, por exemplo, VALE5, CSNA3 e AMBV4. O código ISIN de cada papel na B3 (ex.: BRVALEACNPA3) tem,
   nas posições 3 a 6, o código do emissor (VALE). Se um papel da ponte do FCA tem esse emissor, os outros
   papéis do mesmo emissor são da mesma empresa (desde que o emissor aponte para um único CNPJ).

2. Preço por classe (tabela precos_classe): para cada empresa, dia e classe (ON ou PN), o fechamento do
   papel mais negociado do dia.

3. Número de ações em circulação (tabela acoes_em_circulacao): total menos tesouraria, por balanço.
   A investigação da etapa anterior mostrou que a unidade (ações ou milhares de ações) NÃO segue a escala do
   balanço, e que a mesma empresa pode mudar de formato (o Banestes passou de milhares para unidades em 2026).
   A regra adotada, para cada balanço:
     - número vindo do formulário de referência (FRE, anos 2010-2019): sempre em unidades. A validação em
       montar_acoes.py mostrou isso: quando o balanço informa em milhares, o FRE é exatamente 1.000 vezes
       maior (4.455 balanços); o contrário quase nunca acontece (2 balanços). Decidir o FRE pelo P/VP pode
       errar em empresas com P/VP real abaixo de 0,1 (em crise): multiplicar por 1.000 cai na faixa plausível;
     - número vindo do próprio balanço (DFP/ITR, 2020 em diante): calcula o P/VP no fim do período nas
       duas hipóteses; como elas diferem 1.000 vezes e a faixa plausível (0,1 a 20) cobre só 200 vezes, no
       máximo uma cai na faixa: essa é a unidade do balanço;
     - se nenhuma cai (em geral, a ação não negociou perto da data), usa a unidade do balanço decidido
       mais recente ANTERIOR da mesma empresa e da mesma fonte; se não houver, a do balanço decidido seguinte;
     - se a empresa não tem nenhum balanço decidido, o balanço fica sem número de ações.
   É uma decisão sobre o formato do dado (mil ou unidade), não sobre o seu valor.

4. Desdobramentos e grupamentos (tabela eventos). O número de ações vem do último documento público (FRE
   ou balanço); se depois dele a empresa desdobrou ou grupou as ações, o preço do dia já é o novo e o
   valor de mercado sai errado pelo fator do evento (a investigação achou Kepler Weber 50:1, Santander
   55:1, Banco da Amazônia 100:1). Um evento é um pregão em que, no mesmo código, o preço salta mais de
   25% para cima ou para baixo E o número de distribuição da B3 muda (a ação ficou "ex" algum direito);
   um salto sem mudança de distribuição é notícia, não evento. O número de ações é multiplicado pelo
   inverso do salto (preço caiu à metade = ações dobraram) em todos os eventos entre a data da contagem
   e a data da consulta. Só usa preços até a data da consulta: não olha o futuro.
   Data da contagem: no FRE, a data de entrega. No balanço (DFP/ITR), a data de referência; mas se houve
   evento entre a data de referência e a entrega do balanço e o número de ações informado já mudou pelo
   fator desse evento em relação ao balanço anterior (diferença de até 20%), a empresa informou o número
   de depois do evento (caso da Magazine Luiza, desdobramento de 4 para 1 em outubro de 2020, informado no
   balanço de 30/09/2020): a contagem passa a valer da data de entrega, e o evento não é aplicado de novo.
   Contagem de antes do IPO não vale depois dele: antes de abrir o capital, a empresa tem poucas ações
   (a Auren informava 1.000, a Smartfit 23 mil); no IPO emite milhões, sem salto de preço. Uma contagem
   com data anterior ao primeiro pregão da empresa na B3 (coluna antes_do_ipo) não é usada: a empresa fica
   sem valor de mercado até sair o primeiro balanço depois do IPO (de 1 a 4 meses).

5. A consulta indicadores_em(data, regra): para cada empresa conhecida na data (Fase 4) com ação negociada
   nos 10 dias anteriores e contagem de ações de no máximo 24 meses: valor de mercado, liquidez e os
   indicadores
     P/L = valor de mercado / lucro 12m        P/VP = valor de mercado / patrimônio líquido
     EV/EBIT = (valor de mercado + dívida líquida) / EBIT 12m
     ROE = lucro 12m / patrimônio líquido       margens EBIT e líquida = EBIT ou lucro / receita 12m
     dívida líquida / patrimônio = (empréstimos de curto e longo prazo - caixa) / patrimônio
   Os múltiplos só são calculados com denominador positivo (P/L de empresa com prejuízo não faz sentido).
   Em bancos e outras financeiras (plano_financeiro) não existe dívida líquida nem EBIT no sentido usual:
   dívida líquida, EV/EBIT, margem EBIT e dívida líquida / patrimônio ficam vazios.

   Coluna alerta: marca números que nenhuma empresa real tem. O backtest deixa essas linhas de fora.
     - 'P/VP acima de 100': quase sempre um número de ações ou um patrimônio errado no documento original;
     - 'volume diário acima de 50% do valor de mercado': a empresa inteira trocaria de mãos a cada dois
       pregões, durante um mês. No universo, a mediana é 0,45% e 99% das linhas ficam abaixo de 9,3%: o
       que passa de 50% é valor de mercado errado (número de ações antigo ou em outra unidade).
     P/VP baixo NÃO é alerta: empresas em crise valem mesmo menos de 10% do patrimônio (Oi, Americanas,
     Hapvida, Metalúrgica Gerdau), e tirá-las do universo seria viés de sobrevivência.

   Volumes são somados em DECIMAL (exato), para o resultado não variar entre execuções.

6. Teste "não olhar o futuro": remonta a Fase 4 e os preços só com o que existia em cada data e compara.

Uso:
    python src/montar_indicadores.py
"""
import duckdb

from montar_point_in_time import DATAS_TESTE, montar as montar_point_in_time

BANCO = "data/fundamentos.duckdb"
FAIXA_PVP = (0.1, 20)
DIAS_PRECO = 10     # o preço vale se o último negócio foi há no máximo 10 dias
DIAS_LIQUIDEZ = 30  # janela do volume médio diário
SALTO_EVENTO = 1.25  # salto de preço (para cima ou para baixo) que, com mudança de distribuição, é evento
DIAS_ENTRE_PREGOES = 30  # o salto só conta entre pregões com no máximo 30 dias de distância
MESES_CONTAGEM = 24  # número de ações com mais de 24 meses não é usado
PVP_ALERTA = 100
GIRO_ALERTA = 0.5    # volume médio diário acima de 50% do valor de mercado

TABELAS = [
    """
    CREATE OR REPLACE TABLE acoes AS
    WITH papeis AS (
        SELECT ticker, any_value(substr(isin, 3, 4)) AS emissor, MIN(data) AS primeiro_pregao,
               MAX(data) AS ultimo_pregao, COUNT(*) AS pregoes
        FROM cotacoes GROUP BY ticker
    ),
    fca AS (SELECT cnpj, ticker, 'FCA' AS fonte FROM acoes_negociadas),
    emissores AS (
        SELECT p.emissor, any_value(f.cnpj) AS cnpj, COUNT(DISTINCT f.cnpj) AS cnpjs
        FROM fca AS f JOIN papeis AS p USING (ticker) GROUP BY p.emissor
    ),
    pelo_emissor AS (
        SELECT e.cnpj, p.ticker, 'emissor do ISIN' AS fonte
        FROM papeis AS p JOIN emissores AS e USING (emissor)
        WHERE e.cnpjs = 1 AND p.ticker NOT IN (SELECT ticker FROM fca)
    )
    SELECT u.cnpj, u.ticker, u.fonte, p.emissor,
           CASE WHEN regexp_extract(u.ticker, '([0-9]+)$', 1) = '3' THEN 'ON'
                WHEN regexp_extract(u.ticker, '([0-9]+)$', 1) IN ('4', '5', '6', '7', '8') THEN 'PN'
                WHEN regexp_extract(u.ticker, '([0-9]+)$', 1) = '11' THEN 'UNIT'
                ELSE 'OUTRA' END AS classe,
           p.primeiro_pregao, p.ultimo_pregao, p.pregoes
    FROM (SELECT * FROM fca UNION ALL SELECT * FROM pelo_emissor) AS u
    JOIN papeis AS p USING (ticker)
    """,
    """
    CREATE OR REPLACE TABLE precos_classe AS
    SELECT a.cnpj, c.data, a.classe,
           arg_max(c.preco_fechamento, c.volume) AS preco, arg_max(c.ticker, c.volume) AS ticker,
           arg_max(c.distribuicao, c.volume) AS distribuicao,
           CAST(SUM(CAST(c.volume AS DECIMAL(20, 2))) AS DOUBLE) AS volume
    FROM acoes AS a JOIN cotacoes AS c USING (ticker)
    WHERE a.classe IN ('ON', 'PN')
    GROUP BY ALL
    """,
    f"""
    CREATE OR REPLACE TABLE eventos AS
    WITH sequencia AS (
        SELECT cnpj, classe, data, ticker, preco, distribuicao,
               lag(data) OVER w AS data_anterior, lag(ticker) OVER w AS ticker_anterior,
               lag(preco) OVER w AS preco_anterior, lag(distribuicao) OVER w AS distribuicao_anterior
        FROM precos_classe
        WINDOW w AS (PARTITION BY cnpj, classe ORDER BY data)
    )
    SELECT cnpj, classe, data, ticker, data_anterior, preco_anterior, preco,
           distribuicao_anterior, distribuicao, preco_anterior / preco AS fator_acoes
    FROM sequencia
    WHERE ticker = ticker_anterior AND distribuicao <> distribuicao_anterior
      AND preco > 0 AND preco_anterior > 0 AND data - data_anterior <= {DIAS_ENTRE_PREGOES}
      AND (preco / preco_anterior > {SALTO_EVENTO} OR preco / preco_anterior < 1 / {SALTO_EVENTO})
    """,
    f"""
    CREATE OR REPLACE TABLE acoes_em_circulacao AS
    WITH base AS (
        SELECT q.tipo, q.cnpj, q.data_referencia, q.escala, q.fonte,
               coalesce(q.data_fonte, q.data_referencia) AS data_contagem, d.disp_normal, d.disp_conservadora,
               greatest(coalesce(q.ordinarias, 0) - coalesce(q.ordinarias_tesouraria, 0), 0) AS on_informadas,
               greatest(coalesce(q.preferenciais, 0) - coalesce(q.preferenciais_tesouraria, 0), 0) AS pn_informadas,
               s.patrimonio_liquido
        FROM quantidade_acoes AS q
        JOIN disponibilidade AS d USING (tipo, cnpj, data_referencia)
        LEFT JOIN saldos AS s USING (tipo, cnpj, data_referencia)
    ),
    com_preco AS (
        SELECT b.*,
               (SELECT arg_max(p.preco, p.data) FROM precos_classe AS p
                WHERE p.cnpj = b.cnpj AND p.classe = 'ON'
                  AND p.data BETWEEN b.data_referencia - INTERVAL {DIAS_PRECO} DAY AND b.data_referencia) AS preco_on,
               (SELECT arg_max(p.preco, p.data) FROM precos_classe AS p
                WHERE p.cnpj = b.cnpj AND p.classe = 'PN'
                  AND p.data BETWEEN b.data_referencia - INTERVAL {DIAS_PRECO} DAY AND b.data_referencia) AS preco_pn
        FROM base AS b
    ),
    teste AS (
        SELECT *,
               (on_informadas * coalesce(preco_on, preco_pn) + pn_informadas * coalesce(preco_pn, preco_on))
                   / nullif(patrimonio_liquido, 0) AS pvp_se_unidades
        FROM com_preco
    ),
    por_balanco AS (
        SELECT *,
               CASE WHEN fonte = 'FRE' THEN 1
                    WHEN patrimonio_liquido > 0 AND pvp_se_unidades BETWEEN {FAIXA_PVP[0]} AND {FAIXA_PVP[1]} THEN 1
                    WHEN patrimonio_liquido > 0 AND pvp_se_unidades * 1000 BETWEEN {FAIXA_PVP[0]} AND {FAIXA_PVP[1]} THEN 1000
               END AS fator_balanco
        FROM teste
    ),
    vizinhos AS (
        SELECT *,
               last_value(fator_balanco IGNORE NULLS) OVER (
                   PARTITION BY cnpj, fonte ORDER BY data_referencia, tipo
                   ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) AS fator_anterior,
               first_value(fator_balanco IGNORE NULLS) OVER (
                   PARTITION BY cnpj, fonte ORDER BY data_referencia, tipo
                   ROWS BETWEEN 1 FOLLOWING AND UNBOUNDED FOLLOWING) AS fator_seguinte
        FROM por_balanco
    ),
    decidido AS (
        SELECT tipo, cnpj, data_referencia, disp_normal, disp_conservadora, escala, fonte, data_contagem,
               on_informadas, pn_informadas, pvp_se_unidades,
               coalesce(fator_balanco, fator_anterior, fator_seguinte) AS fator,
               CASE WHEN fonte = 'FRE' THEN 'FRE (sempre em unidades)'
                    WHEN fator_balanco IS NOT NULL THEN 'P/VP do balanço'
                    WHEN fator_anterior IS NOT NULL THEN 'balanço anterior da empresa'
                    WHEN fator_seguinte IS NOT NULL THEN 'balanço seguinte da empresa' END AS origem_fator,
               on_informadas * coalesce(fator_balanco, fator_anterior, fator_seguinte) AS acoes_on,
               pn_informadas * coalesce(fator_balanco, fator_anterior, fator_seguinte) AS acoes_pn
        FROM vizinhos
    ),
    com_anterior AS (
        SELECT *, lag(acoes_on + acoes_pn) OVER (PARTITION BY cnpj, fonte ORDER BY data_referencia, tipo)
                      AS total_anterior
        FROM decidido
    ),
    janela AS (
        SELECT d.tipo, d.cnpj, d.data_referencia,
               coalesce(product(e.fator_acoes ORDER BY e.data) FILTER (WHERE e.classe = 'ON'),
                        product(e.fator_acoes ORDER BY e.data) FILTER (WHERE e.classe = 'PN')) AS fator_janela
        FROM decidido AS d
        JOIN eventos AS e ON e.cnpj = d.cnpj AND e.data > d.data_referencia AND e.data <= d.disp_normal
        WHERE d.fonte = 'DFP/ITR'
        GROUP BY d.tipo, d.cnpj, d.data_referencia
    )
    SELECT c.* REPLACE (
               CASE WHEN j.fator_janela IS NOT NULL AND c.total_anterior > 0 AND c.acoes_on + c.acoes_pn > 0
                         AND abs(ln((c.acoes_on + c.acoes_pn) / c.total_anterior / j.fator_janela)) < ln(1.2)
                    THEN c.disp_normal ELSE c.data_contagem END AS data_contagem),
           j.fator_janela,
           CASE WHEN j.fator_janela IS NULL THEN NULL
                WHEN c.total_anterior > 0 AND c.acoes_on + c.acoes_pn > 0
                     AND abs(ln((c.acoes_on + c.acoes_pn) / c.total_anterior / j.fator_janela)) < ln(1.2)
                THEN 'balanço já informa o número de depois do evento'
                ELSE 'balanço informa o número de antes do evento' END AS evento_na_entrega,
           coalesce(c.data_contagem < ip.primeiro_pregao, false) AS antes_do_ipo
    FROM com_anterior AS c
    LEFT JOIN janela AS j USING (tipo, cnpj, data_referencia)
    LEFT JOIN (SELECT cnpj, MIN(data) AS primeiro_pregao FROM precos_classe GROUP BY cnpj) AS ip USING (cnpj)
    """,
]

# A consulta, em qualquer esquema ({e}): usa conhecido_em, precos_classe, eventos e acoes_em_circulacao do esquema.
CONSULTA = f"""
    CREATE OR REPLACE MACRO {{e}}.indicadores_em(data_corte, regra) AS TABLE
    WITH k AS (SELECT * FROM {{e}}.conhecido_em(data_corte, regra)),
    quantidade AS (
        SELECT * FROM {{e}}.acoes_em_circulacao
        WHERE fator IS NOT NULL
          AND (CASE WHEN regra = 'conservadora' THEN disp_conservadora ELSE disp_normal END) <= data_corte
        QUALIFY ROW_NUMBER() OVER (PARTITION BY cnpj ORDER BY data_referencia DESC, tipo) = 1
    ),
    precos AS (
        SELECT cnpj, classe, arg_max(preco, data) AS preco
        FROM {{e}}.precos_classe
        WHERE data <= data_corte AND data > CAST(data_corte AS DATE) - INTERVAL {DIAS_PRECO} DAY
        GROUP BY cnpj, classe
    ),
    ajustes AS (
        SELECT q.cnpj, e.classe, product(e.fator_acoes ORDER BY e.data) AS fator, COUNT(*) AS eventos
        FROM quantidade AS q
        JOIN {{e}}.eventos AS e ON e.cnpj = q.cnpj AND e.data > q.data_contagem AND e.data <= data_corte
        GROUP BY q.cnpj, e.classe
    ),
    liquidez AS (
        SELECT cnpj, CAST(SUM(CAST(volume AS DECIMAL(20, 2))) / COUNT(DISTINCT data) AS DOUBLE) AS volume_medio_diario
        FROM {{e}}.precos_classe
        WHERE data <= data_corte AND data > CAST(data_corte AS DATE) - INTERVAL {DIAS_LIQUIDEZ} DAY
        GROUP BY cnpj
    ),
    contagem AS (
        SELECT q.cnpj, q.data_referencia AS data_acoes, q.data_contagem, q.fonte AS fonte_acoes, q.origem_fator,
               pon.preco AS preco_on, ppn.preco AS preco_pn,
               CASE WHEN pon.preco IS NOT NULL THEN coalesce(aon.fator, 1) ELSE coalesce(apn.fator, 1) END AS fator_eventos_on,
               CASE WHEN ppn.preco IS NOT NULL THEN coalesce(apn.fator, 1) ELSE coalesce(aon.fator, 1) END AS fator_eventos_pn,
               q.acoes_on, q.acoes_pn
        FROM quantidade AS q
        LEFT JOIN precos AS pon ON pon.cnpj = q.cnpj AND pon.classe = 'ON'
        LEFT JOIN precos AS ppn ON ppn.cnpj = q.cnpj AND ppn.classe = 'PN'
        LEFT JOIN ajustes AS aon ON aon.cnpj = q.cnpj AND aon.classe = 'ON'
        LEFT JOIN ajustes AS apn ON apn.cnpj = q.cnpj AND apn.classe = 'PN'
        WHERE coalesce(pon.preco, ppn.preco) IS NOT NULL
          AND q.data_contagem > CAST(data_corte AS DATE) - INTERVAL {MESES_CONTAGEM} MONTH
          AND NOT q.antes_do_ipo
    ),
    base AS (
        SELECT k.*, c.data_acoes, c.data_contagem, c.fonte_acoes, c.origem_fator,
               c.fator_eventos_on, c.fator_eventos_pn,
               c.acoes_on * c.fator_eventos_on AS acoes_on, c.acoes_pn * c.fator_eventos_pn AS acoes_pn,
               c.preco_on, c.preco_pn, l.volume_medio_diario,
               c.acoes_on * c.fator_eventos_on * coalesce(c.preco_on, c.preco_pn)
                   + c.acoes_pn * c.fator_eventos_pn * coalesce(c.preco_pn, c.preco_on) AS valor_mercado,
               CASE WHEN NOT k.plano_financeiro
                    THEN coalesce(k.emprestimos_cp, 0) + coalesce(k.emprestimos_lp, 0) - coalesce(k.caixa, 0)
               END AS divida_liquida
        FROM k
        JOIN contagem AS c USING (cnpj)
        LEFT JOIN liquidez AS l ON l.cnpj = k.cnpj
    )
    SELECT *,
           CASE WHEN lucro_12m > 0 THEN valor_mercado / lucro_12m END AS pl,
           CASE WHEN patrimonio_liquido > 0 THEN valor_mercado / patrimonio_liquido END AS pvp,
           CASE WHEN ebit_12m > 0 THEN (valor_mercado + divida_liquida) / ebit_12m END AS ev_ebit,
           CASE WHEN patrimonio_liquido > 0 THEN lucro_12m / patrimonio_liquido END AS roe,
           CASE WHEN receita_12m > 0 AND NOT plano_financeiro THEN ebit_12m / receita_12m END AS margem_ebit,
           CASE WHEN receita_12m > 0 THEN lucro_12m / receita_12m END AS margem_liquida,
           CASE WHEN patrimonio_liquido > 0 THEN divida_liquida / patrimonio_liquido END AS divida_liquida_pl,
           CASE WHEN patrimonio_liquido > 0 AND valor_mercado / patrimonio_liquido > {PVP_ALERTA}
                THEN 'P/VP acima de {PVP_ALERTA}'
                WHEN volume_medio_diario > {GIRO_ALERTA} * valor_mercado
                THEN 'volume diário acima de 50% do valor de mercado' END AS alerta
    FROM base
"""


def mostrar(banco, titulo, sql, max_rows=40):
    print(f"\n=== {titulo} ===")
    banco.sql(sql).show(max_rows=max_rows, max_width=250)


def teste_nao_olhar_futuro(banco):
    """Remonta a Fase 4 e os preços só com o que existia em cada data e compara os indicadores."""
    print("\n=== Teste: não olhar o futuro ===")
    falhas = 0
    for regra, coluna in [("normal", "b.data_primeira_versao"), ("conservadora", "b.data_ultima_versao")]:
        for data in DATAS_TESTE:
            banco.execute("CREATE SCHEMA IF NOT EXISTS teste")
            montar_point_in_time(banco, "teste", filtro=f"AND {coluna} <= DATE '{data}'")
            banco.execute(f"CREATE TABLE teste.precos_classe AS SELECT * FROM main.precos_classe WHERE data <= DATE '{data}'")
            disp = "disp_conservadora" if regra == "conservadora" else "disp_normal"
            banco.execute(f"CREATE TABLE teste.eventos AS SELECT * FROM main.eventos WHERE data <= DATE '{data}'")
            banco.execute(f"CREATE TABLE teste.acoes_em_circulacao AS SELECT * FROM main.acoes_em_circulacao "
                          f"WHERE {disp} <= DATE '{data}'")
            banco.execute(CONSULTA.format(e="teste"))
            diferencas = banco.sql(f"""
                SELECT COUNT(*) FROM (
                    (SELECT * FROM main.indicadores_em(DATE '{data}', '{regra}')
                     EXCEPT ALL SELECT * FROM teste.indicadores_em(DATE '{data}', '{regra}'))
                    UNION ALL
                    (SELECT * FROM teste.indicadores_em(DATE '{data}', '{regra}')
                     EXCEPT ALL SELECT * FROM main.indicadores_em(DATE '{data}', '{regra}'))
                )
            """).fetchall()[0][0]
            empresas = banco.sql(f"SELECT COUNT(*) FROM main.indicadores_em(DATE '{data}', '{regra}')").fetchall()[0][0]
            banco.execute("DROP SCHEMA teste CASCADE")
            falhas += diferencas > 0
            print(f"  regra {regra:<12} em {data}: {empresas:4} empresas, "
                  f"{'OK' if diferencas == 0 else f'FALHOU ({diferencas} linhas diferentes)'}")
    print("Resultado do teste:", "OK" if falhas == 0 else f"{falhas} FALHAS")


def main():
    banco = duckdb.connect(BANCO)
    if not banco.sql("SELECT * FROM duckdb_tables() WHERE table_name = 'quantidade_acoes'").fetchall():
        raise SystemExit("Falta a tabela quantidade_acoes. Rode antes: python src/montar_acoes.py")

    for numero, comando in enumerate(TABELAS, start=1):
        print(f"{numero}/{len(TABELAS) + 1} Montando {comando.split('TABLE')[1].split()[0]}...")
        banco.execute(comando)
    print(f"{len(TABELAS) + 1}/{len(TABELAS) + 1} Criando a consulta indicadores_em...")
    banco.execute(CONSULTA.format(e="main"))

    mostrar(banco, "1. A ponte completa: códigos por origem", """
        SELECT fonte, classe, COUNT(*) AS codigos, COUNT(DISTINCT cnpj) AS empresas
        FROM acoes GROUP BY fonte, classe ORDER BY fonte, codigos DESC
    """)

    mostrar(banco, "2. Os mais negociados que ainda ficaram de fora", """
        SELECT c.ticker, any_value(c.nome) AS nome, any_value(c.especificacao) AS especificacao,
               ROUND(SUM(c.volume) / 1e9, 1) AS volume_bilhoes, MIN(year(c.data)) AS de, MAX(year(c.data)) AS ate
        FROM cotacoes AS c WHERE c.ticker NOT IN (SELECT ticker FROM acoes)
        GROUP BY c.ticker ORDER BY SUM(c.volume) DESC LIMIT 10
    """)

    mostrar(banco, "3. Unidade do número de ações: como foi decidida", """
        SELECT coalesce(origem_fator, 'sem decisão') AS origem, fator, COUNT(*) AS balancos
        FROM acoes_em_circulacao GROUP BY ALL ORDER BY balancos DESC
    """)

    mostrar(banco, "3b. Desdobramentos e grupamentos detectados (salto de preço com mudança de distribuição)", """
        SELECT year(data) AS ano, COUNT(*) AS eventos, COUNT(DISTINCT cnpj) AS empresas,
               COUNT(*) FILTER (WHERE fator_acoes > 1) AS desdobramentos_ou_bonificacoes,
               COUNT(*) FILTER (WHERE fator_acoes < 1) AS grupamentos
        FROM eventos GROUP BY ano ORDER BY ano
    """)

    mostrar(banco, "3c. Os eventos dos casos da investigação", """
        SELECT left(b.empresa, 28) AS empresa, e.ticker, e.data_anterior, e.data, e.preco_anterior, e.preco,
               e.distribuicao_anterior, e.distribuicao, round(e.fator_acoes, 4) AS fator_acoes
        FROM eventos AS e
        JOIN (SELECT DISTINCT cnpj, empresa FROM balancos) AS b USING (cnpj)
        WHERE b.empresa ILIKE 'KEPLER WEBER%' OR b.empresa ILIKE 'BCO SANTANDER (BRASIL)%'
           OR b.empresa ILIKE 'BCO AMAZONIA%' OR b.empresa ILIKE 'DEXXOS%' OR b.empresa ILIKE 'TEC TOY%'
        ORDER BY empresa, e.data
    """)

    mostrar(banco, "3d. Eventos entre a data do balanço e a sua entrega: o número informado é de antes ou de depois?", """
        SELECT evento_na_entrega, COUNT(*) AS balancos, COUNT(DISTINCT cnpj) AS empresas
        FROM acoes_em_circulacao WHERE evento_na_entrega IS NOT NULL GROUP BY ALL ORDER BY balancos DESC
    """)

    mostrar(banco, "4. Embraer no fim de 2024 e de 2025", """
        SELECT DATE '2024-12-30' AS data, round(preco_on, 2) AS preco, round(acoes_on / 1e6, 1) AS acoes_mi,
               round(valor_mercado / 1e9, 1) AS valor_mercado_bi, round(pl, 1) AS pl, round(pvp, 2) AS pvp,
               round(roe, 3) AS roe, round(ev_ebit, 1) AS ev_ebit
        FROM indicadores_em(DATE '2024-12-30', 'normal') WHERE empresa ILIKE '%EMBRAER%'
        UNION ALL
        SELECT DATE '2025-12-30', round(preco_on, 2), round(acoes_on / 1e6, 1), round(valor_mercado / 1e9, 1),
               round(pl, 1), round(pvp, 2), round(roe, 3), round(ev_ebit, 1)
        FROM indicadores_em(DATE '2025-12-30', 'normal') WHERE empresa ILIKE '%EMBRAER%'
    """)

    mostrar(banco, "4b. Bancos em 30/11/2026 (plano de contas financeiro)", """
        SELECT left(empresa, 30) AS empresa, round(valor_mercado / 1e9, 1) AS valor_mercado_bi,
               round(patrimonio_liquido / 1e9, 1) AS pl_bi, round(pl, 1) AS pl, round(pvp, 2) AS pvp,
               round(roe, 3) AS roe, ev_ebit
        FROM indicadores_em(DATE '2026-11-30', 'normal') WHERE plano_financeiro
        ORDER BY valor_mercado DESC LIMIT 8
    """)

    mostrar(banco, "5. As 10 maiores empresas por valor de mercado em 30/11/2026", """
        SELECT empresa, round(valor_mercado / 1e9, 1) AS valor_mercado_bi, round(pl, 1) AS pl,
               round(pvp, 2) AS pvp, round(roe, 3) AS roe, round(volume_medio_diario / 1e6, 1) AS volume_dia_mi
        FROM indicadores_em(DATE '2026-11-30', 'normal') ORDER BY valor_mercado DESC LIMIT 10
    """)

    mostrar(banco, "5b. Auditoria: P/VP acima de 30 em 30/11/2026 (possível erro de unidade)", """
        SELECT left(empresa, 30) AS empresa, data_acoes, round(acoes_on / 1e6, 1) AS acoes_on_mi,
               round(acoes_pn / 1e6, 1) AS acoes_pn_mi, preco_on, preco_pn,
               round(valor_mercado / 1e9, 2) AS valor_mercado_bi, round(patrimonio_liquido / 1e6, 1) AS pl_mi,
               round(pvp, 1) AS pvp, round(volume_medio_diario / 1e6, 2) AS volume_dia_mi
        FROM indicadores_em(DATE '2026-11-30', 'normal') WHERE pvp > 30 ORDER BY pvp DESC
    """)

    mostrar(banco, "5c. Auditoria em todos os anos: valor de mercado acima de R$ 700 bi ou P/VP acima de 30", """
        WITH datas AS (
            SELECT unnest(generate_series(DATE '2013-01-10', DATE '2026-01-10', INTERVAL 1 YEAR))::DATE AS d
        )
        SELECT year(datas.d) AS ano, left(i.empresa, 28) AS empresa, i.fonte_acoes, i.data_contagem,
               round(i.fator_eventos_on, 4) AS fator_eventos, i.alerta,
               round((i.acoes_on + i.acoes_pn) / 1e6, 1) AS acoes_mi,
               coalesce(i.preco_on, i.preco_pn) AS preco, round(i.valor_mercado / 1e9, 1) AS valor_mercado_bi,
               round(i.patrimonio_liquido / 1e6, 1) AS pl_mi, round(i.pvp, 1) AS pvp
        FROM datas, LATERAL (SELECT * FROM indicadores_em(datas.d, 'normal')) AS i
        WHERE i.valor_mercado > 700e9 OR i.pvp > 30
        ORDER BY ano, i.valor_mercado DESC
    """, max_rows=60)

    mostrar(banco, "5d. FRE x balanço (2020 em diante): os maiores desacordos entre empresas com ação negociada", """
        WITH comparacao AS (
            SELECT b.empresa, d.data_referencia, f.data_entrega AS data_fre,
                   d.ordinarias + coalesce(d.preferenciais, 0) AS no_balanco,
                   f.ordinarias + coalesce(f.preferenciais, 0) AS no_fre
            FROM quantidade_acoes AS d
            JOIN balancos AS b USING (tipo, cnpj, data_referencia)
            ASOF JOIN capital_fre AS f ON f.cnpj = d.cnpj AND b.data_primeira_versao >= f.data_entrega
            WHERE d.fonte = 'DFP/ITR' AND d.tipo = 'DFP'
              AND f.data_entrega > b.data_primeira_versao - INTERVAL 24 MONTH
              AND d.ordinarias + coalesce(d.preferenciais, 0) > 0
              AND d.cnpj IN (SELECT cnpj FROM acoes)
        )
        SELECT left(empresa, 28) AS empresa, data_referencia, data_fre, no_balanco, no_fre,
               round(no_fre / no_balanco, 3) AS razao
        FROM comparacao
        WHERE abs(no_fre / no_balanco - 1) > 0.20 AND abs(no_fre / no_balanco / 1000 - 1) > 0.20
        ORDER BY greatest(no_fre / no_balanco, no_balanco / no_fre) DESC
        LIMIT 15
    """)

    mostrar(banco, "6. Universo e indicadores típicos (medianas) no começo de cada ano", """
        WITH datas AS (
            SELECT unnest(generate_series(DATE '2013-01-10', DATE '2026-01-10', INTERVAL 1 YEAR))::DATE AS d
        )
        SELECT year(datas.d) AS ano, COUNT(*) AS empresas, COUNT(alerta) AS com_alerta, COUNT(pl) AS com_pl,
               round(median(pl), 1) AS pl_mediano, round(median(pvp), 2) AS pvp_mediano,
               round(median(roe), 3) AS roe_mediano,
               round(SUM(valor_mercado) FILTER (WHERE alerta IS NULL) / 1e12, 2) AS valor_total_tri,
               round(MAX(valor_mercado) FILTER (WHERE alerta IS NULL) / 1e9, 0) AS maior_empresa_bi
        FROM datas, LATERAL (SELECT * FROM indicadores_em(datas.d, 'normal')) AS i
        GROUP BY ano ORDER BY ano
    """)

    teste_nao_olhar_futuro(banco)
    banco.close()
    print(f"\nTabelas acoes, precos_classe, eventos, acoes_em_circulacao e a consulta indicadores_em salvas em {BANCO}")


if __name__ == "__main__":
    main()