"""Fase 5: investigação dos 4 problemas que apareceram na primeira rodada de montar_indicadores.py.

Só lê o banco, não muda nada. Cada bloco responde uma pergunta:
  1. Por que não há indicadores antes de 2021? (a quantidade de ações existe nos anos antigos?)
  2. Em quais códigos de conta aparece o patrimônio líquido? (nos bancos parece não ser o 2.03)
  3. Como é o balanço e a DRE dos bancos (Itaú, Bradesco, Banestes)?
  4. Por que o Itaú ficou sem lucro de 12 meses?
  5. Por que Banestes e Excelsior aparecem com valor de mercado gigante?
  6. Qual linha fez o teste "não olhar o futuro" falhar?

Uso:
    python src/investigar_indicadores.py
"""
import duckdb

from montar_indicadores import CONSULTA
from montar_point_in_time import montar as montar_point_in_time

BANCO = "data/fundamentos.duckdb"
BANCOS = ["ITAU UNIBANCO HOLDING%", "BCO BRADESCO%", "BANESTES%"]


def mostrar(banco, titulo, sql):
    print(f"\n=== {titulo} ===")
    banco.sql(sql).show(max_rows=80, max_width=250)


def main():
    banco = duckdb.connect(BANCO, read_only=False)

    mostrar(banco, "1. Quantidade de ações por ano do balanço", """
        WITH b AS (SELECT year(data_referencia) AS ano, COUNT(*) AS balancos FROM balancos GROUP BY ano),
        brutas AS (
            SELECT year(TRY_CAST(DT_REFER AS DATE)) AS ano, COUNT(*) AS linhas_brutas,
                   COUNT(DISTINCT filename) AS arquivos
            FROM composicao_capital_bruta GROUP BY ano
        ),
        q AS (
            SELECT year(q.data_referencia) AS ano, COUNT(*) AS com_quantidade,
                   COUNT(*) FILTER (WHERE coalesce(q.ordinarias, 0) + coalesce(q.preferenciais, 0) > 0) AS acoes_maior_que_zero,
                   COUNT(a.pvp_se_unidades) AS com_preco_e_pl,
                   COUNT(a.fator) AS com_unidade_decidida
            FROM quantidade_acoes AS q
            LEFT JOIN acoes_em_circulacao AS a USING (tipo, cnpj, data_referencia)
            GROUP BY ano
        )
        SELECT b.ano, b.balancos, coalesce(brutas.arquivos, 0) AS arquivos,
               coalesce(brutas.linhas_brutas, 0) AS linhas_brutas, coalesce(q.com_quantidade, 0) AS com_quantidade,
               coalesce(q.acoes_maior_que_zero, 0) AS acoes_maior_que_zero,
               coalesce(q.com_preco_e_pl, 0) AS com_preco_e_pl, coalesce(q.com_unidade_decidida, 0) AS com_unidade_decidida
        FROM b LEFT JOIN brutas USING (ano) LEFT JOIN q USING (ano)
        ORDER BY b.ano
    """)

    mostrar(banco, "2. Contas de nível 2 do passivo com nome de patrimônio líquido", """
        SELECT conta, any_value(descricao) AS exemplo_descricao, COUNT(DISTINCT cnpj) AS empresas,
               COUNT(DISTINCT (tipo, cnpj, data_referencia)) AS balancos,
               any_value(b.empresa) AS exemplo_empresa
        FROM contas AS c JOIN balancos AS b USING (tipo, cnpj, data_referencia)
        WHERE c.demonstracao = 'BPP' AND regexp_matches(c.conta, '^2\\.[0-9]{2}$')
          AND c.descricao ILIKE '%patrim%nio%l%quido%'
        GROUP BY conta ORDER BY balancos DESC
    """)

    filtro_bancos = " OR ".join(f"b.empresa ILIKE '{nome}'" for nome in BANCOS)
    mostrar(banco, "3a. Bancos: passivo (BPP) nível 1 e 2 no último balanço anual", f"""
        WITH ultimo AS (
            SELECT * FROM balancos AS b WHERE b.tipo = 'DFP' AND ({filtro_bancos})
            QUALIFY ROW_NUMBER() OVER (PARTITION BY cnpj ORDER BY data_referencia DESC) = 1
        )
        SELECT left(u.empresa, 20) AS empresa, u.data_referencia, c.conta, left(c.descricao, 60) AS descricao,
               round(c.valor / 1e9, 1) AS valor_bi
        FROM ultimo AS u JOIN contas AS c USING (tipo, cnpj, data_referencia)
        WHERE c.demonstracao = 'BPP' AND regexp_matches(c.conta, '^2(\\.[0-9]{2})?$')
        ORDER BY u.empresa, c.conta
    """)

    mostrar(banco, "3b. Itaú: DRE nível 2 no último balanço anual", """
        WITH ultimo AS (
            SELECT * FROM balancos WHERE tipo = 'DFP' AND empresa ILIKE 'ITAU UNIBANCO HOLDING%'
            QUALIFY ROW_NUMBER() OVER (PARTITION BY cnpj ORDER BY data_referencia DESC) = 1
        )
        SELECT u.data_referencia, c.conta, left(c.descricao, 70) AS descricao, round(c.valor / 1e9, 1) AS valor_bi
        FROM ultimo AS u JOIN contas AS c USING (tipo, cnpj, data_referencia)
        WHERE c.demonstracao = 'DRE' AND regexp_matches(c.conta, '^3\\.[0-9]{2}$')
          AND c.data_fim = c.data_referencia
        ORDER BY c.conta
    """)

    mostrar(banco, "4. Itaú: os trimestres que a Fase 4 montou (R$ bilhões)", """
        SELECT t.data_fim,
               round(MAX(t.valor) FILTER (WHERE t.conta = '3.01') / 1e9, 1) AS receita,
               round(MAX(t.valor) FILTER (WHERE t.conta = '3.05') / 1e9, 1) AS ebit,
               round(MAX(t.valor) FILTER (WHERE t.conta = '3.11') / 1e9, 1) AS lucro,
               MAX(t.disp_normal) AS disponivel_em
        FROM trimestres AS t
        WHERE t.cnpj IN (SELECT cnpj FROM balancos WHERE empresa ILIKE 'ITAU UNIBANCO HOLDING%')
          AND t.data_fim >= DATE '2024-12-31'
        GROUP BY t.data_fim ORDER BY t.data_fim
    """)

    mostrar(banco, "4b. Itaú: quais balanços de 2025 e 2026 foram aceitos ou rejeitados", """
        SELECT b.tipo, b.data_referencia, b.data_primeira_versao,
               coalesce(string_agg(DISTINCT p.teste || ' (' || p.gravidade || ')', ', '), 'aprovado') AS situacao
        FROM balancos AS b
        LEFT JOIN problemas AS p USING (tipo, cnpj, data_referencia)
        WHERE b.empresa ILIKE 'ITAU UNIBANCO HOLDING%' AND b.data_referencia >= DATE '2025-01-01'
        GROUP BY ALL ORDER BY b.data_referencia
    """)

    mostrar(banco, "5a. Banestes e Excelsior: ações informadas e a unidade escolhida", """
        SELECT left(s.empresa, 20) AS empresa, a.tipo, a.data_referencia, a.escala,
               a.on_informadas, a.pn_informadas, round(s.patrimonio_liquido / 1e6, 1) AS pl_milhoes,
               round(a.pvp_se_unidades, 4) AS pvp_se_unidades, a.fator, a.origem_fator
        FROM acoes_em_circulacao AS a
        JOIN saldos AS s USING (tipo, cnpj, data_referencia)
        WHERE s.empresa ILIKE 'BANESTES%' OR s.empresa ILIKE 'EXCELSIOR%'
        QUALIFY ROW_NUMBER() OVER (PARTITION BY a.cnpj ORDER BY a.data_referencia DESC) <= 6
        ORDER BY empresa, a.data_referencia DESC
    """)

    mostrar(banco, "5b. Banestes e Excelsior: negócios em 2026", """
        SELECT left(b.empresa, 20) AS empresa, a.ticker, a.classe, COUNT(*) AS pregoes,
               MIN(c.preco_fechamento) AS preco_min, MAX(c.preco_fechamento) AS preco_max,
               arg_max(c.preco_fechamento, c.data) AS ultimo_preco, MAX(c.data) AS ultimo_dia,
               round(SUM(c.volume) / 1e6, 2) AS volume_mi
        FROM acoes AS a
        JOIN cotacoes AS c USING (ticker)
        JOIN (SELECT DISTINCT cnpj, empresa FROM balancos) AS b USING (cnpj)
        WHERE (b.empresa ILIKE 'BANESTES%' OR b.empresa ILIKE 'EXCELSIOR%') AND year(c.data) = 2026
        GROUP BY ALL ORDER BY empresa, a.ticker
    """)

    print("\n=== 6. O teste que falhou: regra normal em 2025-11-20 ===")
    data, regra = "2025-11-20", "normal"
    banco.execute("CREATE SCHEMA IF NOT EXISTS teste")
    montar_point_in_time(banco, "teste", filtro=f"AND b.data_primeira_versao <= DATE '{data}'")
    banco.execute(f"CREATE TABLE teste.precos_classe AS SELECT * FROM main.precos_classe WHERE data <= DATE '{data}'")
    banco.execute(f"CREATE TABLE teste.acoes_em_circulacao AS SELECT * FROM main.acoes_em_circulacao "
                  f"WHERE disp_normal <= DATE '{data}'")
    banco.execute(CONSULTA.format(e="teste"))
    try:
        mostrar(banco, "6a. Linhas que aparecem só de um lado", f"""
            WITH so_banco AS (SELECT * FROM main.indicadores_em(DATE '{data}', '{regra}')
                              EXCEPT ALL SELECT * FROM teste.indicadores_em(DATE '{data}', '{regra}')),
                 so_teste AS (SELECT * FROM teste.indicadores_em(DATE '{data}', '{regra}')
                              EXCEPT ALL SELECT * FROM main.indicadores_em(DATE '{data}', '{regra}'))
            SELECT 'só no banco' AS lado, left(empresa, 25) AS empresa, data_balanco, data_acoes,
                   acoes_on, acoes_pn, preco_on, preco_pn, valor_mercado, volume_medio_diario, pl, pvp
            FROM so_banco
            UNION ALL
            SELECT 'só no teste', left(empresa, 25), data_balanco, data_acoes, acoes_on, acoes_pn, preco_on, preco_pn,
                   valor_mercado, volume_medio_diario, pl, pvp
            FROM so_teste
        """)
        mostrar(banco, "6b. Empresas que aparecem mais de uma vez na consulta", f"""
            SELECT 'banco' AS lado, cnpj, any_value(left(empresa, 25)) AS empresa, COUNT(*) AS vezes
            FROM main.indicadores_em(DATE '{data}', '{regra}') GROUP BY cnpj HAVING COUNT(*) > 1
            UNION ALL
            SELECT 'teste', cnpj, any_value(left(empresa, 25)), COUNT(*)
            FROM teste.indicadores_em(DATE '{data}', '{regra}') GROUP BY cnpj HAVING COUNT(*) > 1
        """)
    finally:
        banco.execute("DROP SCHEMA teste CASCADE")
    banco.close()


if __name__ == "__main__":
    main()