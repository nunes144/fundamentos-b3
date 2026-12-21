"""Fase 3 (investigação): de onde vêm os números duplicados?

O teste "duplicado" reprovou 115 balanços. Antes de decidir o que fazer, este script olha os casos:
  1. as cópias têm o mesmo valor (repetição inofensiva) ou valores diferentes (conflito de verdade)?
  2. em que tipo de balanço e em que anos elas aparecem?
  3. um exemplo, linha por linha, no banco e no arquivo original da CVM.

Uso:
    python src/investigar_duplicados.py
"""
import glob

import duckdb

BANCO = "data/fundamentos.duckdb"
PASTA = "data/cvm"


def mostrar(banco, titulo, sql):
    print(f"\n=== {titulo} ===")
    print(banco.sql(sql))


def main():
    banco = duckdb.connect(BANCO, read_only=True)
    banco.execute("""
        CREATE TEMP TABLE grupos AS
        SELECT tipo, cnpj, data_referencia, demonstracao, conta, data_inicio, data_fim,
               COUNT(*) AS copias, COUNT(DISTINCT valor) AS valores_distintos,
               MIN(valor) AS menor, MAX(valor) AS maior
        FROM contas
        GROUP BY tipo, cnpj, data_referencia, demonstracao, conta, data_inicio, data_fim
        HAVING COUNT(*) > 1
    """)

    mostrar(banco, "1. As cópias têm o mesmo valor?", """
        SELECT CASE WHEN valores_distintos = 1 THEN 'mesmo valor' ELSE 'valores diferentes' END AS caso,
               COUNT(*) AS numeros_duplicados,
               COUNT(DISTINCT (tipo, cnpj, data_referencia)) AS balancos
        FROM grupos
        GROUP BY caso
    """)

    mostrar(banco, "2. Onde aparecem: tipo de balanço, ano e demonstração", """
        SELECT tipo, year(data_referencia) AS ano, demonstracao,
               COUNT(DISTINCT (tipo, cnpj, data_referencia)) AS balancos
        FROM grupos
        GROUP BY tipo, ano, demonstracao
        ORDER BY tipo, ano, demonstracao
    """)

    exemplo = banco.sql("""
        SELECT g.tipo, g.cnpj, g.data_referencia, b.empresa
        FROM grupos AS g JOIN balancos AS b USING (tipo, cnpj, data_referencia)
        WHERE g.demonstracao = 'BPA' AND g.conta = '1'
        ORDER BY g.copias DESC, b.empresa
        LIMIT 1
    """).fetchall()
    if not exemplo:
        print("\nNenhum ativo total duplicado para mostrar como exemplo.")
        return
    tipo, cnpj, data, empresa = exemplo[0]
    print(f"\nExemplo: {empresa} ({tipo} de {data})")

    mostrar(banco, "3. O ativo total desse balanço no banco", f"""
        SELECT versao, escopo, data_inicio, data_fim, conta, descricao, valor
        FROM contas
        WHERE tipo = '{tipo}' AND cnpj = '{cnpj}' AND data_referencia = DATE '{data}'
          AND demonstracao = 'BPA' AND conta = '1'
    """)

    arquivo = glob.glob(f"{PASTA}/{tipo.lower()}/{data.year}/*_BPA_*_{data.year}.csv")
    mostrar(banco, "4. As mesmas linhas no arquivo original da CVM (colunas principais)", f"""
        SELECT list_last(string_split(replace(filename, chr(92), '/'), '/')) AS arquivo,
               VERSAO, GRUPO_DFP, ORDEM_EXERC, DT_FIM_EXERC, ESCALA_MOEDA, DS_CONTA, VL_CONTA
        FROM read_csv({[a.replace(chr(92), '/') for a in arquivo]}, sep=';', header=true, encoding='utf-8',
                      all_varchar=true, quote='', escape='', filename=true, union_by_name=true)
        WHERE CNPJ_CIA = '{cnpj}' AND DT_REFER = '{data}' AND CD_CONTA = '1'
    """)

    mostrar(banco, "5. Esse balanço no índice de documentos (todas as versões)", f"""
        SELECT tipo, versao, data_recebimento, id_documento, empresa
        FROM documentos
        WHERE tipo = '{tipo}' AND cnpj = '{cnpj}' AND data_referencia = DATE '{data}'
        ORDER BY versao
    """)
    banco.close()


if __name__ == "__main__":
    main()