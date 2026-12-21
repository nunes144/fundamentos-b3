"""Fase 5: investigação dos valores de mercado absurdos que sobraram na auditoria (bloco 5c).

Só lê o banco, não muda nada. Hipótese: o número de ações vem de um documento (FRE ou balanço) entregue
ANTES de um desdobramento ou grupamento de ações; o preço do dia já é o de depois do evento. Exemplo: num
grupamento de 50 para 1, o preço sobe 50 vezes de um dia para o outro, mas o número de ações só cai 50
vezes no documento seguinte. Nesse intervalo, o valor de mercado fica 50 vezes maior que o real.

Para cada caso suspeito (valor de mercado acima de R$ 700 bi ou P/VP acima de 30, no começo de cada ano):
  - data_contagem: data em que o número de ações usado era válido (entrega do FRE, ou fim do balanço);
  - o maior salto de preço de um pregão para o seguinte entre data_contagem e a data da consulta;
  - o número de ações do documento SEGUINTE (só para diagnóstico: é informação do futuro).
Se a hipótese estiver certa, salto_preco e 1 / razao_contagens são parecidos (ex.: 50 e 50).

Uso:
    python src/investigar_valor_mercado.py
"""
import duckdb

BANCO = "data/fundamentos.duckdb"
VALOR_MAXIMO = 700e9
PVP_MAXIMO = 30


def main():
    banco = duckdb.connect(BANCO)
    print("=== Casos suspeitos e o maior salto de preço entre a contagem das ações e a consulta ===")
    banco.sql(f"""
        WITH datas AS (
            SELECT unnest(generate_series(DATE '2013-01-10', DATE '2026-01-10', INTERVAL 1 YEAR))::DATE AS d
        ),
        suspeitos AS (
            SELECT datas.d, i.cnpj, i.empresa, i.data_acoes, i.fonte_acoes,
                   i.acoes_on + i.acoes_pn AS acoes, i.valor_mercado, i.pvp
            FROM datas, LATERAL (SELECT * FROM indicadores_em(datas.d, 'normal')) AS i
            WHERE i.valor_mercado > {VALOR_MAXIMO} OR i.pvp > {PVP_MAXIMO}
        ),
        com_data AS (
            SELECT s.*, (SELECT MAX(coalesce(q.data_fonte, q.data_referencia)) FROM quantidade_acoes AS q
                         WHERE q.cnpj = s.cnpj AND q.data_referencia = s.data_acoes) AS data_contagem
            FROM suspeitos AS s
        ),
        saltos AS (
            SELECT cnpj, classe, data, preco / lag(preco) OVER (PARTITION BY cnpj, classe ORDER BY data) AS razao
            FROM precos_classe
        )
        SELECT year(c.d) AS ano, left(c.empresa, 26) AS empresa, c.fonte_acoes AS fonte, c.data_contagem,
               round(c.acoes / 1e6, 1) AS acoes_mi, round(c.pvp, 1) AS pvp,
               salto.data AS data_salto, salto.classe, round(salto.razao, 3) AS salto_preco,
               proxima.data_referencia AS proxima_contagem, proxima.fonte AS proxima_fonte,
               round(proxima.informadas / nullif(atual.informadas, 0), 4) AS razao_contagens
        FROM com_data AS c
        LEFT JOIN LATERAL (
            SELECT * FROM saltos AS x
            WHERE x.cnpj = c.cnpj AND x.data > c.data_contagem AND x.data <= c.d AND x.razao > 0
            ORDER BY abs(ln(x.razao)) DESC LIMIT 1
        ) AS salto ON true
        LEFT JOIN LATERAL (
            SELECT coalesce(q.ordinarias, 0) + coalesce(q.preferenciais, 0) AS informadas
            FROM quantidade_acoes AS q WHERE q.cnpj = c.cnpj AND q.data_referencia = c.data_acoes LIMIT 1
        ) AS atual ON true
        LEFT JOIN LATERAL (
            SELECT q.data_referencia, q.fonte, coalesce(q.ordinarias, 0) + coalesce(q.preferenciais, 0) AS informadas
            FROM quantidade_acoes AS q
            WHERE q.cnpj = c.cnpj AND q.data_referencia > c.data_acoes
              AND coalesce(q.ordinarias, 0) + coalesce(q.preferenciais, 0)
                  <> (SELECT coalesce(MAX(coalesce(z.ordinarias, 0) + coalesce(z.preferenciais, 0)), -1)
                      FROM quantidade_acoes AS z WHERE z.cnpj = c.cnpj AND z.data_referencia = c.data_acoes)
            ORDER BY q.data_referencia LIMIT 1
        ) AS proxima ON true
        ORDER BY ano, empresa
    """).show(max_rows=60, max_width=250)

    print("\n=== Quantos pregões tiveram salto de preço grande (mais de 2x ou menos de 0,5x), por ano ===")
    banco.sql("""
        WITH saltos AS (
            SELECT cnpj, classe, data, preco / lag(preco) OVER (PARTITION BY cnpj, classe ORDER BY data) AS razao
            FROM precos_classe
        )
        SELECT year(data) AS ano, COUNT(*) AS saltos, COUNT(DISTINCT cnpj) AS empresas
        FROM saltos WHERE razao > 2 OR razao < 0.5
        GROUP BY ano ORDER BY ano
    """).show(max_rows=30)
    banco.close()


if __name__ == "__main__":
    main()