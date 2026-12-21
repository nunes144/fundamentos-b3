"""Fase 3: confere a qualidade dos dados carregados e registra cada problema encontrado.

Cria a tabela problemas em data/fundamentos.duckdb: uma linha por problema, com o balanço, o teste que
falhou, a gravidade e um detalhe. Duas gravidades:
  - erro: o balanço não é confiável e fica de fora das fases seguintes;
  - aviso: o balanço é usado, mas o problema fica registrado para quem for analisar a empresa.

Testes (todos em SQL, sobre os 11 milhões de linhas):
  1. duplicado (erro): a mesma conta, no mesmo período, aparece com valores diferentes no mesmo balanço
     (as cópias idênticas já são removidas na carga da Fase 2; as que sobram são conflitos de verdade);
  2. dois_escopos (erro): o mesmo balanço entrou como consolidado e como individual;
  3. data_impossivel (erro): balanço entregue antes do fim do período a que se refere;
  4. ativo_diferente_passivo (erro): ativo total diferente de passivo total (que inclui o patrimônio
     líquido), com tolerância de 0,1% para arredondamentos;
  5. sem_ativo_ou_passivo (erro): falta o ativo total ou o passivo total;
  6. trimestres_nao_somam (aviso): a receita acumulada de janeiro a setembro (no ITR do 3º trimestre) é
     diferente da soma das receitas dos três trimestres, com tolerância de 1%;
  7. escala_suspeita (aviso): ativo total mais de 500 vezes maior ou menor que a mediana da própria
     empresa, sinal de valor em milhares informado como reais (ou o contrário);
  8. sem_dre (aviso): balanço anual sem demonstração do resultado.

Uso:
    python src/conferir_qualidade.py
"""
import duckdb

BANCO = "data/fundamentos.duckdb"
TOLERANCIA_BALANCO = 0.001     # 0,1% do ativo total
TOLERANCIA_TRIMESTRES = 0.01   # 1% da receita acumulada
FATOR_ESCALA = 500

TESTES = {
    "duplicado": ("erro", """
        SELECT tipo, cnpj, data_referencia,
               'conta ' || conta || ' (' || demonstracao || ') aparece ' || COUNT(*) || ' vezes, com '
               || COUNT(DISTINCT valor) || ' valores diferentes' AS detalhe
        FROM contas
        GROUP BY tipo, cnpj, data_referencia, demonstracao, conta, data_inicio, data_fim
        HAVING COUNT(*) > 1
        QUALIFY ROW_NUMBER() OVER (PARTITION BY tipo, cnpj, data_referencia ORDER BY conta) = 1
    """),
    "dois_escopos": ("erro", """
        SELECT tipo, cnpj, data_referencia, 'consolidado e individual no mesmo balanço' AS detalhe
        FROM contas
        GROUP BY tipo, cnpj, data_referencia
        HAVING COUNT(DISTINCT escopo) > 1
    """),
    "data_impossivel": ("erro", """
        SELECT tipo, cnpj, data_referencia,
               'entregue em ' || data_primeira_versao || ', antes do fim do período' AS detalhe
        FROM balancos
        WHERE data_primeira_versao < data_referencia
    """),
    "ativo_diferente_passivo": ("erro", f"""
        SELECT a.tipo, a.cnpj, a.data_referencia,
               'ativo ' || ROUND(a.valor / 1e6, 1) || ' x passivo ' || ROUND(p.valor / 1e6, 1) || ' (R$ milhões)' AS detalhe
        FROM contas AS a
        JOIN contas AS p ON p.tipo = a.tipo AND p.cnpj = a.cnpj AND p.data_referencia = a.data_referencia
                        AND p.demonstracao = 'BPP' AND p.conta = '2'
        WHERE a.demonstracao = 'BPA' AND a.conta = '1'
          AND abs(a.valor - p.valor) > {TOLERANCIA_BALANCO} * greatest(abs(a.valor), abs(p.valor), 1)
    """),
    "sem_ativo_ou_passivo": ("erro", """
        SELECT b.tipo, b.cnpj, b.data_referencia, 'falta o ativo total ou o passivo total' AS detalhe
        FROM balancos AS b
        WHERE NOT EXISTS (SELECT 1 FROM contas AS c WHERE c.tipo = b.tipo AND c.cnpj = b.cnpj
                          AND c.data_referencia = b.data_referencia AND c.demonstracao = 'BPA' AND c.conta = '1')
           OR NOT EXISTS (SELECT 1 FROM contas AS c WHERE c.tipo = b.tipo AND c.cnpj = b.cnpj
                          AND c.data_referencia = b.data_referencia AND c.demonstracao = 'BPP' AND c.conta = '2')
    """),
    "trimestres_nao_somam": ("aviso", f"""
        WITH receita AS (
            SELECT cnpj, data_inicio, data_fim, valor
            FROM contas
            WHERE tipo = 'ITR' AND demonstracao = 'DRE' AND conta = '3.01'
        ),
        por_ano AS (
            SELECT cnpj, year(data_fim) AS ano,
                   MAX(CASE WHEN month(data_inicio) = 1 AND month(data_fim) = 9 THEN valor END) AS acumulado_9m,
                   MAX(CASE WHEN month(data_inicio) = 1 AND month(data_fim) = 3 THEN valor END) AS t1,
                   MAX(CASE WHEN month(data_inicio) = 4 AND month(data_fim) = 6 THEN valor END) AS t2,
                   MAX(CASE WHEN month(data_inicio) = 7 AND month(data_fim) = 9 THEN valor END) AS t3
            FROM receita
            GROUP BY cnpj, ano
        )
        SELECT 'ITR' AS tipo, cnpj, make_date(ano, 9, 30) AS data_referencia,
               'receita jan-set ' || ROUND(acumulado_9m / 1e6, 1) || ' x soma dos trimestres '
               || ROUND((t1 + t2 + t3) / 1e6, 1) || ' (R$ milhões)' AS detalhe
        FROM por_ano
        WHERE acumulado_9m IS NOT NULL AND t1 IS NOT NULL AND t2 IS NOT NULL AND t3 IS NOT NULL
          AND abs(acumulado_9m - (t1 + t2 + t3)) > {TOLERANCIA_TRIMESTRES} * greatest(abs(acumulado_9m), 1)
    """),
    "escala_suspeita": ("aviso", f"""
        WITH ativo AS (
            SELECT tipo, cnpj, data_referencia, valor,
                   median(valor) OVER (PARTITION BY cnpj) AS mediana
            FROM contas
            WHERE demonstracao = 'BPA' AND conta = '1' AND valor > 0
        )
        SELECT tipo, cnpj, data_referencia,
               'ativo total ' || ROUND(valor / mediana, 4) || ' vezes a mediana da empresa' AS detalhe
        FROM ativo
        WHERE valor > {FATOR_ESCALA} * mediana OR valor < mediana / {FATOR_ESCALA}
    """),
    "sem_dre": ("aviso", """
        SELECT b.tipo, b.cnpj, b.data_referencia, 'balanço anual sem demonstração do resultado' AS detalhe
        FROM balancos AS b
        WHERE b.tipo = 'DFP'
          AND NOT EXISTS (SELECT 1 FROM contas AS c WHERE c.tipo = b.tipo AND c.cnpj = b.cnpj
                          AND c.data_referencia = b.data_referencia AND c.demonstracao = 'DRE')
    """),
}


def mostrar(banco, titulo, sql):
    print(f"\n=== {titulo} ===")
    print(banco.sql(sql))


def main():
    banco = duckdb.connect(BANCO)
    if not banco.sql("SELECT * FROM duckdb_tables() WHERE table_name = 'contas'").fetchall():
        raise SystemExit("Faltam as tabelas da Fase 2. Rode antes: python src/carregar_demonstracoes.py")

    banco.execute("""
        CREATE OR REPLACE TABLE problemas (
            tipo VARCHAR, cnpj VARCHAR, data_referencia DATE,
            teste VARCHAR, gravidade VARCHAR, detalhe VARCHAR
        )
    """)
    print("Rodando os testes...")
    for nome, (gravidade, sql) in TESTES.items():
        banco.execute(f"""
            INSERT INTO problemas
            SELECT tipo, cnpj, data_referencia, '{nome}', '{gravidade}', detalhe FROM ({sql})
        """)
        quantos = banco.sql(f"SELECT COUNT(*) FROM problemas WHERE teste = '{nome}'").fetchall()[0][0]
        print(f"  {nome:<26} {gravidade:<6} {quantos:>7} balanços")

    mostrar(banco, "1. Resumo: balanços aprovados, com aviso e reprovados", """
        WITH situacao AS (
            SELECT b.tipo,
                   CASE WHEN EXISTS (SELECT 1 FROM problemas p WHERE p.tipo = b.tipo AND p.cnpj = b.cnpj
                                     AND p.data_referencia = b.data_referencia AND p.gravidade = 'erro')
                        THEN 'reprovado'
                        WHEN EXISTS (SELECT 1 FROM problemas p WHERE p.tipo = b.tipo AND p.cnpj = b.cnpj
                                     AND p.data_referencia = b.data_referencia)
                        THEN 'com aviso'
                        ELSE 'aprovado' END AS situacao
            FROM balancos AS b
        )
        SELECT tipo, situacao, COUNT(*) AS balancos,
               ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (PARTITION BY tipo), 1) AS pct
        FROM situacao
        GROUP BY tipo, situacao
        ORDER BY tipo, situacao
    """)

    mostrar(banco, "2. Reprovados por ano (para ver se o problema se concentra em algum período)", """
        SELECT year(data_referencia) AS ano, COUNT(DISTINCT (tipo, cnpj, data_referencia)) AS balancos_reprovados
        FROM problemas
        WHERE gravidade = 'erro'
        GROUP BY ano
        ORDER BY ano
    """)

    mostrar(banco, "3. Exemplos de cada teste (até 3 por teste)", """
        SELECT p.teste, b.empresa, p.tipo, p.data_referencia, p.detalhe
        FROM problemas AS p
        JOIN balancos AS b USING (tipo, cnpj, data_referencia)
        QUALIFY ROW_NUMBER() OVER (PARTITION BY p.teste ORDER BY b.empresa, p.data_referencia) <= 3
        ORDER BY p.teste, b.empresa
    """)

    mostrar(banco, "4. A Embraer passou nos testes?", """
        SELECT b.tipo, COUNT(*) AS balancos,
               COUNT(p.teste) FILTER (WHERE p.gravidade = 'erro') AS erros,
               COUNT(p.teste) FILTER (WHERE p.gravidade = 'aviso') AS avisos
        FROM balancos AS b
        LEFT JOIN problemas AS p USING (tipo, cnpj, data_referencia)
        WHERE b.empresa ILIKE '%EMBRAER%'
        GROUP BY b.tipo
        ORDER BY b.tipo
    """)

    banco.close()
    print(f"\nTabela problemas salva em {BANCO}")


if __name__ == "__main__":
    main()