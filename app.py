from datetime import date, time
import streamlit as st
import pandas as pd

from conexao_sheets import PlanilhaFinanceiraRepo, parse_brl_float
from modulo_casa_dividas import ModuloCasaDividas
from modulo_arthur_metas import ModuloArthurMetas
from modulo_atelie_admin import ModuloAtelieAdmin, calcular_jornada_diaria

# ==============================================================================
# CONFIGURAÇÃO DA PÁGINA E RESPONSIVIDADE MOBILE (CELULAR + COMPUTADOR)
# ==============================================================================
st.set_page_config(
    page_title="Ateliê & Casa",
    page_icon="🧵",
    layout="wide",
    initial_sidebar_state="collapsed",
)

st.markdown(
    """
    <style>
    /* Ajustes gerais e aproveitamento de tela no celular */
    .block-container {
        padding-top: 1.1rem !important;
        padding-bottom: 3rem !important;
        padding-left: 0.9rem !important;
        padding-right: 0.9rem !important;
        max-width: 1100px;
    }

    /* Evita zoom automático no iPhone/Android ao tocar em campos (font-size >= 16px) */
    input, textarea, select, [data-baseweb="select"] > div {
        font-size: 16px !important;
        min-height: 44px !important;
    }

    /* Botões maiores e confortáveis para toque com o polegar */
    .stButton > button, .stFormSubmitButton > button {
        min-height: 48px !important;
        font-size: 16px !important;
        font-weight: 600 !important;
        border-radius: 10px !important;
    }

    /* Menu superior estilo pílulas touch-friendly */
    div[role="radiogroup"] {
        display: flex;
        flex-wrap: wrap;
        gap: 6px;
        margin-bottom: 0.5rem;
    }
    div[role="radiogroup"] > label {
        background-color: rgba(128, 128, 128, 0.12);
        padding: 8px 12px !important;
        border-radius: 20px !important;
        border: 1px solid rgba(128, 128, 128, 0.25);
        cursor: pointer;
        margin-right: 0 !important;
    }
    div[role="radiogroup"] > label:has(input:checked) {
        background-color: #1f6feb !important;
        color: white !important;
        border-color: #1f6feb !important;
    }

    /* Em telas de celular: organiza blocos de métricas em grade 2x2 */
    @media (max-width: 768px) {
        [data-testid="stHorizontalBlock"] {
            flex-wrap: wrap !important;
            gap: 0.5rem !important;
        }
        [data-testid="stHorizontalBlock"] > [data-testid="column"] {
            flex: 1 1 46% !important;
            min-width: 46% !important;
        }
        [data-testid="stMetricValue"] {
            font-size: 1.25rem !important;
        }
        h1 {
            font-size: 1.55rem !important;
        }
        h2 {
            font-size: 1.25rem !important;
        }
    }
    </style>
    """,
    unsafe_allow_html=True,
)

SPREADSHEET_ID_PADRAO = "13q_Je6eANIiPB0zlR4UhLmH0SpO4QVTCv_W9pktnI30"
SENHA_ADMIN_PADRAO = "180915"


def obter_segredo(chave: str, padrao=None):
    """Lê st.secrets com segurança tanto localmente quanto no Streamlit Cloud."""
    try:
        if chave in st.secrets:
            return st.secrets[chave]
    except Exception:
        pass
    return padrao


@st.cache_resource
def conectar_sistema():
    sheet_id = obter_segredo("SPREADSHEET_ID", SPREADSHEET_ID_PADRAO)
    creds_dict = obter_segredo("gcp_service_account", None)
    if creds_dict:
        repo = PlanilhaFinanceiraRepo(sheet_id, credentials_dict=dict(creds_dict))
    else:
        repo = PlanilhaFinanceiraRepo(sheet_id, credentials_path="credentials.json")

    return (
        repo,
        ModuloCasaDividas(repo),
        ModuloArthurMetas(repo),
        ModuloAtelieAdmin(repo),
    )


try:
    repo, mod_casa, mod_arthur, mod_atelie = conectar_sistema()
except Exception as erro:
    st.error(f"Erro ao conectar com a planilha do Google Sheets: {erro}")
    st.info("Verifique os Secrets no Streamlit Cloud ou o arquivo 'credentials.json'.")
    st.stop()


def formatar_brl(valor: float) -> str:
    return f"R$ {valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def listar_meses_disponiveis(*dfs) -> list:
    base = ["2027-01", "2027-02", "2027-03", "2026-12"]
    for df in dfs:
        if df is not None and not df.empty and "Mes_Ref" in df.columns:
            for m in sorted(df["Mes_Ref"].dropna().unique().tolist(), reverse=True):
                m_str = str(m).strip()
                if m_str and m_str not in base:
                    base.insert(0, m_str)
    return base


# ==============================================================================
# CABEÇALHO E NAVEGAÇÃO SUPERIOR (FUNCIONA DIRETO NO CELULAR SEM ABRIR MENU)
# ==============================================================================
if "admin_autenticado" not in st.session_state:
    st.session_state.admin_autenticado = False

col_titulo, col_refresh = st.columns([4, 1])
with col_titulo:
    st.title("🧵 Ateliê & Casa")
with col_refresh:
    if st.button("🔄 Atualizar", use_container_width=True):
        st.rerun()

paginas_publicas = [
    "🏠 Casa",
    "💳 Dívidas",
    "👶 Arthur",
    "🎯 Metas",
    "✂️ Ateliê",
]

paginas_admin = [
    "⏱️ Ponto & Fecho",
    "⚙️ Admin Geral",
]

opcoes_menu = paginas_publicas + (paginas_admin if st.session_state.admin_autenticado else [])
pagina_selecionada = st.radio(
    "Navegação",
    opcoes_menu,
    horizontal=True,
    label_visibility="collapsed",
)

st.divider()


# ==============================================================================
# PÁGINA 1: CASA & ORÇAMENTO (RATEIO PROPORCIONAL + LANÇAMENTOS)
# ==============================================================================
if pagina_selecionada == "🏠 Casa":
    st.subheader("🏠 Casa & Orçamento Base Zero")

    df_casa = repo.ler_aba_df("Lancamentos_Casa")
    meses_disponiveis = listar_meses_disponiveis(df_casa)

    mes_sel = st.selectbox("Mês de Referência", meses_disponiveis)
    r_daynna, r_mateus, pct_d, pct_m = mod_casa.calcular_rateio_casal(mes_sel)

    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Renda Daynna", formatar_brl(r_daynna), f"{pct_d:.1%} do casal")
    col2.metric("Renda Mateus", formatar_brl(r_mateus), f"{pct_m:.1%} do casal")

    total_entradas = 0.0
    total_saidas = 0.0
    if not df_casa.empty:
        df_mes = df_casa[df_casa["Mes_Ref"] == mes_sel].copy()
        for _, r in df_mes.iterrows():
            val = parse_brl_float(r.get("Valor_Parcela", 0))
            if r.get("Movimento") == "Entrada":
                total_entradas += val
            elif r.get("Movimento") == "Saída":
                total_saidas += val

    col3.metric("Entradas no Mês", formatar_brl(total_entradas))
    col4.metric("Saídas no Mês", formatar_brl(total_saidas), f"Saldo: {formatar_brl(total_entradas - total_saidas)}")

    with st.expander("➕ Novo Lançamento da Casa", expanded=True):
        with st.form("form_lancamento_casa", clear_on_submit=True):
            c1, c2 = st.columns(2)
            data_mov = c1.date_input("Data", value=date.today())
            movimento = c2.selectbox("Movimento", ["Saída", "Entrada"])

            c3, c4 = st.columns(2)
            titular = c3.selectbox("Titular", ["Casal", "Daynna", "Mateus", "Arthur"])
            valor_cheio = c4.number_input("Valor Total (R$)", min_value=0.01, step=10.0, format="%.2f")

            descricao = st.text_input("Descrição", placeholder="Ex: Supermercado, Luz, Salário...")

            c5, c6 = st.columns(2)
            categoria = c5.selectbox(
                "Categoria",
                [
                    "Alimentação / Mercado",
                    "Moradia (Aluguel/Água/Luz/Net)",
                    "Transporte",
                    "Saúde / Farmácia",
                    "Lazer / Passeios",
                    "Quitação de Dívidas",
                    "Salário / Pró-labore",
                    "Renda Extra",
                    "Outros",
                ],
            )
            tipo_orcamento = c6.selectbox("Tipo de Orçamento", ["Essencial", "Dívida", "Lazer", "Renda"])

            c7, c8 = st.columns(2)
            forma_pgto = c7.selectbox("Forma de Pagamento", ["Débito / Pix / Dinheiro", "Crédito", "Anotado (Fiado)"])
            status_pgto = c8.selectbox("Status", ["Pago", "Pendente", "Recebido"])

            c9, c10 = st.columns(2)
            parcela_atual = c9.number_input("Parcela Atual", min_value=1, value=1, step=1)
            total_parcelas = c10.number_input("Total de Parcelas", min_value=1, value=1, step=1)

            enviado = st.form_submit_button("💾 Salvar Lançamento", type="primary", use_container_width=True)

            if enviado:
                if not descricao.strip():
                    st.warning("Informe uma descrição para o lançamento.")
                else:
                    try:
                        novo_id = mod_casa.lancar_movimento_casa(
                            data_mov=data_mov,
                            movimento=movimento,
                            descricao=descricao.strip(),
                            categoria=categoria,
                            tipo_orcamento=tipo_orcamento,
                            titular=titular,
                            forma_pagamento=forma_pgto,
                            valor_cheio=valor_cheio,
                            parcela_atual=int(parcela_atual),
                            total_parcelas=int(total_parcelas),
                            status=status_pgto,
                        )
                        st.success(f"Lançamento {novo_id} salvo!")
                        st.rerun()
                    except Exception as e:
                        st.error(f"Não foi possível salvar: {e}")

    st.subheader(f"Extrato de {mes_sel}")
    if not df_casa.empty:
        df_exibir = df_casa[df_casa["Mes_Ref"] == mes_sel]
        if df_exibir.empty:
            st.info("Nenhum lançamento encontrado para este mês.")
        else:
            for _, r in df_exibir.iloc[::-1].iterrows():
                icone = "🟢" if r.get("Movimento") == "Entrada" else "🔴"
                with st.container(border=True):
                    l1, l2 = st.columns([3, 2])
                    l1.markdown(f"{icone} **{r.get('Descricao', '')}**")
                    l2.markdown(f"**{r.get('Valor_Parcela', '')}**")
                    st.caption(
                        f"{r.get('Data', '')} • {r.get('Titular', '')} • {r.get('Categoria', '')} • "
                        f"{r.get('Forma_Pagamento', '')} ({r.get('Parcela_Atual', '1')}/{r.get('Total_Parcelas', '1')})"
                    )
            with st.expander("📊 Ver tabela completa (planilha)"):
                st.dataframe(df_exibir, use_container_width=True, hide_index=True)
    else:
        st.info("Nenhum lançamento cadastrado ainda.")


# ==============================================================================
# PÁGINA 2: DÍVIDAS (METODOLOGIA AUVP - CADASTRO DO ZERO E BAIXA)
# ==============================================================================
elif pagina_selecionada == "💳 Dívidas":
    st.subheader("💳 Dívidas (Prioridade AUVP)")

    df_div = repo.ler_aba_df("Controle_Dividas")
    saldo_total_dividas = 0.0
    parcela_mensal_total = 0.0

    if not df_div.empty:
        ativas = df_div[df_div["Status"] == "Ativa"]
        saldo_total_dividas = sum(parse_brl_float(x) for x in ativas["Saldo_Devedor"])
        parcela_mensal_total = sum(parse_brl_float(x) for x in ativas["Valor_Parcela"])

    m1, m2, m3 = st.columns(3)
    m1.metric("Saldo Devedor Total", formatar_brl(saldo_total_dividas))
    m2.metric("Parcelas no Mês", formatar_brl(parcela_mensal_total))
    m3.metric("Dívidas Ativas", len(df_div[df_div["Status"] == "Ativa"]) if not df_div.empty else 0)

    tab_lista, tab_nova, tab_pagar = st.tabs(["📋 Ativas", "➕ Cadastrar", "✅ Dar Baixa"])

    with tab_lista:
        if df_div.empty:
            st.info("Nenhuma dívida cadastrada ainda. Use a aba 'Cadastrar' para começar do zero.")
        else:
            df_ord = df_div.sort_values(["Status", "Onda_Prioridade_AUVP"])
            for _, r in df_ord.iterrows():
                badge = "🟠 Ativa" if r.get("Status") == "Ativa" else "✅ Quitada"
                with st.container(border=True):
                    d1, d2 = st.columns([3, 2])
                    d1.markdown(f"**{r.get('Credor', '')} — {r.get('Descricao', '')}**")
                    d2.markdown(f"Saldo: **{r.get('Saldo_Devedor', '')}**")
                    st.caption(
                        f"{badge} • {r.get('Titular', '')} • {r.get('Onda_Prioridade_AUVP', '')} • "
                        f"Parcela: {r.get('Valor_Parcela', '')} ({r.get('Parcelas_Pagas', '0')}/{r.get('Total_Parcelas', '1')}) • "
                        f"{r.get('Forma_Pagamento', '')}"
                    )
            with st.expander("📊 Ver tabela completa"):
                st.dataframe(df_ord, use_container_width=True, hide_index=True)

    with tab_nova:
        with st.form("form_nova_divida", clear_on_submit=True):
            c1, c2 = st.columns(2)
            titular_d = c1.selectbox("Titular da Dívida", ["Daynna", "Mateus", "Casal", "Arthur"])
            credor = c2.text_input("Credor", placeholder="Ex: Nubank, Mercado, Tia...")

            descricao_d = st.text_input("Descrição", placeholder="Ex: Cartão, Compras do mês...")

            c3, c4 = st.columns(2)
            onda = c3.selectbox(
                "Prioridade AUVP",
                [
                    "1 - Juros / Fiado / Urgente",
                    "2 - Compromisso Externo",
                    "3 - Dívida Familiar",
                ],
            )
            forma_pgto_d = c4.selectbox(
                "Forma de Pagamento",
                ["Débito / Pix / Dinheiro", "Crédito", "Anotado (Fiado)"],
            )

            c5, c6 = st.columns(2)
            cobra_juros = c5.selectbox("Cobra Juros?", ["Sim", "Não"])
            valor_parc = c6.number_input("Valor da Parcela (R$)", min_value=0.01, step=10.0, format="%.2f")

            c7, c8 = st.columns(2)
            parc_pagas = c7.number_input("Parcelas Já Pagas", min_value=0, value=0, step=1)
            tot_parc = c8.number_input("Total de Parcelas", min_value=1, value=1, step=1)

            obs_d = st.text_input("Observação (opcional)")
            salvar_d = st.form_submit_button("💾 Cadastrar Dívida", type="primary", use_container_width=True)

            if salvar_d:
                if not credor.strip() or not descricao_d.strip():
                    st.warning("Preencha o Credor e a Descrição da dívida.")
                else:
                    try:
                        div_id = mod_casa.salvar_divida(
                            titular=titular_d,
                            credor=credor.strip(),
                            descricao=descricao_d.strip(),
                            onda_auvp=onda,
                            forma_pagamento=forma_pgto_d,
                            cobra_juros=cobra_juros,
                            valor_parcela=valor_parc,
                            parcelas_pagas=int(parc_pagas),
                            total_parcelas=int(tot_parc),
                            observacao=obs_d.strip(),
                        )
                        st.success(f"Dívida {div_id} cadastrada!")
                        st.rerun()
                    except Exception as e:
                        st.error(f"Erro ao salvar dívida: {e}")

    with tab_pagar:
        if df_div.empty or df_div[df_div["Status"] == "Ativa"].empty:
            st.info("Não há dívidas ativas para dar baixa no momento.")
        else:
            ativas = df_div[df_div["Status"] == "Ativa"]
            opcoes_div = {
                f"{r['ID']} | {r['Credor']} - {r['Descricao']} ({r['Parcelas_Pagas']}/{r['Total_Parcelas']} - {r['Valor_Parcela']})": r["ID"]
                for _, r in ativas.iterrows()
            }
            with st.form("form_pagar_divida"):
                escolha = st.selectbox("Selecione a Dívida Paga", list(opcoes_div.keys()))
                c1, c2 = st.columns(2)
                data_pgto = c1.date_input("Data do Pagamento", value=date.today())
                qtd_pagar = c2.number_input("Parcelas Pagas Agora", min_value=1, value=1, step=1)
                forma_override = st.selectbox(
                    "Forma de Pagamento Usada",
                    ["Manter padrão da dívida", "Débito / Pix / Dinheiro", "Crédito", "Anotado (Fiado)"],
                )
                confirmar_pgto = st.form_submit_button("✅ Abater Parcela e Lançar na Casa", type="primary", use_container_width=True)

                if confirmar_pgto:
                    try:
                        div_id_sel = opcoes_div[escolha]
                        override = None if forma_override == "Manter padrão da dívida" else forma_override
                        casa_id = mod_casa.registrar_pagamento_divida(
                            divida_id=div_id_sel,
                            data_pagamento=data_pgto,
                            qtd_parcelas_pagas_agora=int(qtd_pagar),
                            forma_pagamento_override=override,
                        )
                        st.success(f"Baixa realizada! Lançado na Casa ({casa_id}).")
                        st.rerun()
                    except Exception as e:
                        st.error(f"Erro ao registrar pagamento: {e}")


# ==============================================================================
# PÁGINA 3: FUNDO ARTHUR (PATRIMÔNIO BLINDADO + VÁLVULA DE EMERGÊNCIA)
# ==============================================================================
elif pagina_selecionada == "👶 Arthur":
    st.subheader("👶 Fundo Arthur (Patrimônio Blindado)")
    st.caption("Pensão e Bolsa Família separados do orçamento da casa, rendendo CDI.")

    resumo = mod_arthur.resumir_fundo_arthur()
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Saldo Atual (CDI)", formatar_brl(resumo["saldo_atual_com_rendimento"]))
    c2.metric("Total Depositado", formatar_brl(resumo["total_entradas"]))
    c3.metric("Rendimentos CDI", formatar_brl(resumo["total_rendimentos"]))
    c4.metric("Usado na Válvula", formatar_brl(resumo["total_resgates_valvula"]))

    with st.expander("➕ Novo Movimento no Fundo Arthur", expanded=True):
        with st.form("form_arthur", clear_on_submit=True):
            col1, col2 = st.columns(2)
            data_art = col1.date_input("Data", value=date.today())
            valor_art = col2.number_input("Valor (R$)", min_value=0.01, step=50.0, format="%.2f")

            tipo_art = st.selectbox(
                "Tipo de Movimento",
                [
                    "Entrada (Pensão)",
                    "Entrada (Bolsa Família)",
                    "Entrada (Extra Arthur)",
                    "Resgate (Válvula Dívidas)",
                ],
            )
            origem_art = st.text_input("Origem / Destino", placeholder="Ex: Pensão mensal, Quitação dívida urgente...")

            if st.form_submit_button("💾 Registrar no Fundo Arthur", type="primary", use_container_width=True):
                if not origem_art.strip():
                    st.warning("Informe a origem ou destino do movimento.")
                else:
                    try:
                        art_id = mod_arthur.lancar_fundo_arthur(
                            data_mov=data_art,
                            tipo_movimento=tipo_art,
                            origem_destino=origem_art.strip(),
                            valor=valor_art,
                        )
                        st.success(f"Movimento {art_id} registrado!")
                        st.rerun()
                    except Exception as e:
                        st.error(f"Erro ao salvar: {e}")

    if not resumo["evolucao_mensal"].empty:
        st.subheader("Evolução Mensal com CDI")
        st.dataframe(resumo["evolucao_mensal"], use_container_width=True, hide_index=True)

    df_art = repo.ler_aba_df("Fundo_Arthur")
    if not df_art.empty:
        with st.expander("📜 Histórico Completo de Lançamentos"):
            st.dataframe(df_art, use_container_width=True, hide_index=True)


# ==============================================================================
# PÁGINA 4: METAS E SONHOS
# ==============================================================================
elif pagina_selecionada == "🎯 Metas":
    st.subheader("🎯 Metas e Sonhos")

    df_metas = repo.ler_aba_df("Metas_e_Sonhos")
    if not df_metas.empty:
        for _, row in df_metas.iterrows():
            alvo = parse_brl_float(row.get("Valor_Alvo", 0))
            guardado = parse_brl_float(row.get("Valor_Guardado", 0))
            pct = min(1.0, guardado / alvo) if alvo > 0 else 0.0
            with st.container(border=True):
                st.markdown(f"**{row['Nome_Meta_Sonho']}** ({row['Titular']})")
                st.write(f"Guardado: **{formatar_brl(guardado)}** de {formatar_brl(alvo)} • Prazo: **{row.get('Meses_Restantes', '-')} meses**")
                st.progress(pct)
    else:
        st.info("Nenhuma meta cadastrada ainda.")

    tab_aporte, tab_nova_meta = st.tabs(["💰 Fazer Aporte", "➕ Nova Meta"])

    with tab_aporte:
        if df_metas.empty:
            st.info("Cadastre primeiro uma meta na aba ao lado.")
        else:
            opcoes_metas = {
                f"{r['ID']} | {r['Nome_Meta_Sonho']} ({r['Titular']})": r["ID"]
                for _, r in df_metas.iterrows()
            }
            with st.form("form_aportar_meta", clear_on_submit=True):
                meta_escolhida = st.selectbox("Escolha a Meta", list(opcoes_metas.keys()))
                valor_dep = st.number_input("Valor do Aporte (R$)", min_value=1.0, step=25.0, format="%.2f")
                if st.form_submit_button("💰 Adicionar Valor Guardado", type="primary", use_container_width=True):
                    try:
                        novo_saldo = mod_arthur.aportar_meta_sonho(opcoes_metas[meta_escolhida], valor_dep)
                        st.success(f"Aporte registrado! Novo saldo: {formatar_brl(novo_saldo)}")
                        st.rerun()
                    except Exception as e:
                        st.error(f"Erro ao registrar aporte: {e}")

    with tab_nova_meta:
        with st.form("form_nova_meta", clear_on_submit=True):
            c1, c2 = st.columns(2)
            titular_m = c1.selectbox("Titular", ["Casal", "Daynna", "Mateus", "Arthur"])
            horizonte_m = c2.selectbox(
                "Horizonte",
                ["Curto Prazo (até 1 ano)", "Médio Prazo (1 a 3 anos)", "Longo Prazo (+3 anos)"],
            )
            nome_m = st.text_input("Nome da Meta / Sonho", placeholder="Ex: Reserva de Emergência, Viagem...")

            c3, c4 = st.columns(2)
            alvo_m = c3.number_input("Valor Alvo (R$)", min_value=1.0, step=100.0, format="%.2f")
            inicial_m = c4.number_input("Já Guardado (R$)", min_value=0.0, value=0.0, step=50.0, format="%.2f")

            aporte_m = st.number_input("Aporte Mensal Planejado (R$)", min_value=0.0, value=100.0, step=25.0, format="%.2f")

            if st.form_submit_button("💾 Salvar Nova Meta", type="primary", use_container_width=True):
                if not nome_m.strip():
                    st.warning("Informe o nome da meta.")
                else:
                    try:
                        m_id = mod_arthur.salvar_meta_sonho(
                            titular=titular_m,
                            nome_meta=nome_m.strip(),
                            horizonte=horizonte_m,
                            valor_alvo=alvo_m,
                            valor_guardado=inicial_m,
                            aporte_mensal_planejado=aporte_m,
                        )
                        st.success(f"Meta {m_id} criada!")
                        st.rerun()
                    except Exception as e:
                        st.error(f"Erro ao salvar meta: {e}")


# ==============================================================================
# PÁGINA 5: ATELIÊ (PRODUÇÃO & CAIXA OPERACIONAL)
# ==============================================================================
elif pagina_selecionada == "✂️ Ateliê":
    st.subheader("✂️ Ateliê — Produção e Caixa")

    df_atl = repo.ler_aba_df("Atelie_Producao_Caixa")
    meses_atl = listar_meses_disponiveis(df_atl)
    mes_atl = st.selectbox("Mês de Referência do Ateliê", meses_atl)

    fecho = mod_atelie.calcular_fechamento_atelie(mes_atl)
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Recebido", formatar_brl(fecho["faturamento_recebido"]))
    k2.metric("A Receber", formatar_brl(fecho["faturamento_a_receber"]))
    k3.metric("Custos Fixos", formatar_brl(fecho["custos_fixos_manutencao"]))
    k4.metric("Pró-labore Liberado", formatar_brl(fecho["salario_liberado"]), f"{fecho['pct_meta_horas']}% horas")

    with st.expander("➕ Novo Lançamento do Ateliê", expanded=True):
        with st.form("form_atelie", clear_on_submit=True):
            c1, c2 = st.columns(2)
            data_a = c1.date_input("Data", value=date.today())
            mov_a = c2.selectbox("Movimento", ["Entrada", "Saída"])

            c3, c4 = st.columns(2)
            cat_a = c3.selectbox(
                "Categoria / Serviço",
                ["Facção / Lote", "Conserto / Ajuste", "Sob Medida", "Despesa Fixa / Manutenção", "Insumos / Aviamentos"],
            )
            status_a = c4.selectbox("Status Pagamento", ["Recebido", "A Receber", "Pago", "Pendente"])

            cliente_a = st.text_input("Contratante / Fornecedor", placeholder="Ex: Loja X, Cliente Maria...")

            c5, c6 = st.columns(2)
            qtd_a = c5.number_input("Qtd de Peças", min_value=1.0, value=1.0, step=1.0)
            unit_a = c6.number_input("Valor Unitário (R$)", min_value=0.01, step=5.0, format="%.2f")

            obs_a = st.text_input("Observação (opcional)")
            if st.form_submit_button("💾 Registrar no Ateliê", type="primary", use_container_width=True):
                if not cliente_a.strip():
                    st.warning("Informe o contratante ou fornecedor.")
                else:
                    try:
                        atl_id = mod_atelie.lancar_atelie(
                            data_mov=data_a,
                            movimento=mov_a,
                            categoria_servico=cat_a,
                            contratante=cliente_a.strip(),
                            qtd_pecas=qtd_a,
                            valor_unitario=unit_a,
                            status_pagamento=status_a,
                            observacao=obs_a.strip(),
                        )
                        st.success(f"Registro {atl_id} salvo!")
                        st.rerun()
                    except Exception as e:
                        st.error(f"Erro ao salvar no Ateliê: {e}")

    if not df_atl.empty:
        st.subheader(f"Movimentações em {mes_atl}")
        df_atl_mes = df_atl[df_atl["Mes_Ref"] == mes_atl]
        if df_atl_mes.empty:
            st.info("Nenhuma movimentação no Ateliê neste mês.")
        else:
            for _, r in df_atl_mes.iloc[::-1].iterrows():
                icone = "🟢" if r.get("Movimento") == "Entrada" else "🔴"
                with st.container(border=True):
                    a1, a2 = st.columns([3, 2])
                    a1.markdown(f"{icone} **{r.get('Contratante_Cliente', '')}** ({r.get('Categoria_Servico', '')})")
                    a2.markdown(f"**{r.get('Valor_Total', '')}** ({r.get('Status_Pagamento', '')})")
                    st.caption(f"{r.get('Data', '')} • {r.get('Qtd_Pecas', '')} pç × {r.get('Valor_Unitario', '')}")
            with st.expander("📊 Ver tabela completa"):
                st.dataframe(df_atl_mes, use_container_width=True, hide_index=True)


# ==============================================================================
# PÁGINA 6 (ADMIN): PONTO DIÁRIO E FECHAMENTO SALARIAL
# ==============================================================================
elif pagina_selecionada == "⏱️ Ponto & Fecho":
    st.subheader("⏱️ Ponto Diário & Fechamento (Admin)")

    df_equipe = repo.ler_aba_df("Admin_Equipe")
    df_ponto = repo.ler_aba_df("Admin_Ponto_Diario")
    nomes_colab = df_equipe["Nome"].tolist() if not df_equipe.empty else ["Daynna"]

    with st.container(border=True):
        st.markdown("**Lançar Ponto Diário (4 Horários)**")

        c1, c2 = st.columns(2)
        data_p = c1.date_input("Data do Ponto", value=date.today())
        colab_p = c2.selectbox("Colaborador", nomes_colab)

        jornada_sugerida = 8.0
        if not df_equipe.empty:
            linha_colab = df_equipe[df_equipe["Nome"] == colab_p]
            if not linha_colab.empty:
                meta_m = parse_brl_float(linha_colab.iloc[0]["Meta_Horas_Mes"])
                if meta_m > 0:
                    jornada_sugerida = round(meta_m / 22.0, 2)

        jornada_dia = st.number_input(
            "Jornada Diária Padrão (h)",
            min_value=1.0,
            max_value=12.0,
            value=jornada_sugerida,
            step=0.5,
        )

        teve_almoco = st.checkbox("Teve parada para almoço?", value=True)

        if teve_almoco:
            h1, h2 = st.columns(2)
            ent_p = h1.time_input("1. Entrada", value=time(8, 0), step=300)
            alm_sai_p = h2.time_input("2. Parada Almoço", value=time(11, 0), step=300)

            h3, h4 = st.columns(2)
            alm_vol_p = h3.time_input("3. Volta Almoço", value=time(12, 0), step=300)
            sai_p = h4.time_input("4. Saída Final", value=time(17, 0), step=300)
        else:
            h1, h2 = st.columns(2)
            ent_p = h1.time_input("1. Entrada", value=time(8, 0), step=300)
            sai_p = h2.time_input("2. Saída Final", value=time(12, 0), step=300)
            alm_sai_p = None
            alm_vol_p = None

        obs_p = st.text_input("Observação do dia (opcional)", placeholder="Ex: Lote urgente...")

        preview_ok = False
        try:
            previa = calcular_jornada_diaria(
                entrada=ent_p,
                saida_final=sai_p,
                teve_almoco=teve_almoco,
                saida_almoco=alm_sai_p,
                volta_almoco=alm_vol_p,
                jornada_padrao_horas=jornada_dia,
            )
            preview_ok = True
            m1, m2, m3, m4 = st.columns(4)
            m1.metric("Almoço", previa["almoco_hm"])
            m2.metric("Total", previa["total_hm"], f"{previa['total_horas']:.2f} h")
            m3.metric("Normais", f"{previa['horas_normais']:.2f} h")
            m4.metric("Extras", f"{previa['horas_extras']:.2f} h")
        except ValueError as erro_hora:
            st.warning(str(erro_hora))

        if st.button("💾 Salvar Ponto Diário", type="primary", use_container_width=True, disabled=not preview_ok):
            try:
                linha_p, resumo_salvo = mod_atelie.registrar_ponto_admin(
                    data_ponto=data_p,
                    colaborador=colab_p,
                    entrada=ent_p,
                    saida_final=sai_p,
                    teve_almoco=teve_almoco,
                    saida_almoco=alm_sai_p,
                    volta_almoco=alm_vol_p,
                    jornada_padrao_horas=jornada_dia,
                    observacao=obs_p.strip(),
                )
                st.success(
                    f"Ponto salvo! Total: {resumo_salvo['total_hm']} "
                    f"({resumo_salvo['horas_normais']:.2f}h normais + {resumo_salvo['horas_extras']:.2f}h extras)."
                )
                st.rerun()
            except Exception as e:
                st.error(f"Erro ao lançar ponto: {e}")

    st.divider()
    st.subheader("Apuração e Fechamento Mensal")
    meses_fecho = listar_meses_disponiveis(df_ponto)
    c_m1, c_m2 = st.columns(2)
    mes_fecho = c_m1.selectbox("Mês para Apuração", meses_fecho)
    colab_fecho = c_m2.selectbox("Colaborador Apurado", nomes_colab)
    reserva_ant = st.number_input("Reserva do Ateliê Anterior (R$)", min_value=0.0, value=0.0, step=100.0)

    resultado = mod_atelie.calcular_fechamento_atelie(mes_fecho, colab_fecho, reserva_ant)
    r1, r2, r3, r4 = st.columns(4)
    r1.metric("Horas Normais", f"{resultado['horas_normais']} h ({resultado['pct_meta_horas']}%)")
    r2.metric("Teto Proporcional", formatar_brl(resultado["teto_salario_proporcional"]))
    r3.metric("Salário Liberado", formatar_brl(resultado["salario_liberado"]))
    r4.metric(
        "Hora Extra",
        formatar_brl(resultado["pagamento_hora_extra_liberado"]),
        "Liberada" if resultado["pode_pagar_hora_extra"] else "Bloqueada",
    )

    if not df_ponto.empty:
        st.subheader(f"Registros de Ponto ({mes_fecho})")
        df_p_exibir = df_ponto[df_ponto["Mes_Ref"] == mes_fecho]
        if df_p_exibir.empty:
            st.info("Nenhum ponto registrado para este mês ainda.")
        else:
            st.dataframe(df_p_exibir, use_container_width=True, hide_index=True)


# ==============================================================================
# PÁGINA 7 (ADMIN): REGRAS, EQUIPE E BLOQUEIO DE MESES
# ==============================================================================
elif pagina_selecionada == "⚙️ Admin Geral":
    st.subheader("⚙️ Regras, Equipe & Meses (Admin)")

    tab_cfg, tab_eq, tab_mes = st.tabs(["📐 Regras", "👥 Equipe", "🔒 Meses"])

    with tab_cfg:
        df_cfg = repo.ler_aba_df("Admin_Config")
        st.dataframe(df_cfg, use_container_width=True, hide_index=True)

        if not df_cfg.empty:
            with st.form("form_editar_config"):
                st.subheader("Alterar Parâmetro")
                chave_sel = st.selectbox("Chave do Parâmetro", df_cfg["Chave_Sistema"].tolist())
                novo_val_cfg = st.text_input("Novo Valor")
                if st.form_submit_button("💾 Atualizar Parâmetro", type="primary", use_container_width=True):
                    try:
                        val_convertido = float(novo_val_cfg) if novo_val_cfg.replace(".", "", 1).isdigit() else novo_val_cfg
                        mod_atelie.atualizar_parametro_config(chave_sel, val_convertido)
                        st.success(f"Parâmetro '{chave_sel}' atualizado!")
                        st.rerun()
                    except Exception as e:
                        st.error(f"Erro ao atualizar parâmetro: {e}")

    with tab_eq:
        df_eq = repo.ler_aba_df("Admin_Equipe")
        st.dataframe(df_eq, use_container_width=True, hide_index=True)

        with st.form("form_novo_colab", clear_on_submit=True):
            st.subheader("Cadastrar Novo Colaborador")
            c1, c2 = st.columns(2)
            nome_c = c1.text_input("Nome")
            cargo_c = c2.text_input("Cargo / Função")
            regime_c = st.selectbox("Regime", ["Pró-labore", "CLT", "Diária", "Por Hora"])

            c3, c4 = st.columns(2)
            meta_h_c = c3.number_input("Meta de Horas/Mês", min_value=1.0, value=176.0, step=4.0)
            base_m_c = c4.number_input("Valor Base Mensal (R$)", min_value=1.0, value=1621.0, step=50.0)

            if st.form_submit_button("➕ Adicionar Colaborador", type="primary", use_container_width=True):
                if nome_c.strip() and cargo_c.strip():
                    try:
                        col_id = mod_atelie.cadastrar_colaborador_admin(
                            nome=nome_c.strip(),
                            cargo=cargo_c.strip(),
                            regime=regime_c,
                            meta_horas_mes=meta_h_c,
                            valor_base_mes=base_m_c,
                        )
                        st.success(f"Colaborador {col_id} cadastrado!")
                        st.rerun()
                    except Exception as e:
                        st.error(f"Erro: {e}")

    with tab_mes:
        df_meses = repo.ler_aba_df("Admin_Controle_Meses")
        st.dataframe(df_meses, use_container_width=True, hide_index=True)

        if not df_meses.empty:
            with st.form("form_status_mes"):
                mes_trava = st.selectbox("Mês", df_meses["Mes_Ref"].tolist())
                novo_st = st.selectbox("Novo Status", ["Aberto", "Fechado"])
                obs_trava = st.text_input("Observação do Administrador")
                if st.form_submit_button("🔒 Aplicar Status no Mês", type="primary", use_container_width=True):
                    try:
                        mod_atelie.alterar_status_mes_admin(mes_trava, novo_st, obs_trava)
                        st.success(f"Mês {mes_trava} alterado para {novo_st}!")
                        st.rerun()
                    except Exception as e:
                        st.error(f"Erro: {e}")


# ==============================================================================
# RODAPÉ: ACESSO ADMINISTRADOR (ACESSÍVEL NO CELULAR E NO COMPUTADOR)
# ==============================================================================
st.divider()
with st.expander("🔐 Acesso Administrador", expanded=False):
    if not st.session_state.admin_autenticado:
        senha_digitada = st.text_input("Senha do Administrador", type="password")
        if st.button("Entrar como Admin", use_container_width=True):
            senha_correta = str(obter_segredo("ADMIN_PASSWORD", SENHA_ADMIN_PADRAO))
            if senha_digitada == senha_correta:
                st.session_state.admin_autenticado = True
                st.rerun()
            else:
                st.error("Senha incorreta.")
    else:
        st.success("Modo Administrador Ativo")
        if st.button("Sair do Modo Admin", use_container_width=True):
            st.session_state.admin_autenticado = False
            st.rerun()