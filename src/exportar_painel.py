"""Fase 7: exporta os dados do painel para a página pública (docs/dados.js, publicada pelo GitHub Pages).

Usa as mesmas consultas do app Streamlit (consultas_painel.py), então a página mostra exatamente os mesmos
números. O banco tem vários GB e não pode ir para o GitHub; o arquivo exportado tem só o que a página mostra:
  - o backtest (curvas mês a mês, resumo, vantagem, efeitos, retorno por ano);
  - as carteiras valor, valor + qualidade e qualidade da data mais recente, com o motivo de cada ação;
  - a triagem da data mais recente (o universo do backtest, com os indicadores e as posições);
  - a ficha de cada empresa do universo: histórico mês a mês, dividendos por ano e passagens pelas carteiras.

Uso (depois do backtest; feche o painel Streamlit antes, se estiver aberto):
    python src/exportar_painel.py
Depois: git add docs/dados.js e publique (GitHub Pages servindo a pasta docs do ramo main).
"""
import json
import math
import os
from datetime import date, datetime

import pandas as pd

import consultas_painel as c

SAIDA = "docs/dados.js"


def valor_json(valor, casas):
    """Converte um valor do pandas em algo que o JSON aceita, com no máximo `casas` casas decimais."""
    if valor is None or valor is pd.NA or valor is pd.NaT or (isinstance(valor, float) and math.isnan(valor)):
        return None
    if isinstance(valor, (pd.Timestamp, datetime, date)):
        return pd.Timestamp(valor).strftime("%Y-%m-%d")
    if hasattr(valor, "item"):
        valor = valor.item()
    if isinstance(valor, float):
        return round(valor, casas)
    return valor


def registros(tabela, casas=2):
    """Tabela do pandas -> lista de dicionários prontos para JSON."""
    return [{coluna: valor_json(linha[coluna], casas) for coluna in tabela.columns}
            for _, linha in tabela.iterrows()]


def colunas(tabela, casas=2):
    """Tabela do pandas -> dicionário de listas (mais compacto para séries longas)."""
    return {coluna: [valor_json(v, casas) for v in tabela[coluna]] for coluna in tabela.columns}


def main():
    banco = c.conectar()
    ultima = c.datas(banco)[0]
    print(f"Data mais recente do backtest: {ultima}")

    print("1/4 Backtest...")
    backtest = {"resumo": registros(c.backtest_resumo(banco, "retorno")),
                "resumo_preco": registros(c.backtest_resumo(banco, "retorno_preco")),
                "vantagem": registros(c.backtest_vantagem(banco)),
                "efeitos": registros(c.backtest_efeitos(banco)),
                "anual": registros(c.backtest_anual(banco).reset_index(), 1),
                "curvas": {}}
    for medida in ["retorno", "retorno_preco"]:
        curvas = c.backtest_curvas(banco, medida)
        backtest["curvas"][medida] = {
            "datas": [pd.Timestamp(d).strftime("%Y-%m") for d in curvas.index],
            "series": {nome: [valor_json(v, 4) for v in curvas[nome]] for nome in curvas.columns}}

    print("2/4 Carteiras da data mais recente...")
    carteiras = {}
    for estrategia in ["valor", "valor + qualidade", "qualidade"]:
        carteiras[estrategia] = {"acoes": registros(c.carteira_atual(banco, estrategia)),
                                 "mudancas": registros(c.carteira_mudancas(banco, estrategia))}

    print("3/4 Triagem da data mais recente...")
    triagem = c.triagem(banco, ultima)
    triagem_json = registros(triagem)

    print(f"4/4 Ficha de {len(triagem)} empresas...")
    fichas = {}
    for numero, (cnpj, empresa) in enumerate(zip(triagem.cnpj, triagem.empresa), start=1):
        historico = c.ficha_historico(banco, cnpj).drop(columns=["alerta", "volume_dia_mi"])
        historico["data"] = [pd.Timestamp(d).strftime("%Y-%m") for d in historico.data]
        fichas[cnpj] = {"empresa": empresa,
                        "historico": colunas(historico, 2),
                        "dividendos": registros(c.ficha_dividendos(banco, cnpj), 3),
                        "carteiras": registros(c.ficha_carteiras(banco, cnpj))}
        if numero % 50 == 0:
            print(f"    {numero} empresas")
    banco.close()

    dados = {"gerado_em": date.today().isoformat(), "data_mais_recente": valor_json(ultima, 0),
             "fracao": c.FRACAO, "volume_minimo": c.VOLUME_MINIMO,
             "backtest": backtest, "carteiras": carteiras, "triagem": triagem_json, "fichas": fichas}
    os.makedirs(os.path.dirname(SAIDA), exist_ok=True)
    with open(SAIDA, "w", encoding="utf-8") as arquivo:
        arquivo.write("// Gerado por src/exportar_painel.py. Não edite à mão.\n")
        arquivo.write("window.DADOS = ")
        json.dump(dados, arquivo, ensure_ascii=False, separators=(",", ":"))
        arquivo.write(";\n")
    with open(os.path.join(os.path.dirname(SAIDA), ".nojekyll"), "w") as arquivo:
        arquivo.write("")
    tamanho = os.path.getsize(SAIDA) / 1e6
    print(f"\n{SAIDA} salvo: {tamanho:.1f} MB, {len(fichas)} fichas, triagem com {len(triagem_json)} empresas")
    print("Abra docs/index.html no navegador para conferir antes de publicar.")


if __name__ == "__main__":
    main()