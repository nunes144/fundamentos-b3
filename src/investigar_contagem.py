"""Investigação (só leitura): por que algumas empresas ainda têm valor de mercado perto de zero, e se o alerta
de P/VP abaixo de 0,1 está tirando empresas reais do universo.

Dois grupos:
  - suspeitas: IPOs de 2021 com valor de mercado perto de zero ou dividendos absurdos (Auren, Armac,
    Cruzeiro do Sul, Smartfit, Kora);
  - reais: empresas em crise que podem mesmo valer menos de 10% do patrimônio (Oi, Americanas, Gafisa,
    Hapvida, Metalúrgica Gerdau).

Uso (depois do backtest, que cria a tabela bt_base):
    python src/investigar_contagem.py
"""
import duckdb

BANCO = "data/fundamentos.duckdb"

SUSPEITAS = ["AUREN PART%", "ARMAC%", "CRUZEIRO DO SUL EDUC%", "SMARTFIT%", "KORA%"]
REAIS = ["OI S.A.%", "AMERICANAS%", "GAFISA%", "HAPVIDA%", "METALURGICA GERDAU%"]


def lista(padroes):
    return " OR ".join(f"empresa ILIKE '{p}'" for p in padroes)


def mostrar(banco, titulo, sql, max_rows=80):
    print(f"\n=== {titulo} ===")
    banco.sql(sql).show(max_rows=max_rows, max_width=250)


def main():
    banco = duckdb.connect(BANCO, read_only=True)
    banco.execute(f"""
        CREATE TEMP TABLE grupo AS
        SELECT cnpj, any_value(empresa) AS empresa,
               CASE WHEN bool_or({lista(SUSPEITAS)}) THEN 'suspeita' ELSE 'real' END AS grupo
        FROM bt_base WHERE {lista(SUSPEITAS)} OR {lista(REAIS)}
        GROUP BY cnpj
    """)

    mostrar(banco, "1. Primeiro pregão de cada empresa suspeita (data do IPO na B3)", """
        SELECT left(g.empresa, 32) AS empresa, MIN(p.data) AS primeiro_pregao
        FROM grupo AS g JOIN precos_classe AS p USING (cnpj)
        WHERE g.grupo = 'suspeita' GROUP BY ALL ORDER BY primeiro_pregao
    """)

    mostrar(banco, "2. Suspeitas: as contagens de ações de cada balanço (2020-06 a 2022-12)", """
        SELECT left(g.empresa, 24) AS empresa, a.tipo, a.data_referencia, a.fonte, a.data_contagem,
               round(a.on_informadas / 1e6, 3) AS on_informadas_mi, round(a.pn_informadas / 1e6, 3) AS pn_informadas_mi,
               a.fator, a.origem_fator, round((a.acoes_on + a.acoes_pn) / 1e6, 1) AS acoes_usadas_mi,
               round(a.pvp_se_unidades, 4) AS pvp_se_unidades
        FROM acoes_em_circulacao AS a JOIN grupo AS g USING (cnpj)
        WHERE g.grupo = 'suspeita' AND a.data_referencia BETWEEN DATE '2020-06-30' AND DATE '2022-12-31'
        ORDER BY g.empresa, a.data_referencia, a.fonte, a.tipo
    """)

    mostrar(banco, "3. Suspeitas mês a mês no backtest (regra normal)", """
        SELECT left(g.empresa, 24) AS empresa, b.d, round(b.valor_mercado / 1e6, 0) AS valor_mercado_mi,
               round(b.valor_mercado / nullif(b.pvp, 0) / 1e6, 0) AS patrimonio_mi, round(b.pvp, 3) AS pvp,
               round(b.volume_medio_diario / 1e6, 1) AS volume_dia_mi,
               round(100 * b.volume_medio_diario / nullif(b.valor_mercado, 0), 1) AS volume_sobre_valor_pct,
               b.alerta
        FROM bt_base AS b JOIN grupo AS g USING (cnpj)
        WHERE g.grupo = 'suspeita' AND b.regra = 'normal' AND b.d BETWEEN DATE '2020-12-01' AND DATE '2022-06-30'
        ORDER BY g.empresa, b.d
    """, max_rows=120)

    mostrar(banco, "4. Reais: meses com P/VP abaixo de 0,1 (valor de mercado e patrimônio)", """
        SELECT left(g.empresa, 24) AS empresa, MIN(b.d) AS de, MAX(b.d) AS ate, COUNT(*) AS meses,
               round(median(b.valor_mercado) / 1e9, 2) AS valor_mercado_bi,
               round(median(b.valor_mercado / nullif(b.pvp, 0)) / 1e9, 1) AS patrimonio_bi,
               round(median(b.pvp), 3) AS pvp,
               round(median(100 * b.volume_medio_diario / nullif(b.valor_mercado, 0)), 1) AS volume_sobre_valor_pct
        FROM bt_base AS b JOIN grupo AS g USING (cnpj)
        WHERE g.grupo = 'real' AND b.regra = 'normal' AND b.alerta LIKE 'P/VP abaixo%'
        GROUP BY ALL ORDER BY empresa
    """)

    mostrar(banco, "5. Giro diário (volume ÷ valor de mercado) no universo: quantas linhas passam de cada limite", """
        SELECT COUNT(*) AS linhas,
               round(median(100 * volume_medio_diario / valor_mercado), 2) AS mediana_pct,
               round(quantile_cont(100 * volume_medio_diario / valor_mercado, 0.99), 1) AS p99_pct,
               COUNT(*) FILTER (WHERE volume_medio_diario > 0.10 * valor_mercado) AS acima_10pct,
               COUNT(*) FILTER (WHERE volume_medio_diario > 0.25 * valor_mercado) AS acima_25pct,
               COUNT(*) FILTER (WHERE volume_medio_diario > 1.00 * valor_mercado) AS acima_100pct
        FROM bt_base
        WHERE regra = 'normal' AND volume_medio_diario >= 1e6 AND valor_mercado > 0
    """)

    mostrar(banco, "6. Empresas com volume diário acima de 25% do valor de mercado (o giro que nenhuma ação real tem por um mês)", """
        SELECT left(any_value(empresa), 30) AS empresa, MIN(d) AS de, MAX(d) AS ate, COUNT(*) AS meses,
               round(median(valor_mercado) / 1e6, 0) AS valor_mercado_mi,
               round(median(volume_medio_diario) / 1e6, 1) AS volume_dia_mi,
               round(median(100 * volume_medio_diario / valor_mercado), 0) AS volume_sobre_valor_pct,
               round(median(pvp), 3) AS pvp
        FROM bt_base
        WHERE regra = 'normal' AND volume_medio_diario >= 1e6 AND valor_mercado > 0
          AND volume_medio_diario > 0.25 * valor_mercado
        GROUP BY cnpj ORDER BY de
    """)

    banco.close()


if __name__ == "__main__":
    main()