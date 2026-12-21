"""Fase 5: exploração do formulário de referência (FRE), a fonte candidata para o número de ações de 2010 a 2019.

Antes de usar uma fonte nova, olhamos o que ela tem (como fizemos com as demonstrações e o FCA):
  1. quais arquivos vêm dentro do FRE, em quantos anos e com que tamanho;
  2. para o índice dos documentos e para as tabelas de capital social e de ações em tesouraria:
     as colunas, as linhas por ano e um exemplo real (a Embraer).

As tabelas lidas ficam guardadas no banco, ainda brutas (tudo como texto), com o nome fre_<tabela>_bruta,
para a próxima etapa montar o número de ações a partir delas.

Uso:
    python src/explorar_fre.py
"""
import glob
import os
import re
from collections import defaultdict

import duckdb

BANCO = "data/fundamentos.duckdb"
PASTA = "data/cvm/fre"
INTERESSANTES = ("capital_social", "tesouraria")   # pedaços do nome das tabelas que vamos examinar


def tipos_de_arquivo():
    """Agrupa os CSV por tipo (o nome sem o ano). Devolve {tipo: [caminhos]}."""
    tipos = defaultdict(list)
    for caminho in glob.glob(f"{PASTA}/*/*.csv"):
        tipo = re.sub(r"_\d{4}\.csv$", "", os.path.basename(caminho))
        tipos[tipo].append(caminho)
    return tipos


def nome_tabela(tipo):
    if tipo == "fre_cia_aberta":
        return "fre_documentos_bruta"
    return "fre_" + tipo.removeprefix("fre_cia_aberta_") + "_bruta"


def main():
    tipos = tipos_de_arquivo()
    if not tipos:
        raise SystemExit(f"Nenhum CSV em {PASTA}. Rode antes: python src/baixar_b3_fca.py")

    print("=== 1. Arquivos dentro do FRE ===")
    print(f"{'tipo de arquivo':<75} {'anos':>4} {'MB':>7}")
    for tipo in sorted(tipos):
        caminhos = tipos[tipo]
        anos = sorted(re.search(r"_(\d{4})\.csv$", c).group(1) for c in caminhos)
        megas = sum(os.path.getsize(c) for c in caminhos) / 1e6
        print(f"{tipo:<75} {len(anos):>4} {megas:7.1f}   ({anos[0]}-{anos[-1]})")

    banco = duckdb.connect(BANCO)
    embraer = banco.sql("SELECT any_value(cnpj) FROM balancos WHERE empresa ILIKE '%EMBRAER%'").fetchall()[0][0]
    escolhidos = [t for t in sorted(tipos) if t == "fre_cia_aberta" or any(p in t for p in INTERESSANTES)]

    for numero, tipo in enumerate(escolhidos, start=2):
        tabela = nome_tabela(tipo)
        banco.execute(f"""
            CREATE OR REPLACE TABLE {tabela} AS
            SELECT * FROM read_csv('{PASTA}/*/{tipo}_[0-9][0-9][0-9][0-9].csv', sep=';', header=true,
                                   all_varchar=true, union_by_name=true, filename=true,
                                   quote='', escape='', null_padding=true)
        """)
        colunas = [linha[0] for linha in banco.sql(f"DESCRIBE {tabela}").fetchall()]
        print(f"\n=== {numero}. {tipo}  ->  tabela {tabela} ===")
        print("Colunas:", ", ".join(c for c in colunas if c != "filename"))

        print("Linhas por ano do arquivo:")
        banco.sql(f"""
            SELECT regexp_extract(filename, '_(\\d{{4}})\\.csv$', 1) AS ano, COUNT(*) AS linhas
            FROM {tabela} GROUP BY ano ORDER BY ano
        """).show(max_rows=30)

        coluna_cnpj = next((c for c in colunas if "cnpj" in c.lower()), None)
        if coluna_cnpj and embraer:
            print(f"Exemplo: Embraer ({coluna_cnpj} = {embraer}), até 15 linhas:")
            mostrar = ", ".join(f'"{c}"' for c in colunas if c != "filename" and c != coluna_cnpj)
            banco.sql(f"""
                SELECT regexp_extract(filename, '_(\\d{{4}})\\.csv$', 1) AS ano, {mostrar}
                FROM {tabela} WHERE "{coluna_cnpj}" = '{embraer}'
                ORDER BY ano LIMIT 15
            """).show(max_width=250, max_col_width=40)

    banco.close()
    print(f"\nTabelas brutas do FRE salvas em {BANCO}: " + ", ".join(nome_tabela(t) for t in escolhidos))


if __name__ == "__main__":
    main()