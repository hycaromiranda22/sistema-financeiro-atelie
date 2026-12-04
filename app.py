from datetime import date, time
import streamlit as st
import pandas as pd

from conexao_sheets import PlanilhaFinanceiraRepo, parse_brl_float
from modulo_casa_dividas import ModuloCasaDividas
from modulo_arthur_metas import ModuloArthurMetas
from modulo_atelie_admin import ModuloAtelieAdmin, calcular_jornada_diaria

# ==============================================================================
# CONFIGURAÇÃO DA PÁGINA (PADRÃO DESKTOP COM OPÇÃO DE MODO CELULAR)
# ==============================================================================
st.set_page_config(
    page_title="Controle Financeiro - Ateliê & Casa",
    page_icon="🧵",
    layout="wide",
    initial_sidebar_state="expanded",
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
# ESTADO DE SESSÃO: MODO DE EXIBIÇÃO (DESKTOP / CELULAR) E ADMIN
# ==============================================================================
if "admin_autenticado" not in st.session_state:
    st.session_state.admin_autenticado = False

if "modo_celular" not in st.session_state:
    param_mobile = str(st.query_params.get("celular", "")).lower()
    st.session_state.modo_celular = param_mobile in ("1", "true", "sim")


# ==============================================================================
# BARRA LATERAL: NAVEGAÇÃO, SELETOR DESKTOP/CELULAR E ADMIN
# ==============================================================================
st.sidebar.title("🧵 Ateliê & Casa")
st.sidebar.caption("Gestão Financeira Base Zero")

modo_celular = st.sidebar.toggle(
    "📱 Modo Celular",
    value=st.session_state.modo_celular,
    help="Ative para adaptar formulários e listas para a tela do telefone.",
)
if modo_celular != st.session_state.modo_celular:
    st.session_state.modo_celular = modo_celular
    st.rerun()

paginas_publicas = [
    "🏠 Casa & Orçamento",
    "💳 Dívidas (AUVP)",
    "👶 Fundo Arthur",
    "🎯 Metas e Sonhos",
    "✂️ Ateliê (Produção & Caixa)",
]

paginas_admin = [
    "🔐 Admin: Ponto & Fechamento",
    "⚙️ Admin: Regras, Equipe & Meses",
]

opcoes_menu = paginas_publicas + (paginas_admin if st.session_state.admin_autenticado else [])
pagina_selecionada = st.sidebar.radio("Navegação", opcoes_menu)

st.sidebar.divider()
if st.sidebar.button("🔄 Atualizar Dados da Planilha", use_container_width=True):
    st.rerun()

st.sidebar.divider()
with st.sidebar.expander("🔐 Acesso Administrador", expanded=not st.session_state.admin_autenticado):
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


# ==============================================================================
# AJUSTES VISUAIS SOMENTE QUANDO O MODO CELULAR ESTIVER ATIVO
# ==============================================================================
if modo_celular:
    st.markdown(
        """
        <style>
        .block-container {
            padding-top: 2.5rem !important;
            padding-left: 0.8rem !important;
            padding-right: 0.8rem !important;
        }
        input, textarea, select, [data-baseweb="select"] > div {
            font-size: 16px !important;
            min-height: 44px !important;
        }
        .stButton > button, .stFormSubmitButton > button {
            min-height: 48px !important;
            font-size: 16px !important;
        }
        [data-testid="stHorizontalBlock"] {
            flex-wrap: wrap !important;
            gap: 0.5rem !important;
        }
        [data-testid="stHorizontalBlock"] > [data-testid="column"] {
            flex: 1 1 46% !important;
            min-width: 46% !important;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )
    st.info("📱 **Modo Celular ativo** — toque no botão **`💻 Voltar para Desktop`** abaixo ou na barra lateral para restaurar a visão de computador.")
    if st.button("💻 Voltar para Desktop", use_container_width=True):
        st.session_state.modo_celular = False
        st.rerun()


# ==============================================================================
# PÁGINA 1: CASA & ORÇAMENTO (RATEIO PROPORCIONAL + LANÇAMENTOS)
# ==============================================================================
if pagina_selecionada == "🏠 Casa & Orçamento":
    st.header("🏠 Casa & Orçamento Base Zero")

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

    st.divider()
    st.subheader("Novo Lançamento da Casa")
    with st.form("form_lancamento_casa", clear_on_submit=True):
        if modo_celular:
            c1, c2 = st.columns(2)
            data_mov = c1.date_input("Data", value=date.today())
            movimento = c2.selectbox("Movimento", ["Saída", "Entrada"])
            c3, c4 = st.columns(2)
            titular = c3.selectbox("Titular", ["Casal", "Daynna", "Mateus", "Arthur"])
            valor_cheio = c4.number_input("Valor Total (R$)", min_value=0.01, step=10.0, format="%.2f")
            descricao = st.text_input("Descrição", placeholder="Ex: Supermercado, Luz, Salário...")
            categoria = st.selectbox(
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
            c5, c6 = st.columns(2)
            tipo_orcamento = c5.selectbox("Tipo de Orçamento", ["Essencial", "Dívida", "Lazer", "Renda"])
            forma_pgto = c6.selectbox("Forma de Pagamento", ["Débito / Pix / Dinheiro", "Crédito", "Anotado (Fiado)"])
            c7, c8 = st.columns(2)
            parcela_atual = c7.number_input("Parcela Atual", min_value=1, value=1, step=1)
            total_parcelas = c8.number_input("Total de Parcelas", min_value=1, value=1, step=1)
            status_pgto = st.selectbox("Status", ["Pago", "Pendente", "Recebido"])
        else:
            c1, c2, c3 = st.columns(3)
            data_mov = c1.date_input("Data", value=date.today())
            movimento = c2.selectbox("Movimento", ["Saída", "Entrada"])
            titular = c3.selectbox("Titular", ["Casal", "Daynna", "Mateus", "Arthur"])

            c4, c5, c6 = st.columns(3)
            descricao = c4.text_input("Descrição", placeholder="Ex: Supermercado, Luz, Salário...")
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

            c7, c8, c9, c10 = st.columns(4)
            forma_pgto = c7.selectbox("Forma de Pagamento", ["Débito / Pix / Dinheiro", "Crédito", "Anotado (Fiado)"])
            valor_cheio = c8.number_input("Valor Total (R$)", min_value=0.01, step=10.0, format="%.2f")
            parcela_atual = c9.number_input("Parcela Atual", min_value=1, value=1, step=1)
            total_parcelas = c10.number_input("Total de Parcelas", min_value=1, value=1, step=1)

            status_pgto = st.selectbox("Status", ["Pago", "Pendente", "Recebido"])

        enviado = st.form_submit_button("💾 Salvar Lançamento na Planilha", type="primary", use_container_width=True)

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
                    st.success(f"Lançamento {novo_id} salvo com sucesso!")
                    st.rerun()
                except Exception as e:
                    st.error(f"Não foi possível salvar: {e}")

    st.subheader(f"Extrato de {mes_sel}")
    if not df_casa.empty:
        df_exibir = df_casa[df_casa["Mes_Ref"] == mes_sel]
        if df_exibir.empty:
            st.info("Nenhum lançamento encontrado para este mês.")
        elif modo_celular:
            for _, r in df_exibir.iloc[::-1].iterrows():
                icone = "🟢" if r.get("Movimento") == "Entrada" else "🔴"
                with st.container(border=True):
                    st.markdown(f"{icone} **{r.get('Descricao', '')}** — **{r.get('Valor_Parcela', '')}**")
                    st.caption(
                        f"{r.get('Data', '')} • {r.get('Titular', '')} • {r.get('Categoria', '')} • "
                        f"{r.get('Forma_Pagamento', '')} ({r.get('Parcela_Atual', '1')}/{r.get('Total_Parcelas', '1')})"
                    )
        else:
            st.dataframe(df_exibir, use_container_width=True, hide_index=True)
    else:
        st.info("Nenhum lançamento cadastrado ainda.")


# ==============================================================================
# PÁGINA 2: DÍVIDAS (METODOLOGIA AUVP - CADASTRO DO ZERO E BAIXA)
# ==============================================================================
elif pagina_selecionada == "💳 Dívidas (AUVP)":
    st.header("💳 Controle de Dívidas (Ordem de Prioridade AUVP)")

    df_div = repo.ler_aba_df("Controle_Dividas")
    saldo_total_dividas = 0.0
    parcela_mensal_total = 0.0

    if not df_div.empty:
        ativas = df_div[df_div["Status"] == "Ativa"]
        saldo_total_dividas = sum(parse_brl_float(x) for x in ativas["Saldo_Devedor"])
        parcela_mensal_total = sum(parse_brl_float(x) for x in ativas["Valor_Parcela"])

    m1, m2, m3 = st.columns(3)
    m1.metric("Saldo Devedor Total (Ativas)", formatar_brl(saldo_total_dividas))
    m2.metric("Comprometimento Mensal", formatar_brl(parcela_mensal_total))
    m3.metric("Dívidas Ativas", len(df_div[df_div["Status"] == "Ativa"]) if not df_div.empty else 0)

    tab_lista, tab_nova, tab_pagar = st.tabs(["📋 Lista de Dívidas", "➕ Cadastrar Nova Dívida", "✅ Registrar Pagamento"])

    with tab_lista:
        if df_div.empty:
            st.info("Nenhuma dívida cadastrada ainda. Use a aba 'Cadastrar Nova Dívida' para começar do zero.")
        else:
            df_ord = df_div.sort_values(["Status", "Onda_Prioridade_AUVP"])
            if modo_celular:
                for _, r in df_ord.iterrows():
                    badge = "🟠 Ativa" if r.get("Status") == "Ativa" else "✅ Quitada"
                    with st.container(border=True):
                        st.markdown(f"**{r.get('Credor', '')} — {r.get('Descricao', '')}** (Saldo: **{r.get('Saldo_Devedor', '')}**)")
                        st.caption(
                            f"{badge} • {r.get('Titular', '')} • {r.get('Onda_Prioridade_AUVP', '')} • "
                            f"Parcela: {r.get('Valor_Parcela', '')} ({r.get('Parcelas_Pagas', '0')}/{r.get('Total_Parcelas', '1')}) • "
                            f"{r.get('Forma_Pagamento', '')}"
                        )
            else:
                st.dataframe(df_ord, use_container_width=True, hide_index=True)

    with tab_nova:
        with st.form("form_nova_divida", clear_on_submit=True):
            if modo_celular:
                c1, c2 = st.columns(2)
                titular_d = c1.selectbox("Titular da Dívida", ["Daynna", "Mateus", "Casal", "Arthur"])
                credor = c2.text_input("Credor", placeholder="Ex: Nubank, Mercado, Tia...")
                descricao_d = st.text_input("Descrição", placeholder="Ex: Cartão, Compras do mês...")
                onda = st.selectbox(
                    "Prioridade AUVP",
                    [
                        "1 - Juros / Fiado / Urgente",
                        "2 - Compromisso Externo",
                        "3 - Dívida Familiar",
                    ],
                )
                c3, c4 = st.columns(2)
                forma_pgto_d = c3.selectbox("Forma de Pagamento", ["Débito / Pix / Dinheiro", "Crédito", "Anotado (Fiado)"])
                cobra_juros = c4.selectbox("Cobra Juros?", ["Sim", "Não"])
                valor_parc = st.number_input("Valor da Parcela (R$)", min_value=0.01, step=10.0, format="%.2f")
                c5, c6 = st.columns(2)
                parc_pagas = c5.number_input("Parcelas Já Pagas", min_value=0, value=0, step=1)
                tot_parc = c6.number_input("Total de Parcelas", min_value=1, value=1, step=1)
            else:
                c1, c2, c3 = st.columns(3)
                titular_d = c1.selectbox("Titular da Dívida", ["Daynna", "Mateus", "Casal", "Arthur"])
                credor = c2.text_input("Credor (Banco, Loja ou Pessoa)", placeholder="Ex: Nubank, Mercado, Tia...")
                descricao_d = c3.text_input("Descrição", placeholder="Ex: Cartão, Compras do mês...")

                c4, c5, c6 = st.columns(3)
                onda = c4.selectbox(
                    "Prioridade AUVP",
                    [
                        "1 - Juros / Fiado / Urgente",
                        "2 - Compromisso Externo",
                        "3 - Dívida Familiar",
                    ],
                )
                forma_pgto_d = c5.selectbox(
                    "Forma de Pagamento",
                    ["Débito / Pix / Dinheiro", "Crédito", "Anotado (Fiado)"],
                )
                cobra_juros = c6.selectbox("Cobra Juros?", ["Sim", "Não"])

                c7, c8, c9 = st.columns(3)
                valor_parc = c7.number_input("Valor da Parcela (R$)", min_value=0.01, step=10.0, format="%.2f")
                parc_pagas = c8.number_input("Parcelas Já Pagas", min_value=0, value=0, step=1)
                tot_parc = c9.number_input("Total de Parcelas", min_value=1, value=1, step=1)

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
                        st.success(f"Dívida {div_id} cadastrada com sucesso!")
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
                qtd_pagar = c2.number_input("Quantidade de Parcelas Pagas", min_value=1, value=1, step=1)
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
                        st.success(f"Baixa realizada! Gasto lançado na Casa sob o código {casa_id}.")
                        st.rerun()
                    except Exception as e:
                        st.error(f"Erro ao registrar pagamento: {e}")


# ==============================================================================
# PÁGINA 3: FUNDO ARTHUR (PATRIMÔNIO BLINDADO + VÁLVULA DE EMERGÊNCIA)
# ==============================================================================
elif pagina_selecionada == "👶 Fundo Arthur":
    st.header("👶 Fundo Arthur (Patrimônio Blindado)")
    st.caption("Pensão e Bolsa Família ficam separados do orçamento da casa, rendendo CDI, com válvula de emergência controlada.")

    resumo = mod_arthur.resumir_fundo_arthur()
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Saldo Atual (com CDI)", formatar_brl(resumo["saldo_atual_com_rendimento"]))
    c2.metric("Total Depositado", formatar_brl(resumo["total_entradas"]))
    c3.metric("Rendimentos Estimados", formatar_brl(resumo["total_rendimentos"]))
    c4.metric("Usado na Válvula (Dívidas)", formatar_brl(resumo["total_resgates_valvula"]))

    st.divider()
    with st.form("form_arthur", clear_on_submit=True):
        st.subheader("Novo Movimento no Fundo Arthur")
        if modo_celular:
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
        else:
            col1, col2, col3, col4 = st.columns(4)
            data_art = col1.date_input("Data", value=date.today())
            tipo_art = col2.selectbox(
                "Tipo de Movimento",
                [
                    "Entrada (Pensão)",
                    "Entrada (Bolsa Família)",
                    "Entrada (Extra Arthur)",
                    "Resgate (Válvula Dívidas)",
                ],
            )
            origem_art = col3.text_input("Origem / Destino", placeholder="Ex: Pensão mensal, Quitação dívida urgente...")
            valor_art = col4.number_input("Valor (R$)", min_value=0.01, step=50.0, format="%.2f")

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
        st.subheader("Evolução Mensal com Rendimento CDI")
        st.dataframe(resumo["evolucao_mensal"], use_container_width=True, hide_index=True)

    df_art = repo.ler_aba_df("Fundo_Arthur")
    if not df_art.empty:
        st.subheader("Histórico Completo de Lançamentos")
        st.dataframe(df_art, use_container_width=True, hide_index=True)


# ==============================================================================
# PÁGINA 4: METAS E SONHOS
# ==============================================================================
elif pagina_selecionada == "🎯 Metas e Sonhos":
    st.header("🎯 Metas e Sonhos (Individuais e do Casal)")

    df_metas = repo.ler_aba_df("Metas_e_Sonhos")
    if not df_metas.empty:
        for _, row in df_metas.iterrows():
            alvo = parse_brl_float(row.get("Valor_Alvo", 0))
            guardado = parse_brl_float(row.get("Valor_Guardado", 0))
            pct = min(1.0, guardado / alvo) if alvo > 0 else 0.0
            with st.container(border=True):
                c1, c2, c3 = st.columns([3, 2, 2])
                c1.markdown(f"**{row['ID']} — {row['Nome_Meta_Sonho']}** ({row['Titular']} | {row['Horizonte']})")
                c2.write(f"Guardado: **{formatar_brl(guardado)}** de {formatar_brl(alvo)}")
                c3.write(f"Prazo estimado: **{row.get('Meses_Restantes', '-')} meses**")
                st.progress(pct)
    else:
        st.info("Nenhuma meta cadastrada ainda.")

    st.divider()
    tab_aporte, tab_nova_meta = st.tabs(["💰 Fazer Novo Aporte", "➕ Cadastrar Nova Meta / Sonho"])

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
                        st.success(f"Aporte registrado! Novo saldo guardado: {formatar_brl(novo_saldo)}")
                        st.rerun()
                    except Exception as e:
                        st.error(f"Erro ao registrar aporte: {e}")

    with tab_nova_meta:
        with st.form("form_nova_meta", clear_on_submit=True):
            c1, c2, c3 = st.columns(3)
            titular_m = c1.selectbox("Titular", ["Casal", "Daynna", "Mateus", "Arthur"])
            nome_m = c2.text_input("Nome da Meta / Sonho", placeholder="Ex: Reserva de Emergência, Viagem...")
            horizonte_m = c3.selectbox(
                "Horizonte",
                ["Curto Prazo (até 1 ano)", "Médio Prazo (1 a 3 anos)", "Longo Prazo (+3 anos)"],
            )

            c4, c5, c6 = st.columns(3)
            alvo_m = c4.number_input("Valor Alvo (R$)", min_value=1.0, step=100.0, format="%.2f")
            inicial_m = c5.number_input("Valor Já Guardado (R$)", min_value=0.0, value=0.0, step=50.0, format="%.2f")
            aporte_m = c6.number_input("Aporte Mensal Planejado (R$)", min_value=0.0, value=100.0, step=25.0, format="%.2f")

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
                        st.success(f"Meta {m_id} criada com sucesso!")
                        st.rerun()
                    except Exception as e:
                        st.error(f"Erro ao salvar meta: {e}")


# ==============================================================================
# PÁGINA 5: ATELIÊ (PRODUÇÃO & CAIXA OPERACIONAL + ATUALIZAÇÃO DE STATUS)
# ==============================================================================
elif pagina_selecionada == "✂️ Ateliê (Produção & Caixa)":
    st.header("✂️ Ateliê — Produção e Fluxo de Caixa")

    df_atl = repo.ler_aba_df("Atelie_Producao_Caixa")
    meses_atl = listar_meses_disponiveis(df_atl)
    mes_atl = st.selectbox("Mês de Referência do Ateliê", meses_atl)

    fecho = mod_atelie.calcular_fechamento_atelie(mes_atl)
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Faturamento Recebido", formatar_brl(fecho["faturamento_recebido"]))
    k2.metric("A Receber (no mês)", formatar_brl(fecho["faturamento_a_receber"]))
    k3.metric("Custos Fixos / Manutenção", formatar_brl(fecho["custos_fixos_manutencao"]))
    k4.metric("Pró-labore Liberado (Horas)", formatar_brl(fecho["salario_liberado"]), f"{fecho['pct_meta_horas']}% da meta")

    st.divider()

    qtd_pendentes_geral = 0
    if not df_atl.empty and "Status_Pagamento" in df_atl.columns:
        df_em_aberto = df_atl[df_atl["Status_Pagamento"].isin(["A Receber", "Pendente"])]
        qtd_pendentes_geral = len(df_em_aberto)
    else:
        df_em_aberto = pd.DataFrame()

    titulo_aba_baixa = (
        f"✅ Atualizar Status ({qtd_pendentes_geral} em aberto)"
        if qtd_pendentes_geral > 0
        else "✅ Atualizar Status (A Receber / Pendente)"
    )

    tab_novo_atl, tab_baixa_atl = st.tabs(["➕ Novo Lançamento", titulo_aba_baixa])

    if "atl_form_seq" not in st.session_state:
        st.session_state.atl_form_seq = 0
    seq = st.session_state.atl_form_seq

    with tab_novo_atl:
        with st.container(border=True):
            if modo_celular:
                c1, c2 = st.columns(2)
                data_a = c1.date_input("Data", value=date.today(), key=f"atl_data_{seq}")
                mov_a = c2.selectbox("Movimento", ["Entrada", "Saída"], key=f"atl_mov_{seq}")

                if mov_a == "Entrada":
                    opcoes_cat = ["Facção / Lote", "Conserto / Ajuste", "Sob Medida", "Outros Serviços"]
                    opcoes_status = ["Recebido", "A Receber"]
                    label_parte = "Contratante / Cliente"
                    placeholder_parte = "Ex: Loja X, Cliente Maria..."
                else:
                    opcoes_cat = ["Despesa Fixa / Manutenção", "Insumos / Aviamentos", "Embalagens / Frete", "Outros Custos"]
                    opcoes_status = ["Pago", "Pendente"]
                    label_parte = "Fornecedor / Destino"
                    placeholder_parte = "Ex: Armarinho, Energia, Manutenção..."

                c3, c4 = st.columns(2)
                cat_a = c3.selectbox("Categoria / Serviço", opcoes_cat, key=f"atl_cat_{mov_a}_{seq}")
                status_a = c4.selectbox("Status", opcoes_status, key=f"atl_st_{mov_a}_{seq}")

                cliente_a = st.text_input(label_parte, placeholder=placeholder_parte, key=f"atl_cli_{seq}")

                c5, c6 = st.columns(2)
                qtd_a = c5.number_input("Qtd de Peças", min_value=1.0, value=1.0, step=1.0, key=f"atl_qtd_{seq}")
                unit_a = c6.number_input("Valor Unitário (R$)", min_value=0.01, step=5.0, format="%.2f", key=f"atl_unit_{seq}")
                obs_a = st.text_input("Observação (opcional)", key=f"atl_obs_{seq}")
            else:
                c1, c2, c3, c4, c5 = st.columns([1.2, 1.1, 1.5, 1.8, 1.2])
                data_a = c1.date_input("Data", value=date.today(), key=f"atl_data_{seq}")
                mov_a = c2.selectbox("Movimento", ["Entrada", "Saída"], key=f"atl_mov_{seq}")

                if mov_a == "Entrada":
                    opcoes_cat = ["Facção / Lote", "Conserto / Ajuste", "Sob Medida", "Outros Serviços"]
                    opcoes_status = ["Recebido", "A Receber"]
                    label_parte = "Contratante / Cliente"
                    placeholder_parte = "Ex: Loja X, Cliente Maria..."
                else:
                    opcoes_cat = ["Despesa Fixa / Manutenção", "Insumos / Aviamentos", "Embalagens / Frete", "Outros Custos"]
                    opcoes_status = ["Pago", "Pendente"]
                    label_parte = "Fornecedor / Destino"
                    placeholder_parte = "Ex: Armarinho, Energia, Manutenção..."

                cat_a = c3.selectbox("Categoria / Serviço", opcoes_cat, key=f"atl_cat_{mov_a}_{seq}")
                cliente_a = c4.text_input(label_parte, placeholder=placeholder_parte, key=f"atl_cli_{seq}")
                status_a = c5.selectbox("Status", opcoes_status, key=f"atl_st_{mov_a}_{seq}")

                c6, c7, c8 = st.columns([1, 1, 2])
                qtd_a = c6.number_input("Quantidade de Peças", min_value=1.0, value=1.0, step=1.0, key=f"atl_qtd_{seq}")
                unit_a = c7.number_input("Valor Unitário (R$)", min_value=0.01, step=5.0, format="%.2f", key=f"atl_unit_{seq}")
                obs_a = c8.text_input("Observação (opcional)", key=f"atl_obs_{seq}")

            if st.button("💾 Registrar no Ateliê", type="primary", use_container_width=True, key=f"atl_btn_{seq}"):
                if not cliente_a.strip():
                    st.warning(f"Informe o {label_parte.lower()}.")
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
                        st.session_state.atl_form_seq += 1
                        st.success(f"Registro {atl_id} salvo no Ateliê!")
                        st.rerun()
                    except Exception as e:
                        st.error(f"Erro ao salvar no Ateliê: {e}")

    with tab_baixa_atl:
        if df_em_aberto.empty:
            st.info("Nenhum lançamento 'A Receber' ou 'Pendente' em aberto no momento.")
        else:
            total_a_receber_geral = sum(
                parse_brl_float(r["Valor_Total"])
                for _, r in df_em_aberto.iterrows()
                if str(r.get("Status_Pagamento", "")).strip() == "A Receber"
            )
            total_pendente_geral = sum(
                parse_brl_float(r["Valor_Total"])
                for _, r in df_em_aberto.iterrows()
                if str(r.get("Status_Pagamento", "")).strip() == "Pendente"
            )

            b1, b2 = st.columns(2)
            b1.metric("Total A Receber (Geral)", formatar_brl(total_a_receber_geral))
            b2.metric("Total Saídas Pendentes (Geral)", formatar_brl(total_pendente_geral))

            mapa_abertos = {}
            for _, r in df_em_aberto.iterrows():
                rotulo = (
                    f"{r['ID']} | {r['Data']} | {r['Contratante_Cliente']} "
                    f"({r['Categoria_Servico']}) — {r['Valor_Total']} [{r['Status_Pagamento']}]"
                )
                mapa_abertos[rotulo] = r

            item_escolhido = st.selectbox("Selecione o Lançamento para Atualizar", list(mapa_abertos.keys()))
            reg_sel = mapa_abertos[item_escolhido]
            mov_reg = str(reg_sel.get("Movimento", "Entrada")).strip()

            with st.form("form_atualizar_status_atelie"):
                if mov_reg == "Entrada":
                    novo_status_sel = st.selectbox("Novo Status", ["Recebido", "A Receber"])
                else:
                    novo_status_sel = st.selectbox("Novo Status", ["Pago", "Pendente"])

                atualizar_data = st.checkbox(
                    "Atualizar a data para o dia em que o dinheiro entrou/saiu do caixa (entra no fechamento do mês atual)",
                    value=True,
                )
                c_dt, c_ob = st.columns([1, 2])
                data_baixa = c_dt.date_input("Data do Recebimento / Pagamento", value=date.today())
                obs_baixa = c_ob.text_input(
                    "Observação da baixa (opcional)",
                    placeholder="Ex: Pago via Pix, Recebido na entrega...",
                )

                if st.form_submit_button("✅ Confirmar Atualização de Status", type="primary", use_container_width=True):
                    try:
                        mod_atelie.atualizar_status_atelie(
                            atl_id=str(reg_sel["ID"]).strip(),
                            novo_status=novo_status_sel,
                            data_efetiva=data_baixa if atualizar_data else None,
                            observacao_extra=obs_baixa,
                        )
                        st.success(f"Status de {reg_sel['ID']} atualizado para '{novo_status_sel}'!")
                        st.rerun()
                    except Exception as e:
                        st.error(f"Erro ao atualizar status: {e}")

    if not df_atl.empty:
        st.subheader(f"Movimentações do Ateliê em {mes_atl}")
        df_atl_mes = df_atl[df_atl["Mes_Ref"] == mes_atl]
        if df_atl_mes.empty:
            st.info("Nenhuma movimentação no Ateliê neste mês.")
        elif modo_celular:
            for _, r in df_atl_mes.iloc[::-1].iterrows():
                icone = "🟢" if r.get("Movimento") == "Entrada" else "🔴"
                with st.container(border=True):
                    st.markdown(f"{icone} **{r.get('Contratante_Cliente', '')}** — **{r.get('Valor_Total', '')}** ({r.get('Status_Pagamento', '')})")
                    st.caption(f"{r.get('Data', '')} • {r.get('Categoria_Servico', '')} • {r.get('Qtd_Pecas', '')} pç × {r.get('Valor_Unitario', '')}")
        else:
            st.dataframe(df_atl_mes, use_container_width=True, hide_index=True)


# ==============================================================================
# PÁGINA 6 (ADMIN): PONTO DIÁRIO E FECHAMENTO SALARIAL
# ==============================================================================
elif pagina_selecionada == "🔐 Admin: Ponto & Fechamento":
    st.header("🔐 Administração — Ponto Diário e Fechamento do Ateliê")

    df_equipe = repo.ler_aba_df("Admin_Equipe")
    df_ponto = repo.ler_aba_df("Admin_Ponto_Diario")
    nomes_colab = df_equipe["Nome"].tolist() if not df_equipe.empty else ["Daynna"]

    with st.container(border=True):
        st.subheader("⏱️ Lançar Ponto Diário (Cálculo Automático)")

        c1, c2, c3 = st.columns([2, 2, 2])
        data_p = c1.date_input("Data do Ponto", value=date.today())
        colab_p = c2.selectbox("Colaborador", nomes_colab)

        jornada_sugerida = 8.0
        if not df_equipe.empty:
            linha_colab = df_equipe[df_equipe["Nome"] == colab_p]
            if not linha_colab.empty:
                meta_m = parse_brl_float(linha_colab.iloc[0]["Meta_Horas_Mes"])
                if meta_m > 0:
                    jornada_sugerida = round(meta_m / 22.0, 2)

        jornada_dia = c3.number_input(
            "Jornada Diária Padrão (h)",
            min_value=1.0,
            max_value=12.0,
            value=jornada_sugerida,
            step=0.5,
            help="Acima desta carga horária no dia, o excedente entra automaticamente como Hora Extra.",
        )

        teve_almoco = st.checkbox("Teve parada para almoço?", value=True)

        if teve_almoco:
            if modo_celular:
                h1, h2 = st.columns(2)
                ent_p = h1.time_input("1. Entrada", value=time(8, 0), step=300)
                alm_sai_p = h2.time_input("2. Parada Almoço", value=time(11, 0), step=300)
                h3, h4 = st.columns(2)
                alm_vol_p = h3.time_input("3. Volta Almoço", value=time(12, 0), step=300)
                sai_p = h4.time_input("4. Saída Final", value=time(17, 0), step=300)
            else:
                h1, h2, h3, h4 = st.columns(4)
                ent_p = h1.time_input("1. Entrada", value=time(8, 0), step=300)
                alm_sai_p = h2.time_input("2. Parada Almoço", value=time(11, 0), step=300)
                alm_vol_p = h3.time_input("3. Volta Almoço", value=time(12, 0), step=300)
                sai_p = h4.time_input("4. Saída Final", value=time(17, 0), step=300)
        else:
            h1, h2 = st.columns(2)
            ent_p = h1.time_input("1. Entrada", value=time(8, 0), step=300)
            sai_p = h2.time_input("2. Saída Final", value=time(12, 0), step=300)
            alm_sai_p = None
            alm_vol_p = None

        obs_p = st.text_input("Observação do dia (opcional)", placeholder="Ex: Entrega de lote urgente, saída médica...")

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
            m1.metric("Intervalo de Almoço", previa["almoco_hm"])
            m2.metric("Total Trabalhado", previa["total_hm"], f"{previa['total_horas']:.2f} h")
            m3.metric("Horas Normais", f"{previa['horas_normais']:.2f} h")
            m4.metric("Horas Extras", f"{previa['horas_extras']:.2f} h")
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
                    f"Ponto registrado! Total: {resumo_salvo['total_hm']} "
                    f"({resumo_salvo['horas_normais']:.2f}h normais + {resumo_salvo['horas_extras']:.2f}h extras)."
                )
                st.rerun()
            except Exception as e:
                st.error(f"Erro ao lançar ponto: {e}")

    st.divider()
    st.subheader("Simulador e Auditoria de Fechamento Mensal")
    meses_fecho = listar_meses_disponiveis(df_ponto)
    c_m1, c_m2, c_m3 = st.columns(3)
    mes_fecho = c_m1.selectbox("Mês para Apuração", meses_fecho)
    colab_fecho = c_m2.selectbox("Colaborador Apurado", nomes_colab)
    reserva_ant = c_m3.number_input("Reserva do Ateliê Acumulada Anterior (R$)", min_value=0.0, value=0.0, step=100.0)

    resultado = mod_atelie.calcular_fechamento_atelie(mes_fecho, colab_fecho, reserva_ant)
    r1, r2, r3, r4 = st.columns(4)
    r1.metric("Horas Normais", f"{resultado['horas_normais']} h ({resultado['pct_meta_horas']}%)")
    r2.metric("Teto Proporcional", formatar_brl(resultado["teto_salario_proporcional"]))
    r3.metric("Salário Liberado", formatar_brl(resultado["salario_liberado"]))
    r4.metric(
        "Hora Extra Liberada",
        formatar_brl(resultado["pagamento_hora_extra_liberado"]),
        "Liberada" if resultado["pode_pagar_hora_extra"] else "Bloqueada (Meta/Reserva)",
    )

    if not df_ponto.empty:
        st.subheader(f"Registros de Ponto em {mes_fecho}")
        df_p_exibir = df_ponto[df_ponto["Mes_Ref"] == mes_fecho]
        if df_p_exibir.empty:
            st.info("Nenhum ponto registrado para este mês ainda.")
        else:
            st.dataframe(df_p_exibir, use_container_width=True, hide_index=True)


# ==============================================================================
# PÁGINA 7 (ADMIN): REGRAS, EQUIPE E BLOQUEIO DE MESES
# ==============================================================================
elif pagina_selecionada == "⚙️ Admin: Regras, Equipe & Meses":
    st.header("⚙️ Administração — Parâmetros, Equipe e Trava de Meses")

    tab_cfg, tab_eq, tab_mes = st.tabs(["📐 Parâmetros (Admin_Config)", "👥 Equipe (Admin_Equipe)", "🔒 Fechamento de Meses"])

    with tab_cfg:
        df_cfg = repo.ler_aba_df("Admin_Config")
        st.dataframe(df_cfg, use_container_width=True, hide_index=True)

        if not df_cfg.empty:
            with st.form("form_editar_config"):
                st.subheader("Alterar Parâmetro do Sistema")
                chave_sel = st.selectbox("Chave do Parâmetro", df_cfg["Chave_Sistema"].tolist())
                novo_val_cfg = st.text_input("Novo Valor (use número com ponto ou texto exato)")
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
            c1, c2, c3 = st.columns(3)
            nome_c = c1.text_input("Nome")
            cargo_c = c2.text_input("Cargo / Função")
            regime_c = c3.selectbox("Regime", ["Pró-labore", "CLT", "Diária", "Por Hora"])

            c4, c5 = st.columns(2)
            meta_h_c = c4.number_input("Meta de Horas/Mês", min_value=1.0, value=176.0, step=4.0)
            base_m_c = c5.number_input("Valor Base Mensal (R$)", min_value=1.0, value=1621.0, step=50.0)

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