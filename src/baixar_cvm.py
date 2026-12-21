"""Fase 1, etapa 1: baixa os balanços oficiais de todas as companhias abertas, direto da CVM.

Dois tipos de documento, um arquivo compactado (zip) por ano, desde 2010:
  - DFP: demonstrações financeiras padronizadas (balanço ANUAL);
  - ITR: informações trimestrais (balanços do 1º, 2º e 3º trimestres).

Cada zip tem vários CSV: um índice dos documentos entregues (com a data em que a CVM recebeu cada um)
e um arquivo para cada demonstração (balanço patrimonial, DRE, fluxo de caixa...).

A CVM atualiza os arquivos dos anos recentes toda semana (entram as reapresentações). Por isso o script
baixa de novo os 2 últimos anos a cada execução; os anos antigos só são baixados se ainda não existirem.
Cada download fica registrado em data/cvm/registro_downloads.json, com a data e a hora: saber QUANDO
os dados foram obtidos faz parte de um banco "point-in-time".

Por fim, padroniza o texto de todos os CSV para UTF-8. A CVM grava a maioria no padrão do Windows
(cp1252, que tem caracteres como o travessão "–"), e o leitor do banco de dados exige um padrão único.
Arquivos já em UTF-8 ficam como estão; os zips originais continuam guardados sem alteração.

Grava: data/cvm/zips/*.zip e os CSV extraídos (em UTF-8) em data/cvm/dfp/<ano>/ e data/cvm/itr/<ano>/.

Uso:
    python src/baixar_cvm.py
"""
import glob
import json
import os
import time
import urllib.error
import urllib.request
import zipfile
from datetime import date, datetime

ANO_INICIAL = 2010
ANOS_PARA_ATUALIZAR = 2      # os últimos anos são sempre baixados de novo
TIPOS = ["dfp", "itr"]
ENDERECO = "https://dados.cvm.gov.br/dados/CIA_ABERTA/DOC/{TIPO}/DADOS/{tipo}_cia_aberta_{ano}.zip"
PASTA = "data/cvm"
TENTATIVAS = 3
# Alguns servidores (como o da B3) recusam downloads que não se identificam como um navegador (erro 403).
CABECALHOS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                            "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"}


def baixar(url, destino):
    """Baixa o arquivo para destino (via um arquivo temporário). Devolve o tamanho em MB ou None se não existir."""
    temporario = destino + ".parcial"
    for tentativa in range(1, TENTATIVAS + 1):
        try:
            pedido = urllib.request.Request(url, headers=CABECALHOS)
            with urllib.request.urlopen(pedido, timeout=120) as resposta, open(temporario, "wb") as arquivo:
                while bloco := resposta.read(1024 * 1024):
                    arquivo.write(bloco)
            os.replace(temporario, destino)
            return os.path.getsize(destino) / 1e6
        except urllib.error.HTTPError as erro:
            if erro.code == 404:
                return None
            motivo = f"HTTP {erro.code}"
        except (urllib.error.URLError, TimeoutError, ConnectionError) as erro:
            motivo = str(erro)
        print(f"    falhou ({motivo}); tentativa {tentativa} de {TENTATIVAS}")
        time.sleep(5 * tentativa)
    raise SystemExit(f"Não consegui baixar {url}. Confira a internet e rode de novo.")


def padronizar_utf8(pasta):
    """Regrava em UTF-8 todo CSV que ainda não estiver em UTF-8. Devolve quantos arquivos foram convertidos."""
    convertidos = 0
    for caminho in glob.glob(f"{pasta}/*/*/*.csv"):
        with open(caminho, "rb") as arquivo:
            conteudo = arquivo.read()
        try:
            conteudo.decode("utf-8")
            continue                                   # já está em UTF-8
        except UnicodeDecodeError:
            texto = conteudo.decode("cp1252", errors="replace")
        with open(caminho + ".tmp", "w", encoding="utf-8", newline="") as arquivo:
            arquivo.write(texto)
        os.replace(caminho + ".tmp", caminho)
        convertidos += 1
    return convertidos


def main():
    ano_atual = date.today().year
    os.makedirs(f"{PASTA}/zips", exist_ok=True)
    caminho_registro = f"{PASTA}/registro_downloads.json"
    registro = json.load(open(caminho_registro, encoding="utf-8")) if os.path.exists(caminho_registro) else {}

    for tipo in TIPOS:
        print(f"\n{tipo.upper()}")
        for ano in range(ANO_INICIAL, ano_atual + 1):
            nome = f"{tipo}_cia_aberta_{ano}.zip"
            zip_local = f"{PASTA}/zips/{nome}"
            recente = ano > ano_atual - ANOS_PARA_ATUALIZAR
            if os.path.exists(zip_local) and not recente:
                print(f"  {ano}: já baixado")
                continue
            tamanho = baixar(ENDERECO.format(TIPO=tipo.upper(), tipo=tipo, ano=ano), zip_local)
            if tamanho is None:
                print(f"  {ano}: a CVM ainda não publicou")
                continue
            pasta_ano = f"{PASTA}/{tipo}/{ano}"
            os.makedirs(pasta_ano, exist_ok=True)
            with zipfile.ZipFile(zip_local) as pacote:
                pacote.extractall(pasta_ano)
                quantos = len(pacote.namelist())
            registro[nome] = datetime.now().strftime("%Y-%m-%d %H:%M")
            print(f"  {ano}: {tamanho:5.1f} MB, {quantos} arquivos CSV")

    print("\nPadronizando o texto dos CSV para UTF-8 (só na primeira vez demora alguns minutos)...")
    print(f"  arquivos convertidos: {padronizar_utf8(PASTA)}")

    with open(caminho_registro, "w", encoding="utf-8") as arquivo:
        json.dump(registro, arquivo, indent=2, sort_keys=True)
    total = sum(os.path.getsize(f"{PASTA}/zips/{n}") for n in os.listdir(f"{PASTA}/zips") if n.endswith(".zip"))
    print(f"\nPronto: {total / 1e6:.0f} MB em zips. Registro dos downloads: {caminho_registro}")


if __name__ == "__main__":
    main()