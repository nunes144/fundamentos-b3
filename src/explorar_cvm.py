"""Fase 1, etapa 2: cria o banco de dados, carrega o índice de documentos da CVM e explora os dados com SQL.

O índice (um CSV por tipo e ano) tem uma linha por documento entregue à CVM: qual empresa, de que data
(DT_REFER, o fim do período: 31/12 no DFP, 31/03, 30/06 ou 30/09 no ITR), qual versão (reapresentações
ganham versão 2, 3...) e quando a CVM recebeu (DT_RECEB). A data de recebimento é a base de tudo:
é a partir dela que o número passa a ser público.

Este script:
  1. cria o banco data/fundamentos.duckdb e a tabela documentos (todos os anos de DFP e ITR);
  2. faz 6 perguntas em SQL sobre os dados reais, mostrando o comando e a resposta;
  3. confere se os arquivos de demonstrações trazem uma versão ou várias por documento.

Uso:
    python src/explorar_cvm.py
"""
import glob
import os

import duckdb

PASTA = "data/cvm"
BANCO = "data/fundamentos.duckdb"


def perguntar(banco, titulo, sql):
    print(f"\n=== {titulo} ===")
    print(sql.strip())
    print("--- resposta ---")
    print(banco.sql(sql))


def main():
    indices = glob.glob(f"{PASTA}/*/*/*_cia_aberta_????.csv")
    if not indices:
        raise SystemExit("Não encontrei os arquivos da CVM. Rode antes: python src/baixar_cvm.py")
    print(f"Arquivos de índice encontrados: {len(indices)}")

    banco = duckdb.connect(BANCO)
    # read_csv lê todos os índices de uma vez: separador ";", texto em UTF-8 (padronizado no download).
    # filename=true guarda de qual arquivo veio cada linha (para sabermos se é DFP ou ITR).
    banco.execute(f"""
        CREATE OR REPLACE TABLE documentos AS
        SELECT
            CASE WHEN filename LIKE '%dfp_cia_aberta%' THEN 'DFP' ELSE 'ITR' END AS tipo,
            CNPJ_CIA                     AS cnpj,
            CAST(CD_CVM AS INTEGER)      AS codigo_cvm,
            DENOM_CIA                    AS empresa,
            CAST(DT_REFER AS DATE)       AS data_referencia,
            CAST(VERSAO AS INTEGER)      AS versao,
            CAST(DT_RECEB AS DATE)       AS data_recebimento,
            CAST(ID_DOC AS INTEGER)      AS id_documento
        FROM read_csv('{PASTA}/*/*/*_cia_aberta_????.csv', sep=';', header=true, encoding='utf-8',
                      all_varchar=true, filename=true, union_by_name=true)
    """)
    print("Colunas da tabela documentos:")
    print(banco.sql("DESCRIBE documentos"))

    perguntar(banco, "1. Quantos documentos e quantas empresas por tipo e ano", """
        SELECT tipo, year(data_referencia) AS ano, COUNT(*) AS documentos,
               COUNT(DISTINCT cnpj) AS empresas
        FROM documentos
        GROUP BY tipo, ano
        ORDER BY tipo, ano
    """)

    perguntar(banco, "2. Reapresentações: quantos documentos têm mais de uma versão", """
        SELECT tipo, COUNT(*) AS documentos_reapresentados, MAX(versao) AS maior_versao
        FROM documentos
        WHERE versao > 1
        GROUP BY tipo
    """)

    perguntar(banco, "3. Quanto tempo depois do fim do período os números ficam públicos (1ª versão)", """
        SELECT tipo,
               median(data_recebimento - data_referencia) AS dias_mediana,
               quantile_cont(data_recebimento - data_referencia, 0.9) AS dias_90pct
        FROM documentos
        WHERE versao = 1
        GROUP BY tipo
    """)

    perguntar(banco, "4. Empresas que deixaram de entregar balanços (as que saíram da bolsa ou faliram)", """
        SELECT year(ultima_data) AS ultimo_ano_entregue, COUNT(*) AS empresas
        FROM (SELECT cnpj, MAX(data_referencia) AS ultima_data FROM documentos GROUP BY cnpj)
        GROUP BY ultimo_ano_entregue
        ORDER BY ultimo_ano_entregue
    """)

    perguntar(banco, "5. Um caso conhecido: os balanços anuais da Embraer, com versões e datas de entrega", """
        SELECT data_referencia, versao, data_recebimento
        FROM documentos
        WHERE tipo = 'DFP' AND empresa ILIKE '%EMBRAER%'
        ORDER BY data_referencia, versao
    """)

    perguntar(banco, "6. As reapresentações mais tardias: correções entregues muito depois do original", """
        SELECT empresa, tipo, data_referencia, versao, data_recebimento,
               data_recebimento - data_referencia AS dias_depois
        FROM documentos
        WHERE versao > 1
        ORDER BY dias_depois DESC
        LIMIT 10
    """)

    # Os arquivos de demonstrações: quais existem e se trazem uma versão ou várias.
    # Usa o penúltimo ano baixado, porque o DFP do ano corrente ainda está quase vazio.
    ultimo_dfp = sorted(glob.glob(f"{PASTA}/dfp/*"))[-2] if len(glob.glob(f"{PASTA}/dfp/*")) > 1 else None
    if ultimo_dfp:
        print(f"\n=== 7. Arquivos de demonstrações no DFP de {os.path.basename(ultimo_dfp)} ===")
        for caminho in sorted(glob.glob(f"{ultimo_dfp}/*.csv")):
            print(f"  {os.path.basename(caminho):45} {os.path.getsize(caminho) / 1e6:6.1f} MB")
        balanco = glob.glob(f"{ultimo_dfp}/*_BPA_con_*.csv")
        if balanco:
            perguntar(banco, "8. O balanço (ativo consolidado) traz só a versão mais recente de cada documento?", f"""
                SELECT COUNT(*) AS documentos, SUM(CASE WHEN versoes > 1 THEN 1 ELSE 0 END) AS com_varias_versoes
                FROM (SELECT CNPJ_CIA, DT_REFER, COUNT(DISTINCT VERSAO) AS versoes
                      FROM read_csv('{balanco[0]}', sep=';', header=true, encoding='utf-8', all_varchar=true)
                      GROUP BY CNPJ_CIA, DT_REFER)
            """)

    banco.close()
    print(f"\nBanco salvo em {BANCO}")


if __name__ == "__main__":
    main()