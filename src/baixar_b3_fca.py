"""Fase 5, etapa 1: baixa os preços oficiais da B3, o cadastro das ações de cada empresa e o formulário
de referência (CVM).

Três fontes oficiais:
  - B3, cotações históricas (COTAHIST): um arquivo de texto por ano, com todos os negócios de cada dia
    (preço de fechamento, volume, quantidade de negócios) de todos os papéis da bolsa, desde 2010;
  - CVM, formulário cadastral (FCA): entre outras informações, os valores mobiliários de cada empresa,
    com os códigos de negociação (EMBJ3, PETR4...). É a ponte entre o CNPJ da CVM e o código da B3;
  - CVM, formulário de referência (FRE): entre outras informações, o capital social de cada empresa.
    É a fonte candidata para o número de ações de 2010 a 2019, anos em que a tabela composicao_capital
    das demonstrações (DFP/ITR) não existe.

Como no download da CVM, os anos recentes são baixados de novo a cada execução, os antigos só se ainda
não existirem, e o texto é padronizado em UTF-8. Cada download fica em data/cvm/registro_downloads.json.

Grava: data/b3/zips/COTAHIST_A<ano>.ZIP e o texto extraído em data/b3/COTAHIST_A<ano>.TXT;
       data/cvm/zips/fca_cia_aberta_<ano>.zip e os CSV extraídos em data/cvm/fca/<ano>/;
       data/cvm/zips/fre_cia_aberta_<ano>.zip e os CSV extraídos em data/cvm/fre/<ano>/.

Uso:
    python src/baixar_b3_fca.py
"""
import glob
import json
import os
import zipfile
from datetime import date, datetime

from baixar_cvm import ANO_INICIAL, ANOS_PARA_ATUALIZAR, baixar, padronizar_utf8

PASTA_B3 = "data/b3"
PASTA_CVM = "data/cvm"
ENDERECO_B3 = "https://bvmf.bmfbovespa.com.br/InstDados/SerHist/COTAHIST_A{ano}.ZIP"
ENDERECO_FCA = "https://dados.cvm.gov.br/dados/CIA_ABERTA/DOC/FCA/DADOS/fca_cia_aberta_{ano}.zip"
ENDERECO_FRE = "https://dados.cvm.gov.br/dados/CIA_ABERTA/DOC/FRE/DADOS/fre_cia_aberta_{ano}.zip"


def padronizar_txt_utf8(pasta):
    """Regrava em UTF-8 os arquivos de cotações que ainda não estiverem em UTF-8."""
    convertidos = 0
    for caminho in glob.glob(f"{pasta}/COTAHIST_A*.TXT"):
        with open(caminho, "rb") as arquivo:
            conteudo = arquivo.read()
        try:
            conteudo.decode("utf-8")
            continue
        except UnicodeDecodeError:
            texto = conteudo.decode("cp1252", errors="replace")
        with open(caminho + ".tmp", "w", encoding="utf-8", newline="") as arquivo:
            arquivo.write(texto)
        os.replace(caminho + ".tmp", caminho)
        convertidos += 1
    return convertidos


def baixar_ano(endereco, zip_local, pasta_destino, ano, registro):
    """Baixa e extrai um ano, se for recente ou ainda não existir. Devolve a mensagem para o terminal."""
    recente = ano > date.today().year - ANOS_PARA_ATUALIZAR
    if os.path.exists(zip_local) and not recente:
        return "já baixado"
    tamanho = baixar(endereco, zip_local)
    if tamanho is None:
        return "não publicado"
    os.makedirs(pasta_destino, exist_ok=True)
    with zipfile.ZipFile(zip_local) as pacote:
        pacote.extractall(pasta_destino)
        quantos = len(pacote.namelist())
    registro[os.path.basename(zip_local)] = datetime.now().strftime("%Y-%m-%d %H:%M")
    return f"{tamanho:5.1f} MB, {quantos} arquivo(s)"


def main():
    os.makedirs(f"{PASTA_B3}/zips", exist_ok=True)
    os.makedirs(f"{PASTA_CVM}/zips", exist_ok=True)
    caminho_registro = f"{PASTA_CVM}/registro_downloads.json"
    registro = json.load(open(caminho_registro, encoding="utf-8")) if os.path.exists(caminho_registro) else {}
    anos = range(ANO_INICIAL, date.today().year + 1)

    print("Cotações da B3 (COTAHIST)")
    for ano in anos:
        mensagem = baixar_ano(ENDERECO_B3.format(ano=ano), f"{PASTA_B3}/zips/COTAHIST_A{ano}.ZIP",
                              PASTA_B3, ano, registro)
        print(f"  {ano}: {mensagem}")

    print("\nFormulário cadastral da CVM (FCA)")
    for ano in anos:
        mensagem = baixar_ano(ENDERECO_FCA.format(ano=ano), f"{PASTA_CVM}/zips/fca_cia_aberta_{ano}.zip",
                              f"{PASTA_CVM}/fca/{ano}", ano, registro)
        print(f"  {ano}: {mensagem}")

    print("\nFormulário de referência da CVM (FRE)")
    for ano in anos:
        mensagem = baixar_ano(ENDERECO_FRE.format(ano=ano), f"{PASTA_CVM}/zips/fre_cia_aberta_{ano}.zip",
                              f"{PASTA_CVM}/fre/{ano}", ano, registro)
        print(f"  {ano}: {mensagem}")

    print("\nPadronizando o texto para UTF-8 (só na primeira vez demora)...")
    print(f"  cotações convertidas: {padronizar_txt_utf8(PASTA_B3)}")
    print(f"  CSV da CVM convertidos: {padronizar_utf8(PASTA_CVM)}")

    with open(caminho_registro, "w", encoding="utf-8") as arquivo:
        json.dump(registro, arquivo, indent=2, sort_keys=True)
    print(f"\nPronto. Registro dos downloads: {caminho_registro}")


if __name__ == "__main__":
    main()