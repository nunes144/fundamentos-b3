"""Fase 4: a "máquina do tempo". O que se sabia sobre cada empresa em qualquer data do passado.

Monta três tabelas e uma consulta pronta (macro) em data/fundamentos.duckdb:

disponibilidade: os balanços aprovados na Fase 3 (os reprovados ficam de fora), com as duas datas em que
  cada um passa a valer:
    - regra 'normal': a data da 1ª versão (usa todos os dados, mas, nos balanços corrigidos depois, usa
      números que só foram conhecidos mais tarde);
    - regra 'conservadora': a data da última versão (nunca olha o futuro, mas atrasa os corrigidos).
saldos: a "foto" de cada balanço: ativo total, caixa, empréstimos e patrimônio líquido.
  O patrimônio líquido é a conta de nível 2 do passivo chamada "Patrimônio Líquido": é a 2.03 nas
  empresas comuns, mas 2.05, 2.07 ou 2.08 em bancos e outras financeiras. Quando não é a 2.03, o
  balanço segue o plano de contas de instituição financeira (plano_financeiro = true); nele as contas de
  empréstimos têm outro significado e ficam vazias.
trimestres: receita (3.01), resultado operacional (EBIT, 3.05) e lucro de cada trimestre, separados a partir dos
  valores acumulados no ano: 1º tri = acumulado de março; 2º = junho - março; 3º = setembro - junho;
  4º = ano (DFP) - setembro. Cada trimestre vale a partir da data em que o último documento usado na
  conta ficou público. O lucro é a conta de nível 2 da DRE chamada "Lucro/Prejuízo ... do Período": é a
  3.11 nas empresas comuns e, por exemplo, a 3.09 nos bancos; fica guardado com o código padrão 3.11.

conhecido_em(data, regra): para cada empresa, o último balanço já divulgado até a data e a soma dos
  últimos 4 trimestres (receita, EBIT e lucro dos 12 meses), só com o que estava público. Empresas cujo
  último balanço tem mais de 15 meses (pararam de divulgar) ficam de fora.

Teste "não olhar o futuro": para várias datas e as duas regras, apaga tudo o que foi divulgado depois da
data, remonta as tabelas só com o que sobrou e confere se a resposta de conhecido_em é idêntica.

As contas usadas (1, 1.01.01, 2.01.04, 2.02.01, 3.01, 3.05) seguem o plano de contas da CVM para empresas
não financeiras; nos bancos, 3.01 é a receita de intermediação financeira e 3.05 o resultado antes dos
tributos (não é EBIT).

As somas de 12 meses são feitas em DECIMAL (exato): somar números com casas decimais em ponto flutuante,
em paralelo, pode dar resultados que diferem na 15ª casa de uma execução para outra.

Uso:
    python src/montar_point_in_time.py
"""
import duckdb

BANCO = "data/fundamentos.duckdb"
DATAS_TESTE = ["2012-05-15", "2016-03-20", "2020-02-01", "2023-08-10", "2025-11-20"]
MESES_VALIDADE = 15   # balanço mais antigo que isso não conta (a empresa parou de divulgar)

# Cada comando usa {e} para o esquema (main = banco de verdade; teste = cópia truncada no teste)
# e {filtro} para cortar o que foi divulgado depois de uma data (vazio no banco de verdade).
MONTAR = [
    """
    CREATE OR REPLACE TABLE {e}.disponibilidade AS
    SELECT b.tipo, b.cnpj, b.empresa, b.data_referencia,
           b.data_primeira_versao AS disp_normal, b.data_ultima_versao AS disp_conservadora
    FROM main.balancos AS b
    WHERE NOT EXISTS (SELECT 1 FROM main.problemas AS p
                      WHERE p.tipo = b.tipo AND p.cnpj = b.cnpj AND p.data_referencia = b.data_referencia
                        AND p.gravidade = 'erro')
      {filtro}
    """,
    """
    CREATE OR REPLACE TABLE {e}.saldos AS
    WITH contas_balanco AS (
        SELECT d.tipo, d.cnpj, d.empresa, d.data_referencia, d.disp_normal, d.disp_conservadora,
               MAX(CASE WHEN c.demonstracao = 'BPA' AND c.conta = '1'       THEN c.valor END) AS ativo_total,
               MAX(CASE WHEN c.demonstracao = 'BPA' AND c.conta = '1.01.01' THEN c.valor END) AS caixa,
               MAX(CASE WHEN c.demonstracao = 'BPP' AND c.conta = '2.01.04' THEN c.valor END) AS emprestimos_cp,
               MAX(CASE WHEN c.demonstracao = 'BPP' AND c.conta = '2.02.01' THEN c.valor END) AS emprestimos_lp,
               arg_min(c.valor, c.conta) FILTER (WHERE c.demonstracao = 'BPP' AND c.conta <> '2.01.04'
                                                    AND c.conta <> '2.02.01') AS patrimonio_liquido,
               MIN(c.conta) FILTER (WHERE c.demonstracao = 'BPP' AND c.conta <> '2.01.04'
                                       AND c.conta <> '2.02.01') AS conta_pl
        FROM {e}.disponibilidade AS d
        JOIN main.contas AS c USING (tipo, cnpj, data_referencia)
        WHERE (c.demonstracao = 'BPA' AND c.conta IN ('1', '1.01.01'))
           OR (c.demonstracao = 'BPP' AND c.conta IN ('2.01.04', '2.02.01'))
           OR (c.demonstracao = 'BPP' AND regexp_matches(c.conta, '^2\\.[0-9]{{2}}$')
               AND c.descricao ILIKE '%patrim%nio%l%quido%')
        GROUP BY ALL
    )
    SELECT tipo, cnpj, empresa, data_referencia, disp_normal, disp_conservadora, ativo_total, caixa,
           CASE WHEN conta_pl = '2.03' THEN emprestimos_cp END AS emprestimos_cp,
           CASE WHEN conta_pl = '2.03' THEN emprestimos_lp END AS emprestimos_lp,
           patrimonio_liquido, conta_pl,
           conta_pl IS NOT NULL AND conta_pl <> '2.03' AS plano_financeiro
    FROM contas_balanco
    """,
    """
    CREATE OR REPLACE TABLE {e}.acumulados AS
    WITH dre AS (
        SELECT d.cnpj, d.tipo, c.data_fim, c.conta AS conta_original,
               CASE WHEN c.conta IN ('3.01', '3.05') THEN c.conta ELSE '3.11' END AS conta,
               CAST(c.valor AS DECIMAL(38, 4)) AS valor, d.disp_normal, d.disp_conservadora
        FROM {e}.disponibilidade AS d
        JOIN main.contas AS c USING (tipo, cnpj, data_referencia)
        WHERE c.demonstracao = 'DRE'
          AND (c.conta IN ('3.01', '3.05')
               OR (regexp_matches(c.conta, '^3\\.[0-9]{{2}}$') AND c.descricao ILIKE '%lucro%'
                   AND c.descricao ILIKE '%per%odo%' AND c.descricao NOT ILIKE '%por a%'))
          AND c.data_fim = c.data_referencia
          AND c.data_inicio = make_date(year(c.data_fim), 1, 1)
          AND month(c.data_fim) IN (3, 6, 9, 12) AND c.data_fim = last_day(c.data_fim)
    )
    SELECT cnpj, data_fim, conta, conta_original, valor, disp_normal, disp_conservadora
    FROM dre
    QUALIFY ROW_NUMBER() OVER (PARTITION BY cnpj, data_fim, conta
                               ORDER BY tipo, conta_original = '3.11' DESC, conta_original DESC) = 1
    """,
    """
    CREATE OR REPLACE TABLE {e}.trimestres AS
    SELECT a.cnpj, a.data_fim, a.conta,
           CASE WHEN month(a.data_fim) = 3 THEN a.valor ELSE a.valor - ant.valor END AS valor,
           CASE WHEN month(a.data_fim) = 3 THEN a.disp_normal
                ELSE greatest(a.disp_normal, ant.disp_normal) END AS disp_normal,
           CASE WHEN month(a.data_fim) = 3 THEN a.disp_conservadora
                ELSE greatest(a.disp_conservadora, ant.disp_conservadora) END AS disp_conservadora
    FROM {e}.acumulados AS a
    LEFT JOIN {e}.acumulados AS ant
           ON ant.cnpj = a.cnpj AND ant.conta = a.conta
          AND ant.data_fim = last_day(a.data_fim - INTERVAL 3 MONTH)
    WHERE month(a.data_fim) = 3 OR ant.valor IS NOT NULL
    """,
    """
    CREATE OR REPLACE MACRO {e}.conhecido_em(data_corte, regra) AS TABLE
    WITH s AS (
        SELECT *, CASE WHEN regra = 'conservadora' THEN disp_conservadora ELSE disp_normal END AS divulgado_em
        FROM {e}.saldos
    ),
    ultimo_balanco AS (
        SELECT * FROM s
        WHERE divulgado_em <= data_corte
        QUALIFY ROW_NUMBER() OVER (PARTITION BY cnpj ORDER BY data_referencia DESC, tipo) = 1
    ),
    t AS (
        SELECT *, CASE WHEN regra = 'conservadora' THEN disp_conservadora ELSE disp_normal END AS divulgado_em
        FROM {e}.trimestres
    ),
    conhecidos AS (SELECT * FROM t WHERE divulgado_em <= data_corte),
    ultimo_trimestre AS (
        SELECT cnpj, MAX(data_fim) AS ultimo_trimestre FROM conhecidos WHERE conta = '3.01' GROUP BY cnpj
    ),
    doze_meses AS (
        SELECT u.cnpj, u.ultimo_trimestre,
               SUM(valor) FILTER (WHERE conta = '3.01') AS receita,  COUNT(*) FILTER (WHERE conta = '3.01') AS n_receita,
               SUM(valor) FILTER (WHERE conta = '3.05') AS ebit,     COUNT(*) FILTER (WHERE conta = '3.05') AS n_ebit,
               SUM(valor) FILTER (WHERE conta = '3.11') AS lucro,    COUNT(*) FILTER (WHERE conta = '3.11') AS n_lucro
        FROM ultimo_trimestre AS u
        JOIN conhecidos AS c ON c.cnpj = u.cnpj
         AND c.data_fim > last_day(u.ultimo_trimestre - INTERVAL 12 MONTH) AND c.data_fim <= u.ultimo_trimestre
        GROUP BY u.cnpj, u.ultimo_trimestre
    )
    SELECT b.cnpj, b.empresa, b.tipo AS tipo_balanco, b.data_referencia AS data_balanco, b.divulgado_em,
           b.plano_financeiro, b.ativo_total, b.caixa, b.emprestimos_cp, b.emprestimos_lp, b.patrimonio_liquido,
           d.ultimo_trimestre,
           CASE WHEN d.n_receita = 4 THEN CAST(d.receita AS DOUBLE) END AS receita_12m,
           CASE WHEN d.n_ebit = 4 THEN CAST(d.ebit AS DOUBLE) END AS ebit_12m,
           CASE WHEN d.n_lucro = 4 THEN CAST(d.lucro AS DOUBLE) END AS lucro_12m
    FROM ultimo_balanco AS b
    LEFT JOIN doze_meses AS d USING (cnpj)
    WHERE b.data_referencia > CAST(data_corte AS DATE) - INTERVAL {meses} MONTH
    """,
]


def montar(banco, esquema="main", filtro=""):
    for comando in MONTAR:
        banco.execute(comando.format(e=esquema, filtro=filtro, meses=MESES_VALIDADE))


def mostrar(banco, titulo, sql):
    print(f"\n=== {titulo} ===")
    print(sql.strip())
    print("--- resposta ---")
    print(banco.sql(sql))


def teste_nao_olhar_futuro(banco):
    """Remonta tudo só com o que estava público em cada data e compara com o banco completo."""
    print("\n=== Teste: não olhar o futuro ===")
    falhas = 0
    for regra, coluna in [("normal", "b.data_primeira_versao"), ("conservadora", "b.data_ultima_versao")]:
        for data in DATAS_TESTE:
            banco.execute("CREATE SCHEMA IF NOT EXISTS teste")
            montar(banco, "teste", filtro=f"AND {coluna} <= DATE '{data}'")
            diferencas = banco.sql(f"""
                SELECT COUNT(*) FROM (
                    (SELECT * FROM main.conhecido_em(DATE '{data}', '{regra}')
                     EXCEPT ALL SELECT * FROM teste.conhecido_em(DATE '{data}', '{regra}'))
                    UNION ALL
                    (SELECT * FROM teste.conhecido_em(DATE '{data}', '{regra}')
                     EXCEPT ALL SELECT * FROM main.conhecido_em(DATE '{data}', '{regra}'))
                )
            """).fetchall()[0][0]
            empresas = banco.sql(f"SELECT COUNT(*) FROM main.conhecido_em(DATE '{data}', '{regra}')").fetchall()[0][0]
            banco.execute("DROP SCHEMA teste CASCADE")
            falhas += diferencas > 0
            print(f"  regra {regra:<12} em {data}: {empresas:4} empresas, "
                  f"{'OK' if diferencas == 0 else f'FALHOU ({diferencas} linhas diferentes)'}")
    print("Resultado do teste:", "OK" if falhas == 0 else f"{falhas} FALHAS")
    return falhas == 0


def main():
    banco = duckdb.connect(BANCO)
    if not banco.sql("SELECT * FROM duckdb_tables() WHERE table_name = 'problemas'").fetchall():
        raise SystemExit("Falta a tabela problemas. Rode antes: python src/conferir_qualidade.py")

    print("Montando as tabelas disponibilidade, saldos e trimestres e a consulta conhecido_em...")
    montar(banco)

    mostrar(banco, "1. Tamanho das tabelas", """
        SELECT 'disponibilidade' AS tabela, COUNT(*) AS linhas FROM disponibilidade
        UNION ALL SELECT 'saldos', COUNT(*) FROM saldos
        UNION ALL SELECT 'trimestres', COUNT(*) FROM trimestres
    """)

    mostrar(banco, "2. A máquina do tempo na Embraer: uma semana antes e uma semana depois do balanço de 2024", """
        SELECT DATE '2025-02-20' AS consulta_em, data_balanco, divulgado_em, ultimo_trimestre,
               ROUND(receita_12m / 1e6) AS receita_12m_mi, ROUND(lucro_12m / 1e6) AS lucro_12m_mi,
               ROUND(patrimonio_liquido / 1e6) AS patrimonio_mi
        FROM conhecido_em(DATE '2025-02-20', 'normal') WHERE empresa ILIKE '%EMBRAER%'
        UNION ALL
        SELECT DATE '2025-03-06', data_balanco, divulgado_em, ultimo_trimestre,
               ROUND(receita_12m / 1e6), ROUND(lucro_12m / 1e6), ROUND(patrimonio_liquido / 1e6)
        FROM conhecido_em(DATE '2025-03-06', 'normal') WHERE empresa ILIKE '%EMBRAER%'
    """)

    mostrar(banco, "3. Quantas empresas o banco conhecia no início de cada ano (o universo sem viés de sobrevivência)", """
        SELECT year(d) AS ano, COUNT(*) AS empresas_com_balanco,
               COUNT(receita_12m) AS com_receita_12m,
               COUNT(*) FILTER (WHERE cnpj NOT IN (SELECT cnpj FROM conhecido_em(DATE '2026-11-30', 'normal')))
                   AS ja_nao_existem_hoje
        FROM (SELECT unnest(generate_series(DATE '2011-01-01', DATE '2026-01-01', INTERVAL 1 YEAR))::DATE AS d) AS datas,
             LATERAL (SELECT * FROM conhecido_em(datas.d, 'normal'))
        GROUP BY ano
        ORDER BY ano
    """)

    mostrar(banco, "4. Onde está o patrimônio líquido e o lucro (plano de contas comum x financeiro)", """
        SELECT 'patrimônio líquido' AS item, conta_pl AS conta, COUNT(*) AS balancos, COUNT(DISTINCT cnpj) AS empresas
        FROM saldos GROUP BY conta_pl
        UNION ALL
        SELECT 'lucro do período', conta_original, COUNT(*), COUNT(DISTINCT cnpj)
        FROM acumulados WHERE conta = '3.11' GROUP BY conta_original
        ORDER BY item, balancos DESC
    """)

    mostrar(banco, "5. Os bancos no fim de novembro de 2026 (R$ bilhões)", """
        SELECT left(empresa, 30) AS empresa, plano_financeiro, data_balanco, ROUND(patrimonio_liquido / 1e9, 1) AS pl_bi,
               ROUND(lucro_12m / 1e9, 1) AS lucro_12m_bi, ROUND(lucro_12m / patrimonio_liquido, 3) AS roe
        FROM conhecido_em(DATE '2026-11-30', 'normal')
        WHERE empresa ILIKE 'ITAU UNIBANCO HOLDING%' OR empresa ILIKE 'BCO BRADESCO%'
           OR empresa ILIKE 'BANCO SANTANDER%' OR empresa ILIKE 'BCO BRASIL%' OR empresa ILIKE 'BANESTES%'
        ORDER BY pl_bi DESC
    """)

    mostrar(banco, "6. Normal x conservadora em 30/06/2020: quantas empresas mudam de número", """
        SELECT COUNT(*) AS empresas,
               COUNT(*) FILTER (WHERE n.data_balanco IS DISTINCT FROM c.data_balanco) AS balanco_diferente,
               COUNT(*) FILTER (WHERE n.lucro_12m IS DISTINCT FROM c.lucro_12m) AS lucro_12m_diferente
        FROM conhecido_em(DATE '2020-06-30', 'normal') AS n
        LEFT JOIN conhecido_em(DATE '2020-06-30', 'conservadora') AS c USING (cnpj)
    """)

    teste_nao_olhar_futuro(banco)
    banco.close()
    print(f"\nTabelas e a consulta conhecido_em salvas em {BANCO}")


if __name__ == "__main__":
    main()