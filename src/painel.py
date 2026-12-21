"""Fase 7: painel do analista (app local com Streamlit).

Lê o banco direto e responde, para qualquer data desde 2013, só com o que estava público naquele dia:
  - Ficha da empresa: indicadores na data, histórico mês a mês, dividendos pagos e passagens pelas carteiras;
  - Triagem: o universo da data, com filtros e as posições nos rankings de valor e de qualidade;
  - Backtest: as curvas das carteiras contra BOVA11 e Selic, o resumo, a vantagem e os anos;
  - Carteira atual: as carteiras valor e valor + qualidade mais recentes, com o motivo de cada ação.

Uso (com o ambiente virtual ativado):
    pip install streamlit
    streamlit run src/painel.py
O navegador abre em http://localhost:8501. Feche o painel (Ctrl+C no terminal) antes de rodar um script que
grava no banco, como o backtest: o DuckDB não deixa gravar enquanto outro programa está com o arquivo aberto.
"""
import altair as alt
import pandas as pd
import streamlit as st

import consultas_painel as c

st.set_page_config(page_title="Fundamentos B3: painel do analista", layout="wide")

PERCENTUAL = "%.1f%%"
ORDEM_CARTEIRAS = ["valor", "valor + qualidade", "qualidade", "universo (peso igual)",
                   "universo (peso por valor de mercado)", "BOVA11", "Selic"]


@st.cache_resource
def conexao():
    return c.conectar()


@st.cache_data(show_spinner="Consultando o banco...")
def consulta(nome, *argumentos):
    """Roda uma função de consultas_painel com um cursor próprio (o Streamlit usa várias threads)."""
    return getattr(c, nome)(conexao().cursor(), *argumentos)


def numero(valor, casas=1, sufixo=""):
    if valor is None or pd.isna(valor):
        return "—"
    texto = f"{valor:,.{casas}f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return texto + sufixo


def data_br(valor):
    return "—" if valor is None or pd.isna(valor) else pd.Timestamp(valor).strftime("%d/%m/%Y")


# ---------- barra lateral ----------

st.sidebar.title("Fundamentos B3")
st.sidebar.caption("Painel do analista. Projeto de estudo: nada aqui é recomendação de investimento.")
datas = consulta("datas")
data = st.sidebar.selectbox("Data da consulta", datas, format_func=data_br,
                            help="Último pregão de cada mês. Tudo é calculado só com o que estava público nesse dia.")
regra = st.sidebar.radio("Versão dos balanços", ["normal", "conservadora"],
                         format_func=lambda r: {"normal": "normal (vale a 1ª versão)",
                                                "conservadora": "conservadora (só depois da última versão)"}[r])
st.sidebar.markdown("""
**Regras do projeto**
1. Só fonte oficial vira número (CVM, B3, Banco Central).
2. Nada de olhar o futuro.
3. O código confere os dados.
""")

aba_ficha, aba_triagem, aba_backtest, aba_carteira = st.tabs(
    ["Ficha da empresa", "Triagem", "Backtest", "Carteira atual"])

# ---------- ficha da empresa ----------

with aba_ficha:
    lista = consulta("empresas")
    nomes = dict(zip(lista.cnpj, lista.empresa))
    padrao = next((i for i, nome in enumerate(lista.empresa) if "EMBRAER" in nome.upper()), 0)
    cnpj = st.selectbox("Empresa", lista.cnpj, index=padrao, format_func=lambda x: f"{nomes[x]} ({x})")

    agora = consulta("ficha_na_data", cnpj, data, regra)
    st.subheader(f"{nomes[cnpj]} em {data_br(data)}")
    if agora.empty:
        st.info("Sem indicadores nesta data: a empresa não negociou nos 10 dias anteriores, ainda não tinha "
                "balanço público ou não tinha número de ações confiável (ex.: logo depois do IPO).")
    else:
        linha = agora.iloc[0]
        colunas = st.columns(6)
        colunas[0].metric("Valor de mercado", numero(linha.valor_mercado / 1e9, 1, " bi"))
        colunas[1].metric("P/L", numero(linha.pl))
        colunas[2].metric("P/VP", numero(linha.pvp, 2))
        colunas[3].metric("EV/EBIT", numero(linha.ev_ebit))
        colunas[4].metric("ROE", numero(100 * linha.roe if linha.roe is not None else None, 1, "%"))
        colunas[5].metric("Volume por dia", numero(linha.volume_medio_diario / 1e6, 1, " mi"))
        if linha.alerta:
            st.warning(f"Alerta: {linha.alerta}. Essa linha fica fora do backtest.")
        st.caption(
            f"Último balanço conhecido: {linha.tipo_balanco} de {data_br(linha.data_balanco)}, divulgado em "
            f"{data_br(linha.divulgado_em)}. Números de 12 meses até {data_br(linha.ultimo_trimestre)}. "
            f"Ações: {linha.fonte_acoes} de {data_br(linha.data_contagem)}"
            + (", ajustadas por desdobramento ou grupamento" if (linha.fator_eventos_on or 1) != 1 else "") + ".")
        with st.expander("Todos os números da data"):
            st.dataframe(agora.T.rename(columns={agora.index[0]: "valor"}).astype(str), width="stretch")

    historico = consulta("ficha_historico", cnpj)
    if not historico.empty:
        st.markdown("**Histórico mês a mês** (cada ponto usa só o que se sabia naquele dia)")
        indicador = st.radio("Indicador", ["valor_mercado_bi", "pl", "pvp", "ev_ebit", "roe_pct"], horizontal=True,
                             format_func=lambda x: {"valor_mercado_bi": "Valor de mercado (R$ bi)", "pl": "P/L",
                                                    "pvp": "P/VP", "ev_ebit": "EV/EBIT", "roe_pct": "ROE (%)"}[x])
        serie = historico.assign(data=pd.to_datetime(historico.data))[["data", indicador]].dropna()
        linha_historico = alt.Chart(serie).mark_line().encode(
            x=alt.X("data:T", title=None, axis=alt.Axis(format="%Y", tickCount="year")),
            y=alt.Y(f"{indicador}:Q", title=None),
            tooltip=[alt.Tooltip("data:T", title="data", format="%d/%m/%Y"),
                     alt.Tooltip(f"{indicador}:Q", title="valor", format=",.2f")])
        st.altair_chart(linha_historico.properties(height=280), width="stretch")

    esquerda, direita = st.columns(2)
    with esquerda:
        st.markdown("**Dividendos e JCP pagos** (demonstração dos fluxos de caixa)")
        dividendos = consulta("ficha_dividendos", cnpj)
        st.dataframe(dividendos, hide_index=True, width="stretch", column_config={
            "ano": st.column_config.NumberColumn(format="%d"),
            "trimestres": st.column_config.NumberColumn("trimestres com dado"),
            "pago_bi": st.column_config.NumberColumn("pago (R$ bi)", format="%.2f"),
            "valor_mercado_inicio_bi": st.column_config.NumberColumn("valor no começo do ano (R$ bi)", format="%.1f"),
            "rendimento_pct": st.column_config.NumberColumn("rendimento", format=PERCENTUAL)})
    with direita:
        st.markdown("**Passagens pelas carteiras do backtest** (versão honesta)")
        passagens = consulta("ficha_carteiras", cnpj)
        if passagens.empty:
            st.write("Nunca entrou nas carteiras valor, qualidade ou valor + qualidade.")
        else:
            st.dataframe(passagens, hide_index=True, width="stretch")

# ---------- triagem ----------

with aba_triagem:
    st.subheader(f"Triagem em {data_br(data)}")
    filtros = st.columns(3)
    volume = filtros[0].number_input("Volume médio mínimo (R$ milhões por dia)", min_value=0.0, value=1.0, step=0.5)
    financeiras = filtros[1].checkbox("Incluir bancos e financeiras", value=True)
    ordem = filtros[2].selectbox("Ordenar por", ["posicao_combinada", "posicao_valor", "posicao_qualidade",
                                                 "valor_mercado_bi", "pl", "pvp"],
                                 format_func=lambda x: {"posicao_combinada": "valor + qualidade",
                                                        "posicao_valor": "valor (menor EV/EBIT)",
                                                        "posicao_qualidade": "qualidade (maior ROE)",
                                                        "valor_mercado_bi": "valor de mercado", "pl": "P/L",
                                                        "pvp": "P/VP"}[x])
    tabela = consulta("triagem", data, regra, volume * 1e6, financeiras)
    tabela = tabela.sort_values(ordem, ascending=ordem != "valor_mercado_bi", na_position="last")
    cortes = {nome: int(-(-tabela[coluna].notna().sum() * c.FRACAO // 1)) for nome, coluna in
              [("valor", "posicao_valor"), ("qualidade", "posicao_qualidade"),
               ("valor + qualidade", "posicao_combinada")]}
    tabela.insert(2, "entraria_em", [
        ", ".join(nome for nome, coluna in [("valor", "posicao_valor"), ("valor + qualidade", "posicao_combinada"),
                                            ("qualidade", "posicao_qualidade")]
                  if pd.notna(linha[coluna]) and linha[coluna] <= cortes[nome])
        for _, linha in tabela.iterrows()])
    st.caption(f"{len(tabela)} empresas no universo (sem alerta e com o volume mínimo). Cada carteira fica com o "
               f"melhor quinto de quem tem o indicador: as {cortes['valor']} primeiras em valor (EV/EBIT positivo), "
               f"as {cortes['qualidade']} primeiras em qualidade (ROE) e as {cortes['valor + qualidade']} primeiras "
               f"em valor + qualidade. Posição 1 = mais barata (EV/EBIT) ou mais rentável (ROE). A coluna "
               f"\"entraria em\" diz em quais carteiras a empresa estaria com estes filtros.")
    st.dataframe(tabela.drop(columns=["cnpj"]), hide_index=True, width="stretch", height=560,
                 column_config={
                     "valor_mercado_bi": st.column_config.NumberColumn("valor de mercado (R$ bi)", format="%.1f"),
                     "volume_dia_mi": st.column_config.NumberColumn("volume/dia (R$ mi)", format="%.1f"),
                     "pl": st.column_config.NumberColumn("P/L", format="%.1f"),
                     "pvp": st.column_config.NumberColumn("P/VP", format="%.2f"),
                     "ev_ebit": st.column_config.NumberColumn("EV/EBIT", format="%.1f"),
                     "roe_pct": st.column_config.NumberColumn("ROE", format=PERCENTUAL),
                     "margem_ebit_pct": st.column_config.NumberColumn("margem EBIT", format=PERCENTUAL),
                     "margem_liquida_pct": st.column_config.NumberColumn("margem líquida", format=PERCENTUAL),
                     "divida_liquida_pl": st.column_config.NumberColumn("dív. líq./PL", format="%.2f"),
                     "posicao_valor": st.column_config.NumberColumn("posição valor"),
                     "posicao_qualidade": st.column_config.NumberColumn("posição qualidade"),
                     "posicao_combinada": st.column_config.NumberColumn("posição valor + qualidade"),
                     "entraria_em": st.column_config.TextColumn("entraria em"),
                     "balanco_divulgado_em": st.column_config.DateColumn("balanço divulgado em", format="DD/MM/YYYY"),
                     "data_balanco": st.column_config.DateColumn("data do balanço", format="DD/MM/YYYY")})
    st.download_button("Baixar a triagem em CSV", tabela.to_csv(index=False, sep=";", decimal=","),
                       file_name=f"triagem_{data}.csv", mime="text/csv")

# ---------- backtest ----------

with aba_backtest:
    st.subheader("Backtest 2013–2026 (versão honesta: regra normal, sem viés de sobrevivência, depois dos custos)")
    medida = st.radio("Retorno", ["retorno", "retorno_preco"], horizontal=True,
                      format_func=lambda x: {"retorno": "com dividendos", "retorno_preco": "só preço"}[x])
    curvas = consulta("backtest_curvas", medida).reset_index().melt("data", var_name="carteira", value_name="reais")
    curvas["data"] = pd.to_datetime(curvas.data)
    curvas = curvas.dropna()
    grafico = alt.Chart(curvas).mark_line().encode(
        x=alt.X("data:T", title=None, axis=alt.Axis(format="%Y", tickCount="year")),
        y=alt.Y("reais:Q", title="R$ 1 investido em jan/2013",
                scale=alt.Scale(type="log", domain=[curvas.reais.min() * 0.95, curvas.reais.max() * 1.05])),
        color=alt.Color("carteira:N", title=None, sort=ORDEM_CARTEIRAS,
                        legend=alt.Legend(orient="bottom", labelLimit=400, columns=4)),
        tooltip=["carteira", alt.Tooltip("data:T", format="%m/%Y"), alt.Tooltip("reais:Q", format=".2f")])
    st.altair_chart(grafico.properties(height=380), width="stretch")
    st.caption("Escala logarítmica: a mesma inclinação é o mesmo retorno percentual. "
               "BOVA11 sempre com dividendos (o fundo os reinveste).")

    st.markdown("**Resumo**")
    st.dataframe(consulta("backtest_resumo", medida), hide_index=True, width="stretch", column_config={
        "retorno_ao_ano_pct": st.column_config.NumberColumn("retorno ao ano", format=PERCENTUAL),
        "volatilidade_pct": st.column_config.NumberColumn("volatilidade", format=PERCENTUAL),
        "maior_queda_pct": st.column_config.NumberColumn("maior queda", format=PERCENTUAL),
        "retorno_total_pct": st.column_config.NumberColumn("retorno no período", format="%.0f%%"),
        "giro_medio_pct": st.column_config.NumberColumn("giro mensal", format="%.0f%%"),
        "acoes_media": st.column_config.NumberColumn("ações (média)", format="%.0f")})

    esquerda, direita = st.columns(2)
    with esquerda:
        st.markdown("**A vantagem sobre o universo com peso igual é real ou sorte?** (com dividendos)")
        st.dataframe(consulta("backtest_vantagem"), hide_index=True, width="stretch", column_config={
            "vantagem_ao_ano_pct": st.column_config.NumberColumn("vantagem ao ano", format="%.1f p.p."),
            "estatistica_t": st.column_config.NumberColumn("estatística t", format="%.2f"),
            "pct_meses_ganhando": st.column_config.NumberColumn("meses ganhando", format="%.0f%%"),
            "anos_ganhando": st.column_config.TextColumn("anos ganhando")})
        st.caption("Estatística t acima de 2: é difícil que a vantagem seja só sorte.")
    with direita:
        st.markdown("**Os dois efeitos** (pontos de retorno ao ano)")
        st.dataframe(consulta("backtest_efeitos"), hide_index=True, width="stretch", column_config={
            "honesta": st.column_config.NumberColumn("versão honesta", format=PERCENTUAL),
            "efeito_vies": st.column_config.NumberColumn("viés de sobrevivência", format="%+.1f"),
            "efeito_correcoes": st.column_config.NumberColumn("correções tardias", format="%+.1f")})
        st.caption("Viés: universo só com as empresas vivas hoje − versão honesta. "
                   "Correções: regra normal − regra conservadora.")

    st.markdown("**Retorno em cada ano, % (com dividendos)**")
    anual = consulta("backtest_anual")
    anual = anual[[coluna for coluna in ORDEM_CARTEIRAS if coluna in anual.columns]]
    st.dataframe(anual, width="stretch", height=35 * (len(anual) + 1) + 3,
                 column_config={coluna: st.column_config.NumberColumn(format="%.1f") for coluna in anual.columns}
                 | {"ano": st.column_config.NumberColumn(format="%d")})

# ---------- carteira atual ----------

with aba_carteira:
    estrategia = st.radio("Carteira", ["valor", "valor + qualidade", "qualidade"], horizontal=True)
    carteira = consulta("carteira_atual", estrategia)
    if carteira.empty:
        st.info("Sem carteira: rode o backtest antes (python src/backtest.py).")
    else:
        universo = int(carteira.universo.iloc[0])
        st.subheader(f"Carteira {estrategia} formada em {data_br(carteira.data.iloc[0])}: "
                     f"{len(carteira)} ações, peso igual")
        motivo = {"valor": "as de menor EV/EBIT positivo",
                  "valor + qualidade": "as de menor soma das posições em EV/EBIT e em ROE",
                  "qualidade": "as de maior ROE"}[estrategia]
        st.caption(f"Motivo: entre as {universo} empresas do universo da data, entram {motivo} (o melhor quinto). "
                   f"A posição 1 é a mais barata (EV/EBIT) ou a mais rentável (ROE). Data fixa: a última do "
                   f"backtest, independente da data escolhida ao lado.")
        st.caption("ROE negativo na carteira valor é sinal de alerta: a empresa está barata porque dá prejuízo. "
                   "É o que a carteira valor + qualidade tenta evitar.")
        st.dataframe(carteira.drop(columns=["data", "universo", "peso_pct"]), hide_index=True,
                     width="stretch", height=35 * (len(carteira) + 1) + 3, column_config={
                         "valor_mercado_bi": st.column_config.NumberColumn("valor de mercado (R$ bi)", format="%.1f"),
                         "ev_ebit": st.column_config.NumberColumn("EV/EBIT", format="%.1f"),
                         "roe_pct": st.column_config.NumberColumn("ROE", format=PERCENTUAL),
                         "pl": st.column_config.NumberColumn("P/L", format="%.1f"),
                         "pvp": st.column_config.NumberColumn("P/VP", format="%.2f"),
                         "posicao_valor": st.column_config.NumberColumn(f"posição valor (de {universo})"),
                         "posicao_qualidade": st.column_config.NumberColumn(f"posição qualidade (de {universo})"),
                         "volume_dia_mi": st.column_config.NumberColumn("volume/dia (R$ mi)", format="%.1f")})
        mudancas = consulta("carteira_mudancas", estrategia)
        st.markdown("**O que mudou em relação ao mês anterior**")
        if mudancas.empty:
            st.write("Nada: a carteira é a mesma do mês anterior.")
        else:
            st.dataframe(mudancas, hide_index=True, width="stretch")
    st.warning("Resultado passado não garante resultado futuro. A carteira é a saída de uma regra testada no "
               "passado, não uma recomendação: o analista decide.")