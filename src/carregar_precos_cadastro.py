"""Fase 5, etapa 2: carrega no banco os preços da B3, o cadastro das ações (FCA) e o número de ações.

Cria três tabelas em data/fundamentos.duckdb:

cotacoes: um pregão de uma ação por linha, lido dos arquivos COTAHIST da B3 (texto de largura fixa:
  cada informação ocupa posições fixas da linha, conforme o layout oficial da B3). Entram só ações no
  mercado à vista (TPMERC 010), no lote padrão e nas situações especiais (empresas em recuperação judicial,
  concordatárias etc.), que importam para não haver viés de sobrevivência. O preço é dividido pelo fator
  de cotação (alguns papéis eram cotados por lote de mil ações). Preços NÃO ajustados por proventos.
  A coluna distribuicao (DISMES no layout da B3) é o número sequencial do "estado de direito" do papel:
  muda no dia em que a ação passa a ser negociada sem um direito (ex-dividendo, ex-desdobramento,
  ex-grupamento...). Serve para separar um salto de preço causado por desdobramento ou grupamento de
  um salto causado por notícia.

valores_mobiliarios_brutos: o arquivo de valores mobiliários do FCA (CVM), como veio, todas as colunas em
  texto. A ponte entre o CNPJ e o código de negociação é montada na próxima etapa, depois de conhecermos
  as colunas.

composicao_capital_bruta: o número de ações de cada balanço (DFP e ITR), como veio da CVM.

No fim, mostra o formato de cada tabela e exemplos da Embraer, para desenharmos a etapa dos indicadores.

Uso:
    python src/carregar_precos_cadastro.py
"""
import glob

import duckdb

BANCO = "data/fundamentos.duckdb"
SITUACOES = ("02", "05", "06", "07", "08", "09", "11")   # códigos BDI: lote padrão e situações especiais


def mostrar(banco, titulo, sql):
    print(f"\n=== {titulo} ===")
    print(banco.sql(sql))


def main():
    if not glob.glob("data/b3/COTAHIST_A*.TXT"):
        raise SystemExit("Não encontrei as cotações. Rode antes: python src/baixar_b3_fca.py")
    banco = duckdb.connect(BANCO)

    print("1/3 Cotações da B3...")
    banco.execute(f"""
        CREATE OR REPLACE TABLE cotacoes AS
        SELECT
            CAST(strptime(substr(linha, 3, 8), '%Y%m%d') AS DATE)       AS data,
            trim(substr(linha, 13, 12))                                AS ticker,
            substr(linha, 11, 2)                                       AS codigo_bdi,
            trim(substr(linha, 28, 12))                                AS nome,
            trim(substr(linha, 40, 10))                                AS especificacao,
            CAST(substr(linha, 109, 13) AS BIGINT) / 100.0
                / CAST(substr(linha, 211, 7) AS INTEGER)              AS preco_fechamento,
            CAST(substr(linha, 171, 18) AS HUGEINT) / 100.0            AS volume,
            CAST(substr(linha, 148, 5) AS INTEGER)                     AS negocios,
            substr(linha, 231, 12)                                     AS isin,
            TRY_CAST(substr(linha, 243, 3) AS INTEGER)                 AS distribuicao
        FROM read_csv('data/b3/COTAHIST_A*.TXT', header=false, columns={{'linha': 'VARCHAR'}},
                      delim='\\t', quote='', escape='', auto_detect=false)
        WHERE substr(linha, 1, 2) = '01' AND substr(linha, 25, 3) = '010'
          AND substr(linha, 11, 2) IN {SITUACOES}
    """)

    print("2/3 Valores mobiliários do formulário cadastral (FCA)...")
    fca = glob.glob("data/cvm/fca/*/fca_cia_aberta_valor_mobiliario_*.csv")
    if not fca:
        raise SystemExit("Não encontrei os arquivos do FCA. Rode antes: python src/baixar_b3_fca.py")
    banco.execute("""
        CREATE OR REPLACE TABLE valores_mobiliarios_brutos AS
        SELECT * FROM read_csv('data/cvm/fca/*/fca_cia_aberta_valor_mobiliario_*.csv', sep=';', header=true,
                               encoding='utf-8', all_varchar=true, quote='', escape='',
                               filename=true, union_by_name=true)
    """)

    print("3/3 Composição do capital (número de ações) dos balanços...")
    banco.execute("""
        CREATE OR REPLACE TABLE composicao_capital_bruta AS
        SELECT * FROM read_csv('data/cvm/*/*/*_cia_aberta_composicao_capital_*.csv', sep=';', header=true,
                               encoding='utf-8', all_varchar=true, quote='', escape='',
                               filename=true, union_by_name=true)
    """)

    mostrar(banco, "1. Cotações por ano: pregões, ações e linhas", """
        SELECT year(data) AS ano, COUNT(DISTINCT data) AS pregoes, COUNT(DISTINCT ticker) AS acoes,
               COUNT(*) AS linhas
        FROM cotacoes GROUP BY ano ORDER BY ano
    """)

    mostrar(banco, "2. Embraer: último fechamento de cada ano (preço sem ajuste)", """
        SELECT year(data) AS ano, ticker, arg_max(preco_fechamento, data) AS fechamento, MAX(data) AS ultimo_pregao
        FROM cotacoes WHERE ticker IN ('EMBR3', 'EMBJ3')
        GROUP BY ano, ticker ORDER BY ano, ticker
    """)

    mostrar(banco, "3. Colunas do FCA (valores mobiliários)", "DESCRIBE valores_mobiliarios_brutos")
    mostrar(banco, "4. FCA: linhas por arquivo (ano)", """
        SELECT list_last(string_split(replace(filename, chr(92), '/'), '/')) AS arquivo, COUNT(*) AS linhas
        FROM valores_mobiliarios_brutos GROUP BY arquivo ORDER BY arquivo
    """)
    mostrar(banco, "5. FCA: linhas da Embraer (até 8)", """
        SELECT * EXCLUDE (filename) FROM valores_mobiliarios_brutos AS v
        WHERE CAST(v AS VARCHAR) ILIKE '%EMBRAER%' LIMIT 8
    """)

    mostrar(banco, "6. Colunas da composição do capital", "DESCRIBE composicao_capital_bruta")
    mostrar(banco, "7. Composição do capital: linhas da Embraer (as 6 mais recentes)", """
        SELECT * EXCLUDE (filename) FROM composicao_capital_bruta AS c
        WHERE CAST(c AS VARCHAR) ILIKE '%EMBRAER%'
        ORDER BY DT_REFER DESC LIMIT 6
    """)

    banco.close()
    print(f"\nTabelas cotacoes, valores_mobiliarios_brutos e composicao_capital_bruta salvas em {BANCO}")


if __name__ == "__main__":
    main()