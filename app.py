from datetime import date, datetime, time, timedelta
import time as time_mod
import streamlit as st
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from gspread.exceptions import APIError

from conexao_sheets import PlanilhaFinanceiraRepo, parse_brl_float
from modulo_casa_dividas import ModuloCasaDividas
from modulo_arthur_metas import ModuloArthurMetas
from modulo_atelie_admin import (
    CATEGORIAS_INSUMO_OPCOES,
    ModuloAtelieAdmin,
    STATUS_PRODUCAO_OPCOES,
    UNIDADES_INSUMO_OPCOES,
    calcular_jornada_diaria,
)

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

    orig_ler_aba_df = repo.ler_aba_df
    orig_atualizar_celulas = repo.atualizar_celulas_linha

    @st.cache_data(ttl=60, show_spinner=False)
    def ler_aba_df_cache(nome_aba: str) -> pd.DataFrame:
        for tentativa in range(3):
            try:
                return orig_ler_aba_df(nome_aba)
            except APIError as erro_api:
                if "429" in str(erro_api) and tentativa < 2:
                    time_mod.sleep(2.5 * (tentativa + 1))
                    continue
                raise

    def ler_aba_df_seguro(nome_aba: str) -> pd.DataFrame:
        return ler_aba_df_cache(nome_aba).copy()

    def atualizar_celulas_com_invalidation(*args, **kwargs):
        res = orig_atualizar_celulas(*args, **kwargs)
        ler_aba_df_cache.clear()
        return res

    repo.ler_aba_df = ler_aba_df_seguro
    repo.atualizar_celulas_linha = atualizar_celulas_com_invalidation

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


def formatar_data_br(data_str: str) -> str:
    s = str(data_str).strip()[:10]
    if len(s) == 10 and s[4] == "-" and s[7] == "-":
        return f"{s[8:10]}/{s[5:7]}/{s[0:4]}"
    return s if s else "-"


def parse_data_segura(data_str: str):
    s = str(data_str).strip()[:10]
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except Exception:
            continue
    return None


def listar_meses_disponiveis(*dfs) -> list:
    base = ["2026-12", "2027-01", "2027-02", "2027-03"]
    for df in dfs:
        if df is not None and not df.empty and "Mes_Ref" in df.columns:
            for m in sorted(df["Mes_Ref"].dropna().unique().tolist(), reverse=True):
                m_str = str(m).strip()[:7]
                if m_str and m_str not in base:
                    base.insert(0, m_str)
    return base


def listar_colaboradores_ativos(df_equipe: pd.DataFrame) -> list:
    if df_equipe is None or df_equipe.empty or "Nome" not in df_equipe.columns:
        return ["Daynna"]
    if "Status" in df_equipe.columns:
        ativos = df_equipe[df_equipe["Status"].astype(str).str.strip() == "Ativo"]["Nome"].tolist()
        ativos = [str(n).strip() for n in ativos if str(n).strip()]
        if ativos:
            return ativos
    todos = [str(n).strip() for n in df_equipe["Nome"].tolist() if str(n).strip()]
    return todos if todos else ["Daynna"]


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
    "📊 Admin: Indicadores, Estoque & Auditoria",
    "🔐 Admin: Ponto & Fechamento",
    "⚙️ Admin: Regras, Equipe & Meses",
]

opcoes_menu = paginas_publicas + (paginas_admin if st.session_state.admin_autenticado else [])
pagina_selecionada = st.sidebar.radio("Navegação", opcoes_menu)

st.sidebar.divider()
if st.sidebar.button("🔄 Atualizar Dados da Planilha", use_container_width=True):
    st.cache_data.clear()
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
# PÁGINA 5: ATELIÊ (PRODUÇÃO, ENCOMENDAS, PRODUTIVIDADE & CAIXA)
# ==============================================================================
elif pagina_selecionada == "✂️ Ateliê (Produção & Caixa)":
    st.header("✂️ Ateliê — Produção, Encomendas & Caixa")

    with st.expander("📖 Legenda e Guia Rápido de Lançamento (Clique para ver exemplos)", expanded=False):
        st.markdown(
            """
            **1. Regra de Ouro:** todo pedido deve ser lançado **no dia em que a encomenda chega**, separando o **Dinheiro** (caixa) da **Costura** (andamento da peça):
            * **Status Financeiro:** `Recebido` (dinheiro já entrou no caixa) | `A Receber` (cliente vai pagar na entrega/prazo) | `Pago` / `Pendente` (saídas e compras).
            * **Data de Pagamento:** preenche automaticamente na data quando já entrou/saiu; se ficar a prazo (`A Receber` / `Pendente`), informa a data prevista de pagamento (e atualiza na baixa financeira quando o dinheiro cair).
            * **Status da Encomenda:** `A Fazer` (na fila) $\\rightarrow$ `Em Produção` (costurando) $\\rightarrow$ `Pronta (Aguardando Retirada)` $\\rightarrow$ `Entregue`.
            """
        )
        df_guia = pd.DataFrame(
            [
                {
                    "Situação no Ateliê": "Encomenda paga adiantada (Pix/dinheiro) antes de costurar",
                    "Data Lançamento": "Hoje",
                    "Prazo Entrega": "Data combinada",
                    "Status Financeiro": "Recebido",
                    "Status Encomenda": "A Fazer",
                },
                {
                    "Situação no Ateliê": "Encomenda para pagar somente quando buscar",
                    "Data Lançamento": "Hoje",
                    "Prazo Entrega": "Data combinada",
                    "Status Financeiro": "A Receber",
                    "Status Encomenda": "A Fazer",
                },
                {
                    "Situação no Ateliê": "Peça ficou pronta, avisou cliente, aguardando buscar",
                    "Data Lançamento": "Mantém",
                    "Prazo Entrega": "Data combinada",
                    "Status Financeiro": "A Receber",
                    "Status Encomenda": "Pronta (Aguardando Retirada)",
                },
                {
                    "Situação no Ateliê": "Cliente buscou e pagou na hora",
                    "Data Lançamento": "Hoje (se entrou hoje)",
                    "Prazo Entrega": "Data combinada",
                    "Status Financeiro": "Recebido",
                    "Status Encomenda": "Entregue",
                },
                {
                    "Situação no Ateliê": "Lote entregue para loja parceira (paga no mês seguinte)",
                    "Data Lançamento": "Data do pedido",
                    "Prazo Entrega": "Data entrega",
                    "Status Financeiro": "A Receber",
                    "Status Encomenda": "Entregue",
                },
                {
                    "Situação no Ateliê": "Compra de linhas/aviamentos ou conta fixa (Saída)",
                    "Data Lançamento": "Hoje",
                    "Prazo Entrega": "-",
                    "Status Financeiro": "Pago ou Pendente",
                    "Status Encomenda": "-",
                },
            ]
        )
        st.dataframe(df_guia, use_container_width=True, hide_index=True)

    df_atl = repo.ler_aba_df("Atelie_Producao_Caixa")
    df_equipe = repo.ler_aba_df("Admin_Equipe")
    nomes_ativos = listar_colaboradores_ativos(df_equipe)

    meses_atl = listar_meses_disponiveis(df_atl)
    c_top1, c_top2 = st.columns([1, 1])
    mes_atl = c_top1.selectbox("Mês de Referência do Ateliê", meses_atl)
    colab_prod = c_top2.selectbox("Funcionária (Indicador de Produtividade)", nomes_ativos)

    fecho = mod_atelie.calcular_fechamento_atelie(mes_atl, colaborador=colab_prod)
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Faturamento Recebido", formatar_brl(fecho["faturamento_recebido"]))
    k2.metric("A Receber (no mês)", formatar_brl(fecho["faturamento_a_receber"]))
    k3.metric("Custos Fixos / Manutenção", formatar_brl(fecho["custos_fixos_manutencao"]))
    k4.metric(
        "Pró-labore Liberado (Horas)",
        formatar_brl(fecho["salario_liberado"]),
        f"Já retirado: {formatar_brl(fecho.get('retiradas_semanais_pagas', 0.0))}"
        if fecho.get("retiradas_semanais_pagas", 0.0) > 0
        else f"{fecho['pct_meta_horas']}% da meta",
    )

    prod = mod_atelie.calcular_produtividade_equipe(mes_atl, colab_prod)
    p1, p2, p3, p4 = st.columns(4)
    p1.metric(
        f"Peças Concluídas ({colab_prod})",
        f"{prod['pecas_concluidas']:g} pç",
        f"Produzido: {formatar_brl(prod['valor_produzido'])}",
    )
    p2.metric(
        "Dias Trabalhados",
        f"{prod['dias_trabalhados']} dias",
        f"Base: {prod['origem_dias']}",
    )
    p3.metric(
        "Média Diária (Peças)",
        f"{prod['media_pecas_dia']:.2f} pç/dia",
        f"Ritmo: {prod['pecas_por_hora']:.2f} pç/hora",
    )
    p4.metric(
        "Média Diária (Valor)",
        formatar_brl(prod["media_valor_dia"]),
        f"{prod['pct_meta_diaria']}% da meta ({formatar_brl(prod['meta_diaria_ref'])})",
    )

    st.divider()

    if not df_atl.empty:
        df_entradas = df_atl[df_atl["Movimento"].astype(str).str.strip() == "Entrada"].copy()
        if "Status_Producao" in df_entradas.columns:
            df_encomendas_abertas = df_entradas[
                df_entradas["Status_Producao"].astype(str).str.strip().isin(
                    ["A Fazer", "Em Produção", "Pronta (Aguardando Retirada)"]
                )
            ].copy()
        else:
            df_encomendas_abertas = pd.DataFrame()

        df_fin_aberto = df_atl[
            df_atl["Status_Pagamento"].astype(str).str.strip().isin(["A Receber", "Pendente"])
        ].copy()
    else:
        df_entradas = pd.DataFrame()
        df_encomendas_abertas = pd.DataFrame()
        df_fin_aberto = pd.DataFrame()

    titulo_tab_enc = (
        f"📦 Encomendas, Prazos & WhatsApp ({len(df_encomendas_abertas)})"
        if len(df_encomendas_abertas) > 0
        else "📦 Encomendas, Prazos & WhatsApp"
    )
    titulo_tab_fin = (
        f"💰 Baixa Financeira ({len(df_fin_aberto)} em aberto)"
        if len(df_fin_aberto) > 0
        else "💰 Baixa Financeira (A Receber / Pendente)"
    )

    if st.session_state.admin_autenticado:
        tab_novo_atl, tab_enc_atl, tab_baixa_atl, tab_sem_atl = st.tabs(
            ["➕ Novo Lançamento", titulo_tab_enc, titulo_tab_fin, "📅 Relatório Semanal (WhatsApp)"]
        )
    else:
        tab_novo_atl, tab_enc_atl, tab_baixa_atl = st.tabs(
            ["➕ Novo Lançamento", titulo_tab_enc, titulo_tab_fin]
        )
        tab_sem_atl = None

    if "atl_form_seq" not in st.session_state:
        st.session_state.atl_form_seq = 0
    seq = st.session_state.atl_form_seq

    # --------------------------------------------------------------------------
    # SUB-ABA 1: NOVO LANÇAMENTO (ENTRADA / ENCOMENDA OU SAÍDA)
    # --------------------------------------------------------------------------
    with tab_novo_atl:
        with st.container(border=True):
            if modo_celular:
                c1, c2 = st.columns(2)
                data_a = c1.date_input(
                    "Data do Lançamento",
                    value=date.today(),
                    help="Data em que o pedido chegou ou o gasto ocorreu.",
                    key=f"atl_data_{seq}",
                )
                mov_a = c2.selectbox(
                    "Movimento",
                    ["Entrada", "Saída"],
                    help="Entrada = pedido/serviço de cliente | Saída = compra de material ou conta.",
                    key=f"atl_mov_{seq}",
                )

                if mov_a == "Entrada":
                    opcoes_cat = ["Facção / Lote", "Conserto / Ajuste", "Sob Medida", "Outros Serviços"]
                    opcoes_status = ["A Receber", "Recebido"]
                    label_parte = "Contratante / Cliente"
                    placeholder_parte = "Ex: Loja X, Cliente Maria..."
                else:
                    opcoes_cat = ["Despesa Fixa / Manutenção", "Insumos / Aviamentos", "Embalagens / Frete", "Retirada Semanal / Pró-labore", "Outros Custos"]
                    opcoes_status = ["Pago", "Pendente"]
                    label_parte = "Fornecedor / Destino"
                    placeholder_parte = "Ex: Armarinho, Energia, Daynna..."

                c3, c4 = st.columns(2)
                cat_a = c3.selectbox("Categoria / Serviço", opcoes_cat, key=f"atl_cat_{mov_a}_{seq}")
                status_a = c4.selectbox(
                    "Status Financeiro",
                    opcoes_status,
                    help="Recebido/Pago = já entrou ou saiu do caixa | A Receber/Pendente = ainda vai acontecer.",
                    key=f"atl_st_{mov_a}_{seq}",
                )

                cliente_a = st.text_input(label_parte, placeholder=placeholder_parte, key=f"atl_cli_{seq}")

                if mov_a == "Entrada":
                    c_e1, c_e2 = st.columns(2)
                    data_entrega_a = c_e1.date_input(
                        "Prazo de Entrega",
                        value=date.today(),
                        help="Data prometida para entregar ou retirar o pedido.",
                        key=f"atl_ent_{seq}",
                    )
                    prod_a = c_e2.selectbox(
                        "Status da Encomenda",
                        STATUS_PRODUCAO_OPCOES,
                        help="A Fazer = na fila | Em Produção = costurando | Pronta = aguardando cliente | Entregue = finalizada.",
                        key=f"atl_prod_{seq}",
                    )
                    resp_a = st.selectbox(
                        "Responsável pela Produção",
                        nomes_ativos,
                        help="Funcionária que executará o pedido (usado na média diária de peças).",
                        key=f"atl_resp_{seq}",
                    )
                else:
                    data_entrega_a = None
                    prod_a = "-"
                    resp_a = "-"

                c_pg1, c_pg2 = st.columns(2)
                tem_data_pgto_a = c_pg1.checkbox(
                    "Informar Data de Pagamento",
                    value=(status_a in ("Recebido", "Pago")),
                    key=f"atl_has_pgto_{mov_a}_{seq}",
                )
                data_pgto_a = (
                    c_pg2.date_input(
                        "Data / Previsão de Pagamento",
                        value=data_a,
                        help="Data em que o dinheiro entrou/saiu ou data combinada de pagamento (ex.: outro mês).",
                        key=f"atl_dt_pgto_{mov_a}_{seq}",
                    )
                    if tem_data_pgto_a
                    else None
                )

                c5, c6 = st.columns(2)
                qtd_a = c5.number_input("Qtd de Peças", min_value=1.0, value=1.0, step=1.0, key=f"atl_qtd_{seq}")
                unit_a = c6.number_input("Valor Unitário (R$)", min_value=0.01, step=5.0, format="%.2f", key=f"atl_unit_{seq}")
                obs_a = st.text_input("Observação / Detalhes da Peça", placeholder="Ex: Barra de calça jeans, zíper...", key=f"atl_obs_{seq}")
            else:
                c1, c2, c3, c4, c5 = st.columns([1.2, 1.1, 1.5, 1.8, 1.2])
                data_a = c1.date_input(
                    "Data Lançamento",
                    value=date.today(),
                    help="Data em que o pedido chegou ou o gasto ocorreu.",
                    key=f"atl_data_{seq}",
                )
                mov_a = c2.selectbox(
                    "Movimento",
                    ["Entrada", "Saída"],
                    help="Entrada = pedido/serviço de cliente | Saída = compra de material ou conta.",
                    key=f"atl_mov_{seq}",
                )

                if mov_a == "Entrada":
                    opcoes_cat = ["Facção / Lote", "Conserto / Ajuste", "Sob Medida", "Outros Serviços"]
                    opcoes_status = ["A Receber", "Recebido"]
                    label_parte = "Contratante / Cliente"
                    placeholder_parte = "Ex: Loja X, Cliente Maria..."
                else:
                    opcoes_cat = ["Despesa Fixa / Manutenção", "Insumos / Aviamentos", "Embalagens / Frete", "Retirada Semanal / Pró-labore", "Outros Custos"]
                    opcoes_status = ["Pago", "Pendente"]
                    label_parte = "Fornecedor / Destino"
                    placeholder_parte = "Ex: Armarinho, Energia, Daynna..."

                cat_a = c3.selectbox("Categoria / Serviço", opcoes_cat, key=f"atl_cat_{mov_a}_{seq}")
                cliente_a = c4.text_input(label_parte, placeholder=placeholder_parte, key=f"atl_cli_{seq}")
                status_a = c5.selectbox(
                    "Status Financeiro",
                    opcoes_status,
                    help="Recebido/Pago = já entrou ou saiu do caixa | A Receber/Pendente = ainda vai acontecer.",
                    key=f"atl_st_{mov_a}_{seq}",
                )

                if mov_a == "Entrada":
                    ce1, ce2, ce3, ce4 = st.columns([1.1, 1.5, 1.2, 1.4])
                    data_entrega_a = ce1.date_input(
                        "Prazo de Entrega",
                        value=date.today(),
                        help="Data prometida para entregar ou retirar o pedido.",
                        key=f"atl_ent_{seq}",
                    )
                    prod_a = ce2.selectbox(
                        "Status da Encomenda",
                        STATUS_PRODUCAO_OPCOES,
                        help="A Fazer = na fila | Em Produção = costurando | Pronta = aguardando cliente | Entregue = finalizada.",
                        key=f"atl_prod_{seq}",
                    )
                    resp_a = ce3.selectbox(
                        "Responsável Produção",
                        nomes_ativos,
                        help="Funcionária que executará o pedido (usado na média diária de peças).",
                        key=f"atl_resp_{seq}",
                    )
                    data_pgto_a = ce4.date_input(
                        "Data / Previsão Pagamento",
                        value=data_a,
                        help="Data em que o pagamento ocorreu ou está previsto (ex.: outro mês).",
                        key=f"atl_dt_pgto_{mov_a}_{seq}",
                    )
                else:
                    data_entrega_a = None
                    prod_a = "-"
                    resp_a = "-"
                    _, c_pg_s = st.columns([2.8, 1.4])
                    data_pgto_a = c_pg_s.date_input(
                        "Data / Previsão Pagamento",
                        value=data_a,
                        help="Data do pagamento efetuado ou vencimento previsto.",
                        key=f"atl_dt_pgto_{mov_a}_{seq}",
                    )

                c6, c7, c8 = st.columns([1, 1, 2.2])
                qtd_a = c6.number_input("Quantidade de Peças", min_value=1.0, value=1.0, step=1.0, key=f"atl_qtd_{seq}")
                unit_a = c7.number_input("Valor Unitário (R$)", min_value=0.01, step=5.0, format="%.2f", key=f"atl_unit_{seq}")
                obs_a = c8.text_input("Observação / Detalhes da Peça", placeholder="Ex: Barra de calça, ajuste cintura...", key=f"atl_obs_{seq}")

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
                            data_entrega=data_entrega_a,
                            status_producao=prod_a,
                            responsavel_producao=resp_a,
                            data_pagamento=data_pgto_a,
                        )
                        st.session_state.atl_form_seq += 1
                        st.success(f"Registro {atl_id} salvo no Ateliê!")
                        st.rerun()
                    except Exception as e:
                        st.error(f"Erro ao salvar no Ateliê: {e}")

    # --------------------------------------------------------------------------
    # SUB-ABA 2: ENCOMENDAS, PRAZOS & GERADOR DE MENSAGEM WHATSAPP
    # --------------------------------------------------------------------------
    with tab_enc_atl:
        hoje = date.today()
        if df_encomendas_abertas.empty:
            st.success("Nenhuma encomenda pendente na fila no momento!")
        else:
            atrasadas = 0
            entregas_hoje = 0
            prontas_retirada = 0
            pecas_fila_total = 0.0

            linhas_radar = []
            for _, r in df_encomendas_abertas.iterrows():
                st_p = str(r.get("Status_Producao", "A Fazer")).strip()
                dt_ent = parse_data_segura(r.get("Data_Entrega", ""))
                qtd_p = parse_brl_float(r.get("Qtd_Pecas", 0))
                pecas_fila_total += qtd_p

                if st_p == "Pronta (Aguardando Retirada)":
                    prontas_retirada += 1
                    alerta = "✅ Pronta p/ Retirada"
                    ordem_urgencia = 2
                elif dt_ent is not None and dt_ent < hoje:
                    atrasadas += 1
                    dias_atr = (hoje - dt_ent).days
                    alerta = f"🔴 Atrasado ({dias_atr}d)"
                    ordem_urgencia = 0
                elif dt_ent is not None and dt_ent == hoje:
                    entregas_hoje += 1
                    alerta = "🟠 Entrega Hoje"
                    ordem_urgencia = 1
                elif dt_ent is not None and (dt_ent - hoje).days <= 3:
                    dias_f = (dt_ent - hoje).days
                    alerta = f"🟡 Em {dias_f} dia(s)"
                    ordem_urgencia = 3
                else:
                    alerta = "🟢 No Prazo"
                    ordem_urgencia = 4

                linhas_radar.append(
                    {
                        "_ordem": ordem_urgencia,
                        "_dt_sort": str(r.get("Data_Entrega", "9999-12-31")),
                        "Prazo": alerta,
                        "Entrega": formatar_data_br(r.get("Data_Entrega", "")),
                        "Pgto": formatar_data_br(r.get("Data_Pagamento", "")),
                        "ID": r.get("ID", ""),
                        "Cliente": r.get("Contratante_Cliente", ""),
                        "Serviço": r.get("Categoria_Servico", ""),
                        "Peças": int(qtd_p) if qtd_p.is_integer() else qtd_p,
                        "Total": r.get("Valor_Total", ""),
                        "Encomenda": st_p,
                        "Financeiro": r.get("Status_Pagamento", ""),
                        "Responsável": r.get("Responsavel_Producao", ""),
                    }
                )

            df_radar = pd.DataFrame(linhas_radar).sort_values(["_ordem", "_dt_sort"])

            r1, r2, r3, r4 = st.columns(4)
            r1.metric("Peças na Fila", f"{pecas_fila_total:g} pç", f"{len(df_radar)} pedido(s)")
            r2.metric("Atrasadas", atrasadas)
            r3.metric("Entregas Hoje", entregas_hoje)
            r4.metric("Prontas p/ Retirada", prontas_retirada)

            if modo_celular:
                for _, item in df_radar.iterrows():
                    with st.container(border=True):
                        st.markdown(f"**{item['Prazo']}** — **{item['Cliente']}** ({item['Peças']} pç)")
                        st.caption(
                            f"{item['ID']} • Entrega: {item['Entrega']} • Pgto: {item['Pgto']} • {item['Serviço']} • "
                            f"{item['Encomenda']} • {item['Financeiro']} ({item['Total']}) • Resp: {item['Responsável']}"
                        )
            else:
                st.dataframe(
                    df_radar.drop(columns=["_ordem", "_dt_sort"]),
                    use_container_width=True,
                    hide_index=True,
                )

            st.divider()
            st.subheader("🔄 Atualizar Andamento da Encomenda")
            mapa_enc = {
                f"{r['ID']} | Entrega {formatar_data_br(r.get('Data_Entrega', ''))} | {r['Contratante_Cliente']} ({r['Qtd_Pecas']} pç) — [{r.get('Status_Producao', 'A Fazer')}]": r
                for _, r in df_encomendas_abertas.iterrows()
            }
            enc_escolhida = st.selectbox("Selecione a Encomenda", list(mapa_enc.keys()), key="sel_enc_upd")
            reg_enc = mapa_enc[enc_escolhida]

            st_prod_atual = str(reg_enc.get("Status_Producao", "A Fazer")).strip()
            idx_prod = STATUS_PRODUCAO_OPCOES.index(st_prod_atual) if st_prod_atual in STATUS_PRODUCAO_OPCOES else 0

            st_fin_atual = str(reg_enc.get("Status_Pagamento", "A Receber")).strip()
            op_fin_enc = ["A Receber", "Recebido"]
            idx_fin = op_fin_enc.index(st_fin_atual) if st_fin_atual in op_fin_enc else 0

            resp_atual = str(reg_enc.get("Responsavel_Producao", "")).strip()
            idx_resp = nomes_ativos.index(resp_atual) if resp_atual in nomes_ativos else 0
            dt_pgto_enc_atual = parse_data_segura(reg_enc.get("Data_Pagamento", "")) or date.today()

            with st.form("form_atualizar_encomenda"):
                ce_1, ce_2, ce_3, ce_4 = st.columns(4)
                novo_st_prod = ce_1.selectbox("Status da Encomenda", STATUS_PRODUCAO_OPCOES, index=idx_prod)
                novo_st_fin = ce_2.selectbox("Status Financeiro", op_fin_enc, index=idx_fin)
                novo_resp = ce_3.selectbox("Responsável", nomes_ativos, index=idx_resp)
                nova_dt_pgto_enc = ce_4.date_input("Data / Previsão Pgto", value=dt_pgto_enc_atual)

                atualizar_dt_caixa = st.checkbox(
                    "Atualizar data de conclusão para hoje ao marcar como Pronta/Entregue",
                    value=True,
                )
                obs_enc = st.text_input("Observação (opcional)", placeholder="Ex: Cliente avisado no WhatsApp...")

                if st.form_submit_button("✅ Salvar Atualização da Encomenda", type="primary", use_container_width=True):
                    try:
                        mod_atelie.atualizar_status_atelie(
                            atl_id=str(reg_enc["ID"]).strip(),
                            novo_status=novo_st_fin,
                            data_efetiva=date.today() if atualizar_dt_caixa else None,
                            observacao_extra=obs_enc,
                            novo_status_producao=novo_st_prod,
                            novo_responsavel=novo_resp,
                            data_pagamento=nova_dt_pgto_enc,
                        )
                        st.success(f"Encomenda {reg_enc['ID']} atualizada ({novo_st_prod} | {novo_st_fin})!")
                        st.rerun()
                    except Exception as e:
                        st.error(f"Erro ao atualizar encomenda: {e}")

        if not df_entradas.empty:
            st.divider()
            st.subheader("📲 Gerador de Mensagem Pronta (WhatsApp)")
            tipo_msg = st.radio(
                "Modelo de Mensagem",
                ["👤 Aviso / Lembrete para Cliente", "📋 Resumo Diário de Produção (Daynna)"],
                horizontal=True,
            )

            if tipo_msg == "👤 Aviso / Lembrete para Cliente":
                df_msg_pool = df_encomendas_abertas if not df_encomendas_abertas.empty else df_entradas.iloc[::-1]
                mapa_msg = {
                    f"{r['ID']} | {r['Contratante_Cliente']} — {r['Categoria_Servico']} (Entrega: {formatar_data_br(r.get('Data_Entrega', ''))})": r
                    for _, r in df_msg_pool.iterrows()
                }
                ped_msg_key = st.selectbox("Escolha o Pedido", list(mapa_msg.keys()), key="sel_msg_cli")
                r_m = mapa_msg[ped_msg_key]

                cliente_nome = str(r_m.get("Contratante_Cliente", "")).strip()
                qtd_m = parse_brl_float(r_m.get("Qtd_Pecas", 1))
                qtd_txt = f"{int(qtd_m)}" if qtd_m.is_integer() else f"{qtd_m:g}"
                serv_txt = str(r_m.get("Categoria_Servico", "")).strip()
                obs_txt = str(r_m.get("Observacao", "")).strip()
                detalhe_serv = f"{qtd_txt}x {serv_txt}" + (f" ({obs_txt})" if obs_txt else "")
                dt_ent_br = formatar_data_br(r_m.get("Data_Entrega", ""))
                dt_pgto_br = formatar_data_br(r_m.get("Data_Pagamento", ""))
                val_tot_txt = str(r_m.get("Valor_Total", "")).strip()
                st_prod_m = str(r_m.get("Status_Producao", "")).strip()
                st_fin_m = str(r_m.get("Status_Pagamento", "")).strip()

                if st_fin_m == "Recebido":
                    linha_pgto = f"• *Pagamento:* {val_tot_txt} (Já pago ✅)"
                else:
                    extra_venc = f" — previsão: {dt_pgto_br}" if dt_pgto_br != "-" else ""
                    linha_pgto = f"• *Valor a acertar:* {val_tot_txt}{extra_venc}"

                if st_prod_m == "Pronta (Aguardando Retirada)":
                    msg_pronta = (
                        f"Olá, *{cliente_nome}*! Tudo bem? 🧵✨\n\n"
                        f"Passando para avisar que o seu pedido já está *pronto*!\n"
                        f"• *Pedido:* {detalhe_serv}\n"
                        f"• *Data combinada:* {dt_ent_br}\n"
                        f"{linha_pgto}\n\n"
                        f"Quando quiser combinar a retirada ou entrega, é só me responder por aqui!"
                    )
                else:
                    msg_pronta = (
                        f"Olá, *{cliente_nome}*! Tudo bem? 🧵\n\n"
                        f"Passando para confirmar os detalhes e o prazo do seu pedido no ateliê:\n"
                        f"• *Pedido:* {detalhe_serv}\n"
                        f"• *Previsão de entrega:* {dt_ent_br}\n"
                        f"{linha_pgto}\n\n"
                        f"Assim que finalizar, te aviso por aqui!"
                    )

                st.caption("Toque no ícone no canto superior direito da caixa abaixo para copiar:")
                st.code(msg_pronta, language=None)
            else:
                lista_atraso = []
                lista_hoje = []
                lista_prox3 = []
                lista_prontas = []
                tot_pecas_abertas = 0.0

                for _, r in df_encomendas_abertas.iterrows():
                    st_p = str(r.get("Status_Producao", "A Fazer")).strip()
                    dt_ent = parse_data_segura(r.get("Data_Entrega", ""))
                    qtd_p = parse_brl_float(r.get("Qtd_Pecas", 0))
                    q_fmt = f"{int(qtd_p)}" if qtd_p.is_integer() else f"{qtd_p:g}"
                    tot_pecas_abertas += qtd_p
                    linha_item = f"  - {r.get('Contratante_Cliente', '')}: {q_fmt}x {r.get('Categoria_Servico', '')} ({formatar_data_br(r.get('Data_Entrega', ''))})"

                    if st_p == "Pronta (Aguardando Retirada)":
                        lista_prontas.append(linha_item)
                    elif dt_ent is not None and dt_ent < hoje:
                        lista_atraso.append(linha_item)
                    elif dt_ent is not None and dt_ent == hoje:
                        lista_hoje.append(linha_item)
                    elif dt_ent is not None and (dt_ent - hoje).days <= 3:
                        lista_prox3.append(linha_item)

                blocos_resumo = [
                    f"📋 *DEMANDAS DO ATELIÊ — {hoje.strftime('%d/%m/%Y')}*",
                    f"Total na fila: *{tot_pecas_abertas:g} peça(s)* em *{len(df_encomendas_abertas)} pedido(s)*.",
                ]
                if lista_atraso:
                    blocos_resumo.append("\n🔴 *ATRASADOS:*\n" + "\n".join(lista_atraso))
                if lista_hoje:
                    blocos_resumo.append("\n🟠 *ENTREGAS DE HOJE:*\n" + "\n".join(lista_hoje))
                if lista_prox3:
                    blocos_resumo.append("\n🟡 *PRÓXIMOS 3 DIAS:*\n" + "\n".join(lista_prox3))
                if lista_prontas:
                    blocos_resumo.append("\n✅ *PRONTAS AGUARDANDO CLIENTE:*\n" + "\n".join(lista_prontas))
                if not (lista_atraso or lista_hoje or lista_prox3 or lista_prontas):
                    blocos_resumo.append("\n🟢 Nenhuma entrega urgente para os próximos 3 dias.")

                msg_resumo_dia = "\n".join(blocos_resumo)
                st.caption("Toque no ícone no canto superior direito da caixa abaixo para copiar:")
                st.code(msg_resumo_dia, language=None)

    # --------------------------------------------------------------------------
    # SUB-ABA 3: BAIXA FINANCEIRA (A RECEBER / PENDENTE)
    # --------------------------------------------------------------------------
    with tab_baixa_atl:
        if df_fin_aberto.empty:
            st.info("Nenhum lançamento 'A Receber' ou 'Pendente' em aberto no momento.")
        else:
            total_a_receber_geral = sum(
                parse_brl_float(r["Valor_Total"])
                for _, r in df_fin_aberto.iterrows()
                if str(r.get("Status_Pagamento", "")).strip() == "A Receber"
            )
            total_pendente_geral = sum(
                parse_brl_float(r["Valor_Total"])
                for _, r in df_fin_aberto.iterrows()
                if str(r.get("Status_Pagamento", "")).strip() == "Pendente"
            )

            b1, b2 = st.columns(2)
            b1.metric("Total A Receber (Geral)", formatar_brl(total_a_receber_geral))
            b2.metric("Total Saídas Pendentes (Geral)", formatar_brl(total_pendente_geral))

            mapa_abertos = {}
            for _, r in df_fin_aberto.iterrows():
                dt_pgto_rot = formatar_data_br(r.get("Data_Pagamento", ""))
                rotulo = (
                    f"{r['ID']} | Pgto: {dt_pgto_rot} | {r['Contratante_Cliente']} "
                    f"({r['Categoria_Servico']}) — {r['Valor_Total']} [{r['Status_Pagamento']}]"
                )
                mapa_abertos[rotulo] = r

            item_escolhido = st.selectbox("Selecione o Lançamento para Atualizar", list(mapa_abertos.keys()))
            reg_sel = mapa_abertos[item_escolhido]
            mov_reg = str(reg_sel.get("Movimento", "Entrada")).strip()

            with st.form("form_atualizar_status_atelie"):
                if mov_reg == "Entrada":
                    novo_status_sel = st.selectbox("Novo Status Financeiro", ["Recebido", "A Receber"])
                else:
                    novo_status_sel = st.selectbox("Novo Status Financeiro", ["Pago", "Pendente"])

                c_dt, c_ob = st.columns([1, 2])
                data_baixa = c_dt.date_input("Data do Recebimento / Pagamento", value=date.today())
                obs_baixa = c_ob.text_input(
                    "Observação da baixa (opcional)",
                    placeholder="Ex: Pago via Pix, Recebido na entrega...",
                )

                if st.form_submit_button("✅ Confirmar Baixa Financeira", type="primary", use_container_width=True):
                    try:
                        mod_atelie.atualizar_status_atelie(
                            atl_id=str(reg_sel["ID"]).strip(),
                            novo_status=novo_status_sel,
                            data_efetiva=None,
                            observacao_extra=obs_baixa,
                            data_pagamento=data_baixa,
                        )
                        st.success(f"Status financeiro de {reg_sel['ID']} atualizado para '{novo_status_sel}'!")
                        st.rerun()
                    except Exception as e:
                        st.error(f"Erro ao atualizar status: {e}")

    # --------------------------------------------------------------------------
    # SUB-ABA 4: RELATÓRIO SEMANAL POR FUNCIONÁRIA (META DINÂMICA POR DIAS)
    # --------------------------------------------------------------------------
    if tab_sem_atl is not None and st.session_state.admin_autenticado:
        with tab_sem_atl:
            st.subheader("📅 Fechamento Semanal por Funcionária")
            st.caption(
                "Calcula automaticamente a meta semanal pelos dias trabalhados no ponto (Dias × 8h/dia), "
                "desconta a cota proporcional do gasto fixo e compensa as horas dentro da semana."
            )

            hoje_sem = date.today()
            segunda_atual = hoje_sem - timedelta(days=hoje_sem.weekday())
            domingo_atual = segunda_atual + timedelta(days=6)

            idx_colab_sem = nomes_ativos.index(colab_prod) if colab_prod in nomes_ativos else 0

            if modo_celular:
                colab_sem = st.selectbox("Funcionária", nomes_ativos, index=idx_colab_sem, key="sem_colab_mob")
                cs1, cs2 = st.columns(2)
                dt_ini_sem = cs1.date_input("Início da Semana", value=segunda_atual, key="sem_ini_mob")
                dt_fim_sem = cs2.date_input("Fim da Semana", value=domingo_atual, key="sem_fim_mob")
                modo_meta_sem = st.radio(
                    "Cálculo da Meta Semanal",
                    ["⚡ Automático (pelos dias trabalhados)", "✏️ Manual (informar horas)"],
                    horizontal=True,
                    key="sem_modo_meta_mob",
                )
                meta_sem_manual = (
                    st.number_input("Meta Semanal Manual (h)", min_value=1.0, max_value=70.0, value=40.0, step=2.0, key="sem_meta_mob")
                    if modo_meta_sem.startswith("✏️")
                    else None
                )
            else:
                cs1, cs2, cs3, cs4 = st.columns([1.3, 1.0, 1.0, 1.4])
                colab_sem = cs1.selectbox("Funcionária", nomes_ativos, index=idx_colab_sem, key="sem_colab_desk")
                dt_ini_sem = cs2.date_input("Início da Semana", value=segunda_atual, key="sem_ini_desk")
                dt_fim_sem = cs3.date_input("Fim da Semana", value=domingo_atual, key="sem_fim_desk")
                modo_meta_sem = cs4.radio(
                    "Meta Semanal",
                    ["⚡ Pelos dias trabalhados", "✏️ Manual"],
                    horizontal=True,
                    key="sem_modo_meta_desk",
                )
                meta_sem_manual = (
                    st.number_input("Horas da Meta Semanal (h)", min_value=1.0, max_value=70.0, value=40.0, step=2.0, key="sem_meta_desk")
                    if modo_meta_sem.startswith("✏️")
                    else None
                )

            if dt_fim_sem < dt_ini_sem:
                st.warning("A data final da semana deve ser igual ou posterior à data inicial.")
            else:
                rel_sem = mod_atelie.calcular_relatorio_semanal_funcionario(
                    data_inicio=dt_ini_sem,
                    data_fim=dt_fim_sem,
                    colaborador=colab_sem,
                    meta_horas_semana=meta_sem_manual,
                )

                eh_prolabore = bool(rel_sem.get("eh_prolabore", False))
                regime_txt = str(rel_sem.get("regime", "Pró-labore"))
                valor_hora_ref = float(rel_sem.get("valor_hora", 0.0))
                teto_horas_sem = float(rel_sem.get("teto_horas_semana", 0.0))
                retido_atelie = float(rel_sem.get("retido_caixa_atelie", 0.0))
                caixa_liq_atelie = float(rel_sem.get("saldo_caixa_atelie_pos_fixo", 0.0))
                h_trab_sem = float(rel_sem.get("horas_trabalhadas_sem", rel_sem.get("horas_normais", 0.0)))
                h_reg_sem = float(rel_sem.get("horas_normais", 0.0))
                h_ext_sem = float(rel_sem.get("horas_extras", 0.0))
                meta_sem_val = float(rel_sem.get("meta_horas_semana", 0.0))
                origem_meta_txt = str(rel_sem.get("origem_meta_sem", ""))

                st.caption(
                    f"Perfil: **{colab_sem}** ({regime_txt}) • Base: **{formatar_brl(rel_sem.get('valor_base_mes', 0.0))}/mês** "
                    f"({formatar_brl(valor_hora_ref)}/h) • Meta semanal calculada: **{meta_sem_val:g}h** ({origem_meta_txt})"
                )

                sm1, sm2, sm3, sm4 = st.columns(4)
                if eh_prolabore:
                    sm1.metric(
                        "Caixa Líquido Ateliê (Semana)",
                        formatar_brl(caixa_liq_atelie),
                        f"Entrou {formatar_brl(rel_sem.get('recebido_atelie_semana', 0))} - Fixo {formatar_brl(rel_sem.get('custo_fixo_atelie_semana', 0))}",
                    )
                    sm2.metric(
                        f"Horas Regulares ({origem_meta_txt})",
                        f"{h_reg_sem:.2f} h",
                        f"Total: {h_trab_sem:.2f}h | Extras: {h_ext_sem:.2f}h",
                    )
                    sm3.metric(
                        "Pró-labore Liberado (Saque)",
                        formatar_brl(rel_sem.get("disponivel_saque", 0)),
                        f"Já retirado: {formatar_brl(rel_sem.get('retiradas_ja_pagas', 0))}"
                        if rel_sem.get("retiradas_ja_pagas", 0) > 0
                        else (
                            "Liberado p/ retirada"
                            if rel_sem.get("disponivel_saque", 0) > 0
                            else f"Faltam {formatar_brl(rel_sem.get('falta_cobrir', 0))} p/ cobrir fixo"
                        ),
                    )
                    sm4.metric(
                        "Fica Retido no Ateliê (Reserva)",
                        formatar_brl(retido_atelie),
                        "Sem distribuição de lucros",
                    )
                else:
                    sm1.metric(
                        f"Horas Regulares ({origem_meta_txt})",
                        f"{h_reg_sem:.2f} h",
                        f"Total: {h_trab_sem:.2f}h | Extras: {h_ext_sem:.2f}h",
                    )
                    sm2.metric(
                        "Produção na Semana",
                        f"{rel_sem.get('pecas_concluidas', 0):g} pç",
                        f"Dias: {rel_sem.get('dias_trabalhados_sem', 0)}d • {formatar_brl(valor_hora_ref)}/h",
                    )
                    sm3.metric(
                        "Teto pelas Horas Trabalhadas",
                        formatar_brl(teto_horas_sem),
                        f"Cota fixo ({rel_sem.get('dias_periodo', 0)}d): {formatar_brl(rel_sem.get('custo_fixo_semana', 0))}",
                    )
                    sm4.metric(
                        "Disponível p/ Saque Semanal",
                        formatar_brl(rel_sem.get("disponivel_saque", 0)),
                        f"Já retirado: {formatar_brl(rel_sem.get('retiradas_ja_pagas', 0))}"
                        if rel_sem.get("retiradas_ja_pagas", 0) > 0
                        else "Liberado p/ pagamento",
                    )

                dt_ini_br = dt_ini_sem.strftime("%d/%m/%Y")
                dt_fim_br = dt_fim_sem.strftime("%d/%m/%Y")

                linha_a_receber = (
                    f"• *A receber de clientes (semana):* {formatar_brl(rel_sem.get('a_receber_atelie_semana', 0))}\n"
                    if rel_sem.get("a_receber_atelie_semana", 0) > 0
                    else ""
                )
                linha_ja_retirado = (
                    f"• *Já retirado nesta semana:* - {formatar_brl(rel_sem.get('retiradas_ja_pagas', 0))}\n"
                    if rel_sem.get("retiradas_ja_pagas", 0) > 0
                    else ""
                )
                txt_extras = (
                    f" ({h_ext_sem:.2f}h extras acima de {meta_sem_val:g}h)"
                    if h_ext_sem > 0
                    else f" (0,00h extras — meta {meta_sem_val:g}h)"
                )

                if eh_prolabore:
                    tipo_msg_prolabore = st.radio(
                        "Modelo de Mensagem (Regime Pró-labore)",
                        [
                            "📊 1. Completo: Caixa do Ateliê + Pró-labore",
                            "⏱️ 2. Resumo de Horas & Pró-labore",
                        ],
                        horizontal=True,
                        key="radio_msg_prolabore",
                    )

                    if tipo_msg_prolabore.startswith("📊"):
                        if rel_sem.get("disponivel_saque", 0) > 0:
                            bloco_decisao_comp = (
                                f"✅ *Seu Pró-labore disponível para retirada:* *{formatar_brl(rel_sem.get('disponivel_saque', 0))}*\n"
                                f"_(Calculado pelas {h_reg_sem:.2f}h regulares × {formatar_brl(valor_hora_ref)}/h, respeitando os {rel_sem.get('dias_trabalhados_sem', 0)} dias trabalhados e o teto de 1 salário mínimo.)_\n\n"
                                f"Me confirma por aqui se você prefere *retirar esse pró-labore agora* ou *deixar acumulado para o fechamento do mês*! 😊"
                            )
                        else:
                            bloco_decisao_comp = (
                                f"⚠️ *Pró-labore disponível para retirada esta semana:* *R$ 0,00*\n"
                                f"_(Saldo fica acumulado para o fechamento do mês.)_\n\n"
                                f"Qualquer dúvida me avisa! 😊"
                            )

                        msg_semanal_wpp = (
                            f"Oi, *{colab_sem}*! Tudo bem? 🧵✨\n"
                            f"Segue o fechamento completo da semana no ateliê (*{dt_ini_br} a {dt_fim_br}*):\n\n"
                            f"*1. RESULTADO DO ATELIÊ (CAIXA)*\n"
                            f"• *Entrou no caixa (recebido):* {formatar_brl(rel_sem.get('recebido_atelie_semana', 0))}\n"
                            f"{linha_a_receber}"
                            f"• *Cota gasto fixo ({rel_sem.get('dias_periodo', 0)} dias de {rel_sem.get('dias_mes_ref', 0)}):* - {formatar_brl(rel_sem.get('custo_fixo_atelie_semana', 0))}\n"
                            f"• *Saldo líquido do caixa na semana:* {formatar_brl(caixa_liq_atelie)}\n\n"
                            f"*2. DIVISÃO (PRÓ-LABORE × RESERVA DO ATELIÊ)*\n"
                            f"• *Horas trabalhadas ({rel_sem.get('dias_trabalhados_sem', 0)} dias):* {h_trab_sem:.2f}h{txt_extras} | {rel_sem.get('pecas_concluidas', 0):g} peça(s)\n"
                            f"• *Pró-labore referente às horas:* {formatar_brl(rel_sem.get('remuneracao_bruta_semana', 0))}\n"
                            f"{linha_ja_retirado}"
                            f"• *Fica no caixa / reserva do Ateliê:* *{formatar_brl(retido_atelie)}* _(para reserva de segurança, sem distribuição de lucros)_\n\n"
                            f"{bloco_decisao_comp}"
                        )
                    else:
                        if rel_sem.get("disponivel_saque", 0) > 0:
                            bloco_decisao_hrs = (
                                f"✅ *Valor do seu Pró-labore disponível esta semana:* *{formatar_brl(rel_sem.get('disponivel_saque', 0))}*\n\n"
                                f"Me confirma por aqui se você prefere *receber esse valor agora* ou *deixar acumulado para o fechamento do mês*! 😊"
                            )
                        else:
                            bloco_decisao_hrs = (
                                f"⚠️ *Valor do Pró-labore disponível esta semana:* *R$ 0,00*\n\n"
                                f"O saldo fica acumulado para o fechamento do mês! Qualquer dúvida me avisa. 😊"
                            )

                        msg_semanal_wpp = (
                            f"Oi, *{colab_sem}*! Tudo bem? 🧵✨\n"
                            f"Segue o resumo das suas horas e pró-labore da semana (*{dt_ini_br} a {dt_fim_br}*):\n\n"
                            f"• *Dias / Horas trabalhadas na semana:* {rel_sem.get('dias_trabalhados_sem', 0)} dia(s) | {h_trab_sem:.2f}h{txt_extras}\n"
                            f"• *Peças concluídas na semana:* {rel_sem.get('pecas_concluidas', 0):g} peça(s)\n"
                            f"• *Valor-hora (teto {formatar_brl(rel_sem.get('valor_base_mes', 0))} / {rel_sem.get('meta_horas_mes', 0):g}h):* {formatar_brl(valor_hora_ref)}/h\n"
                            f"• *Total referente às horas regulares:* {formatar_brl(rel_sem.get('remuneracao_bruta_semana', 0))}\n"
                            f"{linha_ja_retirado}\n"
                            f"{bloco_decisao_hrs}"
                        )
                else:
                    if rel_sem.get("disponivel_saque", 0) > 0:
                        bloco_decisao_func = (
                            f"✅ *Valor disponível para receber esta semana:* *{formatar_brl(rel_sem.get('disponivel_saque', 0))}*\n\n"
                            f"Me confirma por aqui se você prefere *receber esse valor esta semana* ou *deixar para receber no fechamento do mês*! 😊"
                        )
                    else:
                        bloco_decisao_func = (
                            f"⚠️ *Valor disponível para retirada esta semana:* *R$ 0,00*\n\n"
                            f"O saldo das suas horas fica registrado para o fechamento do mês! Qualquer dúvida me avisa. 😊"
                        )

                    detalhe_jornada = (
                        f"{rel_sem.get('dias_trabalhados_sem', 0)} dia(s) trabalhado(s) ({h_trab_sem:.2f}h)"
                        if regime_txt == "Diária"
                        else f"{rel_sem.get('dias_trabalhados_sem', 0)} dia(s) | {h_trab_sem:.2f}h{txt_extras}"
                    )

                    msg_semanal_wpp = (
                        f"Oi, *{colab_sem}*! Tudo bem? 🧵✨\n"
                        f"Segue o resumo da sua semana no ateliê (*{dt_ini_br} a {dt_fim_br}*):\n\n"
                        f"• *Dias / Horas trabalhadas:* {detalhe_jornada}\n"
                        f"• *Peças concluídas na semana:* {rel_sem.get('pecas_concluidas', 0):g} peça(s)\n"
                        f"• *Valor referente às horas regulares:* {formatar_brl(rel_sem.get('remuneracao_bruta_semana', 0))}\n"
                        f"{linha_ja_retirado}\n"
                        f"{bloco_decisao_func}"
                    )

                st.caption("Toque no ícone no canto superior direito da caixa abaixo para copiar e enviar no WhatsApp:")
                st.code(msg_semanal_wpp, language=None)

                st.divider()
                with st.container(border=True):
                    st.markdown(f"**💸 Registrar Retirada Semanal de {colab_sem} no Caixa**")
                    st.caption(
                        "O valor sugerido já respeita o teto proporcional às horas regulares trabalhadas na semana. "
                        "Ao confirmar, sai do caixa do Ateliê como 'Retirada Semanal / Pró-labore' (sem inflar os custos fixos)."
                    )
                    valor_sugerido_saque = rel_sem.get("disponivel_saque", 0) if rel_sem.get("disponivel_saque", 0) > 0 else 50.0

                    with st.form(
                        f"form_retirada_semanal_{colab_sem}_{dt_ini_sem}_{dt_fim_sem}",
                        clear_on_submit=False,
                    ):
                        if modo_celular:
                            cr1, cr2 = st.columns(2)
                            dt_saque = cr1.date_input("Data do Pagamento", value=date.today())
                            val_saque = cr2.number_input(
                                "Valor da Retirada (R$)",
                                min_value=0.01,
                                value=float(valor_sugerido_saque),
                                step=10.0,
                                format="%.2f",
                            )
                            obs_saque = st.text_input(
                                "Forma / Observação",
                                value="Pix",
                                placeholder="Ex: Pix, Dinheiro em mãos...",
                            )
                        else:
                            cr1, cr2, cr3 = st.columns([1.1, 1.1, 2.0])
                            dt_saque = cr1.date_input("Data do Pagamento", value=date.today())
                            val_saque = cr2.number_input(
                                "Valor da Retirada (R$)",
                                min_value=0.01,
                                value=float(valor_sugerido_saque),
                                step=10.0,
                                format="%.2f",
                            )
                            obs_saque = cr3.text_input(
                                "Forma / Observação",
                                value="Pix",
                                placeholder="Ex: Pix, Dinheiro em mãos...",
                            )

                        eh_titular_casa = eh_prolabore or (colab_sem in ("Daynna", "Mateus"))
                        lancar_na_casa = st.checkbox(
                            f"Lançar também como entrada de renda ({colab_sem}) na aba 'Casa & Orçamento'",
                            value=eh_titular_casa,
                            disabled=not eh_titular_casa,
                        )

                        if st.form_submit_button(
                            f"💸 Confirmar Pagamento Semanal ({formatar_brl(val_saque)})",
                            type="primary",
                            use_container_width=True,
                        ):
                            try:
                                id_ret = mod_atelie.registrar_retirada_semanal(
                                    data_pagamento=dt_saque,
                                    colaborador=colab_sem,
                                    valor_retirada=val_saque,
                                    data_inicio_semana=dt_ini_sem,
                                    data_fim_semana=dt_fim_sem,
                                    observacao=obs_saque,
                                )
                                msg_ok = f"Retirada {id_ret} ({formatar_brl(val_saque)}) lançada no Ateliê!"
                                if lancar_na_casa and eh_titular_casa:
                                    id_casa_ret = mod_casa.lancar_movimento_casa(
                                        data_mov=dt_saque,
                                        movimento="Entrada",
                                        descricao=f"Retirada Semanal Ateliê ({dt_ini_br} a {dt_fim_br})",
                                        categoria="Salário / Pró-labore",
                                        tipo_orcamento="Renda",
                                        titular=colab_sem,
                                        forma_pagamento="Débito / Pix / Dinheiro",
                                        valor_cheio=val_saque,
                                        parcela_atual=1,
                                        total_parcelas=1,
                                        status="Recebido",
                                    )
                                    msg_ok += f" Também registrada na Casa sob {id_casa_ret}."
                                st.success(msg_ok)
                                st.rerun()
                            except Exception as e:
                                st.error(f"Erro ao registrar retirada semanal: {e}")

    if not df_atl.empty:
        st.subheader(f"Histórico de Movimentações em {mes_atl}")
        df_atl_mes = df_atl[df_atl["Mes_Ref"] == mes_atl]
        if df_atl_mes.empty:
            st.info("Nenhuma movimentação no Ateliê neste mês.")
        elif modo_celular:
            for _, r in df_atl_mes.iloc[::-1].iterrows():
                icone = "🟢" if r.get("Movimento") == "Entrada" else "🔴"
                with st.container(border=True):
                    st.markdown(f"{icone} **{r.get('Contratante_Cliente', '')}** — **{r.get('Valor_Total', '')}** ({r.get('Status_Pagamento', '')})")
                    st.caption(
                        f"{r.get('Data', '')} • Pgto: {formatar_data_br(r.get('Data_Pagamento', '-'))} • {r.get('Categoria_Servico', '')} • "
                        f"Encomenda: {r.get('Status_Producao', '-')} • Entrega: {formatar_data_br(r.get('Data_Entrega', '-'))}"
                    )
        else:
            st.dataframe(df_atl_mes, use_container_width=True, hide_index=True)


# ==============================================================================
# PÁGINA 6 (ADMIN): INDICADORES, GRÁFICOS, ESTOQUE E AUDITORIA GERENCIAL
# ==============================================================================
elif pagina_selecionada == "📊 Admin: Indicadores, Estoque & Auditoria":
    st.header("📊 Painel Gerencial, Estoque & Auditoria do Ateliê")
    st.caption("Visão exclusiva do administrador para acompanhar rendimento da equipe, rentabilidade por serviço, estoque de insumos e inconsistências.")

    df_atl_ger = repo.ler_aba_df("Atelie_Producao_Caixa")
    meses_ger = listar_meses_disponiveis(df_atl_ger)
    mes_ger = st.selectbox("Mês de Análise Gerencial", meses_ger, key="sel_mes_gerencial")

    aud = mod_atelie.gerar_auditoria_administrativa(mes_ger)
    dre = aud["dre_resumo"]
    est_info = aud["estoque"]
    alertas_lista = aud["alertas_auditoria"]

    d1, d2, d3, d4, d5 = st.columns(5)
    d1.metric("Recebido no Caixa", formatar_brl(dre["faturamento_recebido"]), f"A receber: {formatar_brl(dre['faturamento_a_receber'])}")
    d2.metric("Custo Fixo Base", formatar_brl(dre["custo_fixo"]))
    d3.metric("Insumos Consumidos", formatar_brl(dre["insumos_consumidos"]), f"Compras mês: {formatar_brl(est_info['custo_compras_mes'])}")
    d4.metric("Pró-labore / Salários", formatar_brl(dre["remuneracao_equipe"]))
    d5.metric(
        "Resultado Líquido Real",
        formatar_brl(dre["resultado_liquido_real"]),
        f"{len(alertas_lista)} alerta(s) na auditoria" if alertas_lista else "Sem pendências críticas",
    )

    st.divider()

    titulo_tab_aud = (
        f"🔍 Trilha de Auditoria ({len(alertas_lista)})"
        if len(alertas_lista) > 0
        else "🔍 Trilha de Auditoria (OK)"
    )
    titulo_tab_est = (
        f"🧵 Estoque & Insumos ({est_info['itens_em_alerta']} alerta)"
        if est_info["itens_em_alerta"] > 0
        else "🧵 Estoque & Insumos"
    )

    tab_graficos, tab_estoque, tab_auditoria = st.tabs(
        ["📈 Gráficos & Rentabilidade", titulo_tab_est, titulo_tab_aud]
    )

    # --------------------------------------------------------------------------
    # SUB-ABA 1: GRÁFICOS DE RENDIMENTO DA EQUIPE, CATEGORIAS E INSUMOS
    # --------------------------------------------------------------------------
    with tab_graficos:
        st.subheader("1. Rendimento e Eficiência da Equipe")
        df_rend = pd.DataFrame(aud["rendimento_equipe"])
        if df_rend.empty:
            st.info("Nenhum dado de produção ou ponto registrado neste mês.")
        else:
            g1, g2 = st.columns(2)
            with g1:
                fig_horas = go.Figure()
                fig_horas.add_bar(
                    name="Horas Regulares",
                    x=df_rend["Colaboradora"],
                    y=df_rend["Horas_Regulares"],
                    marker_color="#2E86AB",
                    text=df_rend["Horas_Regulares"].map(lambda v: f"{v:.1f}h"),
                    textposition="auto",
                )
                fig_horas.add_bar(
                    name="Horas Extras (Acima Meta)",
                    x=df_rend["Colaboradora"],
                    y=df_rend["Horas_Extras"],
                    marker_color="#F18F01",
                    text=df_rend["Horas_Extras"].map(lambda v: f"{v:.1f}h"),
                    textposition="auto",
                )
                fig_horas.update_layout(
                    barmode="stack",
                    title="Horas Regulares vs. Extras no Mês",
                    yaxis_title="Horas",
                    height=340,
                    margin=dict(l=20, r=20, t=45, b=20),
                )
                st.plotly_chart(fig_horas, use_container_width=True)

            with g2:
                fig_roi = go.Figure()
                fig_roi.add_bar(
                    name="Valor Produzido (R$)",
                    x=df_rend["Colaboradora"],
                    y=df_rend["Valor_Produzido_RS"],
                    marker_color="#2A9D8F",
                    text=df_rend["Valor_Produzido_RS"].map(formatar_brl),
                    textposition="auto",
                )
                fig_roi.add_bar(
                    name="Pró-labore / Salário (R$)",
                    x=df_rend["Colaboradora"],
                    y=df_rend["Remuneracao_Liberada_RS"],
                    marker_color="#E76F51",
                    text=df_rend["Remuneracao_Liberada_RS"].map(formatar_brl),
                    textposition="auto",
                )
                fig_roi.update_layout(
                    barmode="group",
                    title="Valor Produzido vs. Remuneração Liberada",
                    yaxis_title="R$",
                    height=340,
                    margin=dict(l=20, r=20, t=45, b=20),
                )
                st.plotly_chart(fig_roi, use_container_width=True)

            st.dataframe(df_rend, use_container_width=True, hide_index=True)

        st.divider()
        st.subheader("2. Categorias Mais Pedidas vs. Mais Rentáveis")
        escopo_cat = st.radio(
            "Escopo da Análise de Serviços",
            [f"Mês Selecionado ({mes_ger})", "Acumulado Geral (Todos os Meses)"],
            horizontal=True,
            key="radio_escopo_cat",
        )
        lista_cat = aud["categorias_mes"] if escopo_cat.startswith("Mês") else aud["categorias_geral"]
        df_cat = pd.DataFrame(lista_cat)

        if df_cat.empty:
            st.info("Nenhuma entrada de serviço registrada nesse período.")
        else:
            c_g1, c_g2 = st.columns(2)
            with c_g1:
                fig_fat_cat = px.bar(
                    df_cat,
                    x="Categoria",
                    y="Faturamento_Total",
                    color="Categoria",
                    text=df_cat["Faturamento_Total"].map(formatar_brl),
                    title="Faturamento Total por Categoria (Mais Rentáveis)",
                )
                fig_fat_cat.update_layout(
                    showlegend=False,
                    yaxis_title="Faturamento (R$)",
                    xaxis_title="",
                    height=350,
                    margin=dict(l=20, r=20, t=45, b=20),
                )
                st.plotly_chart(fig_fat_cat, use_container_width=True)

            with c_g2:
                fig_ped_cat = px.pie(
                    df_cat,
                    names="Categoria",
                    values="Qtd_Pedidos",
                    hole=0.45,
                    title="Participação por Quantidade de Pedidos (Mais Pedidas)",
                )
                fig_ped_cat.update_traces(textinfo="label+value+percent")
                fig_ped_cat.update_layout(
                    showlegend=False,
                    height=350,
                    margin=dict(l=20, r=20, t=45, b=20),
                )
                st.plotly_chart(fig_ped_cat, use_container_width=True)

            st.dataframe(df_cat, use_container_width=True, hide_index=True)

        st.divider()
        st.subheader("3. Gastos e Consumo de Insumos")
        df_est_graf = pd.DataFrame(est_info["itens"])
        if df_est_graf.empty or df_est_graf["Custo_Consumo_Mes"].sum() <= 0:
            st.info("Registre compras e consumos na aba '🧵 Estoque & Insumos' para visualizar o gráfico de gastos por insumo.")
        else:
            df_cons_ativo = df_est_graf[df_est_graf["Custo_Consumo_Mes"] > 0].sort_values("Custo_Consumo_Mes", ascending=True)
            fig_ins = px.bar(
                df_cons_ativo,
                x="Custo_Consumo_Mes",
                y="Insumo",
                orientation="h",
                color="Categoria",
                text=df_cons_ativo["Custo_Consumo_Mes"].map(formatar_brl),
                title=f"Custo de Insumos Consumidos em {mes_ger}",
            )
            fig_ins.update_layout(
                xaxis_title="Custo Consumido (R$)",
                yaxis_title="",
                height=340,
                margin=dict(l=20, r=20, t=45, b=20),
            )
            st.plotly_chart(fig_ins, use_container_width=True)

    # --------------------------------------------------------------------------
    # SUB-ABA 2: CONTROLE DE ESTOQUE & INSUMOS DO ATELIÊ
    # --------------------------------------------------------------------------
    with tab_estoque:
        st.subheader("🧵 Controle de Estoque & Consumo de Insumos")
        st.caption(
            "Controle entradas (compras), baixas de consumo na produção e estoque mínimo de linhas, zíperes, botões, elásticos e embalagens."
        )

        e1, e2, e3, e4 = st.columns(4)
        e1.metric("Itens Cadastrados", len(est_info["itens"]))
        e2.metric("Alertas de Reposição", est_info["itens_em_alerta"])
        e3.metric("Valor Parado em Estoque", formatar_brl(est_info["valor_total_estoque"]))
        e4.metric(f"Consumo em {mes_ger}", formatar_brl(est_info["custo_consumo_mes"]))

        if est_info["itens"]:
            st.dataframe(pd.DataFrame(est_info["itens"]), use_container_width=True, hide_index=True)
        else:
            st.info("Nenhum insumo movimentado ainda. Use o formulário abaixo para registrar sua primeira compra ou saldo inicial.")

        st.divider()
        st.subheader("➕ Registrar Compra ou Consumo de Insumo")

        itens_existentes = [x["Insumo"] for x in est_info["itens"]]
        if "est_form_seq" not in st.session_state:
            st.session_state.est_form_seq = 0
        seq_est = st.session_state.est_form_seq

        with st.container(border=True):
            ec1, ec2, ec3, ec4 = st.columns([1.2, 1.4, 1.6, 1.0])
            dt_est = ec1.date_input("Data", value=date.today(), key=f"est_dt_{seq_est}")
            tipo_est = ec2.selectbox(
                "Tipo de Movimento",
                ["Compra / Entrada", "Consumo / Uso", "Ajuste (+)", "Ajuste (-)"],
                key=f"est_tipo_{seq_est}",
            )
            cat_est = ec3.selectbox("Categoria do Insumo", CATEGORIAS_INSUMO_OPCOES, key=f"est_cat_{seq_est}")
            unid_est = ec4.selectbox("Unidade", UNIDADES_INSUMO_OPCOES, key=f"est_unid_{seq_est}")

            ec5, ec6 = st.columns([2, 1.5])
            if itens_existentes:
                opcao_item = ec5.selectbox(
                    "Selecionar Insumo Existente (ou digite novo ao lado)",
                    ["+ Digitar Novo Insumo"] + itens_existentes,
                    key=f"est_sel_item_{seq_est}",
                )
            else:
                opcao_item = "+ Digitar Novo Insumo"

            nome_insumo_novo = ec6.text_input(
                "Nome do Insumo",
                value="" if opcao_item == "+ Digitar Novo Insumo" else opcao_item,
                placeholder="Ex: Linha reta branca, Zíper 20cm...",
                key=f"est_nome_{seq_est}",
            )

            ec7, ec8, ec9, ec10 = st.columns([1.0, 1.1, 1.1, 1.3])
            qtd_est = ec7.number_input("Quantidade", min_value=0.01, value=1.0, step=1.0, key=f"est_qtd_{seq_est}")
            custo_u_est = ec8.number_input(
                "Custo Unitário (R$)",
                min_value=0.0,
                value=0.0,
                step=1.0,
                format="%.2f",
                help="Na compra, informe o preço pago por unidade. No consumo, deixe 0 para usar o último custo unitário.",
                key=f"est_custo_{seq_est}",
            )
            min_est = ec9.number_input(
                "Estoque Mínimo",
                min_value=0.0,
                value=2.0,
                step=1.0,
                help="Gera alerta quando o saldo ficar igual ou abaixo deste valor.",
                key=f"est_min_{seq_est}",
            )
            ped_ref_est = ec10.text_input(
                "Pedido Ref. (opcional)",
                placeholder="Ex: ATL-004",
                key=f"est_ped_{seq_est}",
            )

            obs_est = st.text_input("Observação (opcional)", placeholder="Ex: Compra no Armarinho Central, lote camisa...", key=f"est_obs_{seq_est}")

            lancar_caixa_est = False
            forn_est = "Armarinho / Fornecedor"
            st_pgto_est = "Pago"
            if tipo_est == "Compra / Entrada":
                cc1, cc2, cc3 = st.columns([1.8, 1.4, 1.0])
                lancar_caixa_est = cc1.checkbox(
                    "Lançar também como Saída ('Insumos / Aviamentos') no Caixa do Ateliê",
                    value=True,
                    key=f"est_caixa_{seq_est}",
                )
                forn_est = cc2.text_input("Fornecedor / Loja", value="Armarinho", key=f"est_forn_{seq_est}")
                st_pgto_est = cc3.selectbox("Status Pgto", ["Pago", "Pendente"], key=f"est_st_pg_{seq_est}")

            if st.button("💾 Salvar Movimento de Estoque", type="primary", use_container_width=True, key=f"est_btn_{seq_est}"):
                nome_final_insumo = nome_insumo_novo.strip() if nome_insumo_novo.strip() else ("" if opcao_item == "+ Digitar Novo Insumo" else opcao_item)
                if not nome_final_insumo:
                    st.warning("Informe o nome do insumo.")
                else:
                    try:
                        est_id, atl_gerado = mod_atelie.registrar_movimento_estoque(
                            data_mov=dt_est,
                            tipo_movimento=tipo_est,
                            insumo=nome_final_insumo,
                            categoria_insumo=cat_est,
                            unidade=unid_est,
                            quantidade=qtd_est,
                            custo_unitario=custo_u_est,
                            pedido_ref=ped_ref_est,
                            estoque_minimo=min_est,
                            observacao=obs_est,
                            lancar_saida_caixa=lancar_caixa_est,
                            fornecedor=forn_est,
                            status_pagamento_caixa=st_pgto_est,
                        )
                        st.session_state.est_form_seq += 1
                        msg_est = f"Movimento {est_id} registrado no estoque!"
                        if atl_gerado:
                            msg_est += f" Saída lançada no caixa sob {atl_gerado}."
                        st.success(msg_est)
                        st.rerun()
                    except Exception as e:
                        st.error(f"Erro ao registrar estoque: {e}")

        try:
            df_est_hist = repo.ler_aba_df("Atelie_Estoque_Insumos")
        except Exception:
            df_est_hist = pd.DataFrame()

        if not df_est_hist.empty:
            st.subheader("Histórico de Movimentações de Estoque")
            st.dataframe(df_est_hist.iloc[::-1], use_container_width=True, hide_index=True)

    # --------------------------------------------------------------------------
    # SUB-ABA 3: TRILHA DE AUDITORIA DO ADMINISTRADOR
    # --------------------------------------------------------------------------
    with tab_auditoria:
        st.subheader("🔍 Auditoria Operacional e Financeira")
        st.caption(
            "Varredura automática sobre encomendas entregues sem pagamento, prazos atrasados, "
            "ponto diário duplicado ou atípico e ruptura de estoque."
        )

        if not alertas_lista:
            st.success("✅ Nenhuma inconsistência ou pendência crítica detectada pela auditoria!")
        else:
            st.warning(f"Foram encontrados **{len(alertas_lista)} ponto(s) de atenção** para revisão:")
            st.dataframe(pd.DataFrame(alertas_lista), use_container_width=True, hide_index=True)

        st.divider()
        st.subheader("📋 Resumo DRE Gerencial do Ateliê")
        df_dre = pd.DataFrame(
            [
                {"Linha Gerencial": "(+) Faturamento Recebido (Caixa Efetivo)", "Valor": formatar_brl(dre["faturamento_recebido"])},
                {"Linha Gerencial": "(i) Faturamento A Receber no Mês (Provisionado)", "Valor": formatar_brl(dre["faturamento_a_receber"])},
                {"Linha Gerencial": "(-) Custos Fixos & Manutenção Base", "Valor": formatar_brl(dre["custo_fixo"])},
                {"Linha Gerencial": "(-) Insumos Consumidos na Produção", "Valor": formatar_brl(dre["insumos_consumidos"])},
                {"Linha Gerencial": "(-) Pró-labore / Remuneração da Equipe", "Valor": formatar_brl(dre["remuneracao_equipe"])},
                {"Linha Gerencial": "(=) Resultado Líquido Real (Pós-Custos, Insumos e Equipe)", "Valor": formatar_brl(dre["resultado_liquido_real"])},
            ]
        )
        st.dataframe(df_dre, use_container_width=True, hide_index=True)


# ==============================================================================
# PÁGINA 7 (ADMIN): PONTO DIÁRIO E FECHAMENTO SALARIAL
# ==============================================================================
elif pagina_selecionada == "🔐 Admin: Ponto & Fechamento":
    st.header("🔐 Administração — Ponto Diário e Fechamento do Ateliê")

    df_equipe = repo.ler_aba_df("Admin_Equipe")
    df_ponto = repo.ler_aba_df("Admin_Ponto_Diario")
    nomes_colab = listar_colaboradores_ativos(df_equipe)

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
    st.caption(
        "Com a compensação mensal, horas trabalhadas até a meta mensal (176h) somam como regulares; "
        "apenas o que exceder a meta mensal entra como Hora Extra."
    )
    meses_fecho = listar_meses_disponiveis(df_ponto)
    c_m1, c_m2, c_m3 = st.columns(3)
    mes_fecho = c_m1.selectbox("Mês para Apuração", meses_fecho)
    colab_fecho = c_m2.selectbox("Colaborador Apurado", nomes_colab)
    reserva_ant = c_m3.number_input("Reserva do Ateliê Acumulada Anterior (R$)", min_value=0.0, value=0.0, step=100.0)

    resultado = mod_atelie.calcular_fechamento_atelie(mes_fecho, colab_fecho, reserva_ant)
    r1, r2, r3, r4 = st.columns(4)
    r1.metric(
        "Horas Regulares (Mês)",
        f"{resultado['horas_normais']} h ({resultado['pct_meta_horas']}%)",
        f"Total mês: {resultado.get('horas_trabalhadas_mes', resultado['horas_normais']):.2f}h",
    )
    r2.metric("Teto Proporcional", formatar_brl(resultado["teto_salario_proporcional"]))
    r3.metric(
        "Salário Liberado (Mês)",
        formatar_brl(resultado["salario_liberado"]),
        f"Saldo a pagar: {formatar_brl(resultado.get('saldo_salario_a_pagar', resultado.get('salario_liberado', 0.0)))} (Retirado: {formatar_brl(resultado.get('retiradas_semanais_pagas', 0.0))})"
        if resultado.get("retiradas_semanais_pagas", 0.0) > 0
        else None,
    )
    r4.metric(
        "Hora Extra Liberada",
        formatar_brl(resultado["pagamento_hora_extra_liberado"]),
        f"{resultado['horas_extras']:.2f}h extras • " + ("Liberada" if resultado["pode_pagar_hora_extra"] else "Bloqueada (Meta/Reserva)"),
    )

    if not df_ponto.empty:
        st.subheader(f"Registros de Ponto em {mes_fecho}")
        df_p_exibir = df_ponto[df_ponto["Mes_Ref"] == mes_fecho]
        if df_p_exibir.empty:
            st.info("Nenhum ponto registrado para este mês ainda.")
        else:
            st.dataframe(df_p_exibir, use_container_width=True, hide_index=True)


# ==============================================================================
# PÁGINA 8 (ADMIN): REGRAS, EQUIPE E BLOQUEIO DE MESES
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
            st.subheader("➕ Cadastrar Nova Funcionária")
            c1, c2, c3 = st.columns(3)
            nome_c = c1.text_input("Nome")
            cargo_c = c2.text_input("Cargo / Função")
            regime_c = c3.selectbox("Regime", ["Pró-labore", "CLT", "Diária", "Por Hora"])

            c4, c5 = st.columns(2)
            meta_h_c = c4.number_input("Meta de Horas/Mês", min_value=1.0, value=176.0, step=4.0)
            base_m_c = c5.number_input("Valor Base Mensal (R$)", min_value=1.0, value=1621.0, step=50.0)

            if st.form_submit_button("➕ Adicionar Funcionária", type="primary", use_container_width=True):
                if nome_c.strip() and cargo_c.strip():
                    try:
                        col_id = mod_atelie.cadastrar_colaborador_admin(
                            nome=nome_c.strip(),
                            cargo=cargo_c.strip(),
                            regime=regime_c,
                            meta_horas_mes=meta_h_c,
                            valor_base_mes=base_m_c,
                        )
                        st.success(f"Funcionária {col_id} cadastrada!")
                        st.rerun()
                    except Exception as e:
                        st.error(f"Erro: {e}")

        if not df_eq.empty:
            st.divider()
            st.subheader("🔧 Gerenciar ou Retirar Funcionária")
            st.caption(
                "Para desligamentos, recomendamos mudar o status para **Inativo** (retira das listas ativas e preserva o histórico de horas e peças). "
                "A exclusão definitiva é indicada apenas para cadastros de teste sem lançamentos."
            )

            mapa_eq = {
                f"{r['ID_Colab']} | {r['Nome']} — {r['Cargo_Funcao']} [{r.get('Status', 'Ativo')}]": r
                for _, r in df_eq.iterrows()
            }
            colab_ger_key = st.selectbox("Selecione a Funcionária", list(mapa_eq.keys()), key="sel_ger_colab")
            reg_colab = mapa_eq[colab_ger_key]
            id_colab_sel = str(reg_colab["ID_Colab"]).strip()
            st_colab_atual = str(reg_colab.get("Status", "Ativo")).strip()

            col_g1, col_g2 = st.columns(2)
            with col_g1:
                with st.container(border=True):
                    st.markdown("**1. Ativar ou Inativar (Desligamento)**")
                    novo_st_colab = st.selectbox(
                        "Novo Status",
                        ["Ativo", "Inativo"],
                        index=0 if st_colab_atual == "Ativo" else 1,
                        key="sel_st_colab",
                    )
                    if st.button("🔄 Salvar Status da Funcionária", use_container_width=True):
                        try:
                            mod_atelie.alterar_status_colaborador_admin(id_colab_sel, novo_st_colab)
                            st.success(f"Status de {reg_colab['Nome']} atualizado para '{novo_st_colab}'!")
                            st.rerun()
                        except Exception as e:
                            st.error(f"Erro ao alterar status: {e}")

            with col_g2:
                with st.container(border=True):
                    st.markdown("**2. Excluir Cadastro Definitivamente**")
                    confirma_exc = st.checkbox(
                        f"Confirmo a exclusão permanente de {reg_colab['Nome']}",
                        key="chk_exc_colab",
                    )
                    if st.button("🗑️ Excluir Funcionária", use_container_width=True, disabled=not confirma_exc):
                        try:
                            nome_rem = mod_atelie.excluir_colaborador_admin(id_colab_sel)
                            st.cache_data.clear()
                            st.success(f"Cadastro de '{nome_rem}' removido da equipe!")
                            st.rerun()
                        except Exception as e:
                            st.error(str(e))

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
