"""Fase 2: carrega as demonstrações financeiras de todos os anos em tabelas organizadas no banco.

Cria duas tabelas em data/fundamentos.duckdb:

balancos: uma linha por balanço (empresa + tipo + data de referência), com as duas datas que importam:
  - data_primeira_versao: quando o balanço ficou público pela primeira vez;
  - data_ultima_versao: quando chegou a versão cujos números a CVM guarda (só a mais recente).

contas: uma linha por número de cada balanço, por exemplo "receita da empresa X no 2º trimestre de 2023".
  - demonstracao: BPA (ativo), BPP (passivo e patrimônio), DRE (resultado), DFC_MI ou DFC_MD (fluxo de caixa);
  - escopo: 'con' (consolidado, a empresa com as controladas) ou 'ind' (individual, só a empresa-mãe).
    Usa o consolidado; o individual entra só para os balanços que não têm consolidado (empresas sem
    controladas);
  - data_inicio e data_fim: o período do número (na DRE do ITR há o trimestre e o acumulado do ano);
  - valor: sempre em reais (a CVM informa alguns balanços em milhares; o código converte).
Só entra o exercício atual de cada balanço ("ÚLTIMO"); a coluna de comparação com o ano anterior
("PENÚLTIMO") é descartada, porque o mesmo número já vem no balanço do ano anterior. Linhas repetidas
idênticas (há arquivos com a mesma demonstração copiada várias vezes) entram uma vez só.

Precisa dos CSV padronizados em UTF-8 (python src/baixar_cvm.py) e da tabela documentos, criada na
Fase 1 (python src/explorar_cvm.py).

Uso:
    python src/carregar_demonstracoes.py
"""
import glob
import time

import duckdb

PASTA = "data/cvm"
BANCO = "data/fundamentos.duckdb"
DEMONSTRACOES = ["BPA", "BPP", "DRE", "DFC_MI", "DFC_MD"]


def ler_demonstracoes(escopo):
    """Trecho de SQL que lê, de uma vez, todos os arquivos de um escopo (con ou ind), de todos os anos.

    A CVM não usa aspas para delimitar os campos; uma descrição como '"Swaps" não realizados' tem aspas que
    fazem parte do texto. Por isso quote='' e escape='': as aspas são lidas como letras comuns.

    Alguns arquivos repetem a mesma demonstração inteira (até 4 cópias idênticas de cada linha). O DISTINCT
    guarda uma cópia só; linhas da mesma conta com valores diferentes continuam todas e são apontadas pelo
    teste de duplicados da Fase 3."""
    arquivos = [f"{PASTA}/*/*/*_cia_aberta_{d}_{escopo}_*.csv" for d in DEMONSTRACOES]
    arquivos = [padrao for padrao in arquivos if glob.glob(padrao)]   # ignora demonstrações sem arquivo
    # O balanço patrimonial é uma foto de um dia: só a DRE e o fluxo de caixa têm data de início.
    tem_inicio = any("_BP" not in padrao for padrao in arquivos)
    data_inicio = "TRY_CAST(DT_INI_EXERC AS DATE)" if tem_inicio else "CAST(NULL AS DATE)"
    return f"""
        SELECT DISTINCT
            CASE WHEN filename LIKE '%dfp_cia_aberta%' THEN 'DFP' ELSE 'ITR' END   AS tipo,
            CNPJ_CIA                                                             AS cnpj,
            CAST(DT_REFER AS DATE)                                               AS data_referencia,
            CAST(VERSAO AS INTEGER)                                              AS versao,
            regexp_extract(filename, '_cia_aberta_([A-Z_]+)_(con|ind)_', 1)      AS demonstracao,
            '{escopo}'                                                           AS escopo,
            {data_inicio}                                                        AS data_inicio,
            CAST(DT_FIM_EXERC AS DATE)                                           AS data_fim,
            CD_CONTA                                                             AS conta,
            DS_CONTA                                                             AS descricao,
            ST_CONTA_FIXA = 'S'                                                  AS conta_fixa,
            TRY_CAST(VL_CONTA AS DOUBLE) * CASE WHEN ESCALA_MOEDA = 'MIL' THEN 1000 ELSE 1 END AS valor
        FROM read_csv({arquivos}, sep=';', header=true, encoding='utf-8', all_varchar=true,
                      quote='', escape='', filename=true, union_by_name=true)
        WHERE ORDEM_EXERC NOT LIKE 'PEN%'
    """


def mostrar(banco, titulo, sql):
    print(f"\n=== {titulo} ===")
    print(sql.strip())
    print("--- resposta ---")
    print(banco.sql(sql))


def main():
    if not glob.glob(f"{PASTA}/*/*/*_BPA_con_*.csv"):
        raise SystemExit("Não encontrei os arquivos da CVM. Rode antes: python src/baixar_cvm.py")
    banco = duckdb.connect(BANCO)
    if not banco.sql("SELECT * FROM duckdb_tables() WHERE table_name = 'documentos'").fetchall():
        raise SystemExit("Falta a tabela documentos. Rode antes: python src/explorar_cvm.py")

    inicio = time.time()
    print("1/3 Montando a tabela balancos (datas da primeira e da última versão)...")
    banco.execute("""
        CREATE OR REPLACE TABLE balancos AS
        SELECT
            tipo, cnpj,
            arg_max(codigo_cvm, versao)        AS codigo_cvm,
            arg_max(empresa, versao)           AS empresa,
            data_referencia,
            MIN(data_recebimento)              AS data_primeira_versao,
            MAX(versao)                        AS ultima_versao,
            arg_max(data_recebimento, versao)  AS data_ultima_versao
        FROM documentos
        GROUP BY tipo, cnpj, data_referencia
    """)

    print("2/3 Carregando as demonstrações consolidadas (pode levar alguns minutos)...")
    banco.execute(f"CREATE OR REPLACE TABLE contas AS {ler_demonstracoes('con')}")

    print("3/3 Completando com as individuais, só para os balanços sem consolidado...")
    banco.execute(f"""
        INSERT INTO contas
        SELECT i.* FROM ({ler_demonstracoes('ind')}) AS i
        WHERE NOT EXISTS (
            SELECT 1 FROM contas AS c
            WHERE c.tipo = i.tipo AND c.cnpj = i.cnpj AND c.data_referencia = i.data_referencia
        )
    """)
    print(f"Carga concluída em {time.time() - inicio:.0f} segundos.")

    mostrar(banco, "1. Tamanho das tabelas", """
        SELECT 'balancos' AS tabela, COUNT(*) AS linhas FROM balancos
        UNION ALL
        SELECT 'contas', COUNT(*) FROM contas
    """)

    mostrar(banco, "2. Linhas por demonstração e escopo", """
        SELECT demonstracao, escopo, COUNT(*) AS linhas, COUNT(DISTINCT cnpj) AS empresas
        FROM contas
        GROUP BY demonstracao, escopo
        ORDER BY demonstracao, escopo
    """)

    mostrar(banco, "3. Conferência: quantos balanços do índice têm números carregados", """
        SELECT b.tipo,
               COUNT(*) AS balancos,
               SUM(CASE WHEN c.cnpj IS NOT NULL THEN 1 ELSE 0 END) AS com_numeros,
               ROUND(100.0 * SUM(CASE WHEN c.cnpj IS NOT NULL THEN 1 ELSE 0 END) / COUNT(*), 1) AS pct
        FROM balancos AS b
        LEFT JOIN (SELECT DISTINCT tipo, cnpj, data_referencia FROM contas) AS c
               ON c.tipo = b.tipo AND c.cnpj = b.cnpj AND c.data_referencia = b.data_referencia
        GROUP BY b.tipo
        ORDER BY b.tipo
    """)

    mostrar(banco, "4. Conferência: a versão dos números é a última versão do índice?", """
        SELECT COUNT(*) AS balancos,
               SUM(CASE WHEN c.versao = b.ultima_versao THEN 1 ELSE 0 END) AS versao_igual,
               SUM(CASE WHEN c.versao < b.ultima_versao THEN 1 ELSE 0 END) AS versao_anterior
        FROM balancos AS b
        JOIN (SELECT tipo, cnpj, data_referencia, MAX(versao) AS versao FROM contas
              GROUP BY tipo, cnpj, data_referencia) AS c
          ON c.tipo = b.tipo AND c.cnpj = b.cnpj AND c.data_referencia = b.data_referencia
    """)

    mostrar(banco, "5. Quanto a limitação das versões pesa: balanços cujos números chegaram depois da 1ª versão", """
        SELECT tipo,
               COUNT(*) AS balancos,
               SUM(CASE WHEN data_ultima_versao > data_primeira_versao THEN 1 ELSE 0 END) AS corrigidos,
               SUM(CASE WHEN data_ultima_versao - data_primeira_versao > 90 THEN 1 ELSE 0 END) AS corrigidos_90_dias_depois
        FROM balancos
        GROUP BY tipo
        ORDER BY tipo
    """)

    mostrar(banco, "6. Exemplo: as principais linhas da Embraer no balanço anual de 2025 (R$ milhões)", """
        SELECT c.demonstracao, c.conta, c.descricao, ROUND(c.valor / 1e6, 1) AS valor_milhoes
        FROM contas AS c
        JOIN balancos AS b ON b.tipo = c.tipo AND b.cnpj = c.cnpj AND b.data_referencia = c.data_referencia
        WHERE c.tipo = 'DFP' AND b.empresa ILIKE '%EMBRAER%' AND year(c.data_referencia) = 2025
          AND c.conta IN ('1', '2.03', '3.01', '3.05', '3.11')
        ORDER BY c.demonstracao, c.conta
    """)

    banco.close()
    print(f"\nTabelas balancos e contas salvas em {BANCO}")


if __name__ == "__main__":
    main()