import calendar
from datetime import date, datetime, time, timedelta
from typing import Any, Dict, List, Optional, Tuple

from conexao_sheets import (
    PlanilhaFinanceiraRepo,
    extrair_mes_ref,
    formatar_data_iso,
    parse_brl_float,
)

STATUS_PRODUCAO_OPCOES = [
    "A Fazer",
    "Em Produção",
    "Pronta (Aguardando Retirada)",
    "Entregue",
]

STATUS_CONCLUIDOS = (
    "Pronta (Aguardando Retirada)",
    "Entregue",
)

CATEGORIA_RETIRADA_SEMANAL = "Retirada Semanal / Pró-labore"

CATEGORIAS_INSUMO_OPCOES = [
    "Linhas & Fios",
    "Aviamentos (Zíper/Botão/Elástico)",
    "Tecidos & Entretelas",
    "Agulhas & Peças de Máquina",
    "Embalagens & Etiquetas",
    "Outros Insumos",
]

UNIDADES_INSUMO_OPCOES = [
    "unid",
    "cone",
    "metro",
    "rolo",
    "pacote",
    "caixa",
]


def parse_data_planilha(valor: Any) -> Optional[date]:
    """Converte datas vindas do Google Sheets (YYYY-MM-DD ou DD/MM/YYYY) em date."""
    if valor is None:
        return None
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    s = str(valor).strip()[:10]
    if not s or s == "-":
        return None
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def calcular_jornada_diaria(
    entrada: time,
    saida_final: time,
    teve_almoco: bool = True,
    saida_almoco: Optional[time] = None,
    volta_almoco: Optional[time] = None,
    jornada_padrao_horas: float = 8.0,
) -> Dict[str, Any]:
    """Calcula horas normais, extras e intervalo de almoço a partir dos horários do ponto."""
    base = date(2000, 1, 1)
    dt_ent = datetime.combine(base, entrada)
    dt_sai = datetime.combine(base, saida_final)

    sem_almoco_efetivo = (
        not teve_almoco
        or (saida_almoco == time(0, 0) and volta_almoco == time(0, 0))
    )

    if not sem_almoco_efetivo:
        if saida_almoco is None or volta_almoco is None:
            raise ValueError("Informe os horários de saída e volta do almoço.")
        dt_alm_sai = datetime.combine(base, saida_almoco)
        dt_alm_vol = datetime.combine(base, volta_almoco)

        if not (dt_ent < dt_alm_sai <= dt_alm_vol < dt_sai):
            raise ValueError(
                "Ordem de horários inválida: use Entrada < Saída Almoço <= Volta Almoço < Saída Final "
                "(ou desmarque 'Teve parada para almoço?')."
            )

        min_manha = (dt_alm_sai - dt_ent).total_seconds() / 60.0
        min_tarde = (dt_sai - dt_alm_vol).total_seconds() / 60.0
        min_almoco = (dt_alm_vol - dt_alm_sai).total_seconds() / 60.0
        min_trabalhados = min_manha + min_tarde
    else:
        if not (dt_ent < dt_sai):
            raise ValueError("A Saída Final deve ser posterior à Entrada.")
        min_almoco = 0.0
        min_trabalhados = (dt_sai - dt_ent).total_seconds() / 60.0

    total_horas = round(min_trabalhados / 60.0, 2)
    horas_normais = round(min(total_horas, float(jornada_padrao_horas)), 2)
    horas_extras = round(max(0.0, total_horas - float(jornada_padrao_horas)), 2)

    def fmt_hm(minutos: float) -> str:
        m_int = int(round(minutos))
        return f"{m_int // 60}h {m_int % 60:02d}m"

    return {
        "total_horas": total_horas,
        "total_hm": fmt_hm(min_trabalhados),
        "almoco_hm": fmt_hm(min_almoco),
        "horas_normais": horas_normais,
        "horas_extras": horas_extras,
        "entrada_str": entrada.strftime("%H:%M"),
        "saida_almoco_str": saida_almoco.strftime("%H:%M") if (not sem_almoco_efetivo and saida_almoco) else "-",
        "volta_almoco_str": volta_almoco.strftime("%H:%M") if (not sem_almoco_efetivo and volta_almoco) else "-",
        "saida_final_str": saida_final.strftime("%H:%M"),
    }


def _garantir_coluna_data_pagamento(ws) -> None:
    """Garante o cabeçalho Data_Pagamento na coluna P (16) da aba Atelie_Producao_Caixa."""
    cab = ws.row_values(1)
    if len(cab) < 16 or str(cab[15]).strip() == "":
        ws.update_cell(1, 16, "Data_Pagamento")


class ModuloAtelieAdmin:
    def __init__(self, repo: PlanilhaFinanceiraRepo):
        self.repo = repo

    # --------------------------------------------------------------------------
    # 1. PRODUÇÃO, ENCOMENDAS E CAIXA DO ATELIÊ
    # --------------------------------------------------------------------------
    def lancar_atelie(
        self,
        data_mov: date,
        movimento: str,
        categoria_servico: str,
        contratante: str,
        qtd_pecas: float,
        valor_unitario: float,
        status_pagamento: str,
        observacao: str = "",
        data_entrega: Optional[date] = None,
        status_producao: str = "-",
        responsavel_producao: str = "-",
        data_conclusao: Optional[date] = None,
        data_pagamento: Optional[date] = None,
    ) -> str:
        """Registra uma entrada de produção/encomenda ou saída operacional na aba Atelie_Producao_Caixa."""
        data_iso = formatar_data_iso(data_mov)
        mes_ref = extrair_mes_ref(data_iso)
        self.repo.verificar_mes_aberto(mes_ref)

        if data_pagamento is not None:
            pgto_str = formatar_data_iso(data_pagamento)
        elif status_pagamento in ("Recebido", "Pago"):
            pgto_str = data_iso
        else:
            pgto_str = ""

        if pgto_str:
            self.repo.verificar_mes_aberto(extrair_mes_ref(pgto_str))

        if movimento == "Entrada":
            entrega_str = formatar_data_iso(data_entrega) if data_entrega else data_iso
            prod_str = status_producao if status_producao in STATUS_PRODUCAO_OPCOES else "A Fazer"
            resp_str = responsavel_producao.strip() if responsavel_producao.strip() else "Daynna"
            if data_conclusao is not None:
                conclusao_str = formatar_data_iso(data_conclusao)
            elif prod_str in STATUS_CONCLUIDOS:
                conclusao_str = data_iso
            else:
                conclusao_str = ""
        else:
            entrega_str = "-"
            prod_str = "-"
            resp_str = "-"
            conclusao_str = ""

        ws = self.repo.sheet.worksheet("Atelie_Producao_Caixa")
        _garantir_coluna_data_pagamento(ws)

        novo_id, linha = self.repo.gerar_proximo_id("Atelie_Producao_Caixa", "ATL")
        mapa = {
            "A": novo_id,
            "B": data_iso,
            "C": mes_ref,
            "D": movimento,
            "E": categoria_servico,
            "F": contratante,
            "G": float(qtd_pecas),
            "H": round(float(valor_unitario), 2),
            "I": f'=SE(A{linha}="";"";G{linha}*H{linha})',
            "J": status_pagamento,
            "K": observacao,
            "L": entrega_str,
            "M": prod_str,
            "N": resp_str,
            "O": conclusao_str,
            "P": pgto_str,
        }
        self.repo.atualizar_celulas_linha("Atelie_Producao_Caixa", linha, mapa)
        return novo_id

    def registrar_retirada_semanal(
        self,
        data_pagamento: date,
        colaborador: str,
        valor_retirada: float,
        data_inicio_semana: date,
        data_fim_semana: date,
        observacao: str = "",
    ) -> str:
        """Lança o pagamento/adiantamento semanal da funcionária como Saída no caixa do Ateliê."""
        if valor_retirada <= 0:
            raise ValueError("O valor da retirada semanal deve ser maior que zero.")

        periodo_txt = f"Semana {data_inicio_semana.strftime('%d/%m')} a {data_fim_semana.strftime('%d/%m/%Y')}"
        obs_final = f"{periodo_txt} | {observacao.strip()}" if observacao.strip() else periodo_txt

        return self.lancar_atelie(
            data_mov=data_pagamento,
            movimento="Saída",
            categoria_servico=CATEGORIA_RETIRADA_SEMANAL,
            contratante=colaborador.strip(),
            qtd_pecas=1.0,
            valor_unitario=round(float(valor_retirada), 2),
            status_pagamento="Pago",
            observacao=obs_final,
            data_pagamento=data_pagamento,
        )

    def atualizar_status_atelie(
        self,
        atl_id: str,
        novo_status: Optional[str] = None,
        data_efetiva: Optional[date] = None,
        observacao_extra: str = "",
        novo_status_producao: Optional[str] = None,
        novo_responsavel: Optional[str] = None,
        nova_data_entrega: Optional[date] = None,
        data_pagamento: Optional[date] = None,
    ) -> str:
        """Atualiza status financeiro, data de pagamento e/ou status de produção na aba Atelie_Producao_Caixa."""
        ws = self.repo.sheet.worksheet("Atelie_Producao_Caixa")
        _garantir_coluna_data_pagamento(ws)
        valores = ws.get_all_values()

        for idx in range(1, len(valores)):
            row = valores[idx]
            if row and str(row[0]).strip() == atl_id:
                linha_idx = idx + 1
                mes_original = str(row[2]).strip() if len(row) > 2 else ""
                if mes_original:
                    self.repo.verificar_mes_aberto(mes_original)

                mapa: Dict[str, Any] = {}
                st_fin_efetivo = str(row[9]).strip() if len(row) > 9 else ""

                if novo_status is not None and novo_status.strip():
                    st_fin_efetivo = novo_status.strip()
                    mapa["J"] = st_fin_efetivo

                if data_efetiva is not None:
                    nova_data_iso = formatar_data_iso(data_efetiva)
                    novo_mes_ref = extrair_mes_ref(nova_data_iso)
                    self.repo.verificar_mes_aberto(novo_mes_ref)
                    mapa["B"] = nova_data_iso
                    mapa["C"] = novo_mes_ref

                if nova_data_entrega is not None:
                    mapa["L"] = formatar_data_iso(nova_data_entrega)

                if data_pagamento is not None:
                    pgto_iso = formatar_data_iso(data_pagamento)
                    self.repo.verificar_mes_aberto(extrair_mes_ref(pgto_iso))
                    mapa["P"] = pgto_iso
                elif st_fin_efetivo in ("Recebido", "Pago"):
                    pgto_atual = str(row[15]).strip() if len(row) > 15 else ""
                    if not pgto_atual:
                        dt_ref = data_efetiva if data_efetiva is not None else date.today()
                        mapa["P"] = formatar_data_iso(dt_ref)

                if novo_status_producao is not None and novo_status_producao.strip():
                    st_prod = novo_status_producao.strip()
                    mapa["M"] = st_prod
                    conclusao_atual = str(row[14]).strip() if len(row) > 14 else ""
                    if st_prod in STATUS_CONCLUIDOS:
                        if data_efetiva is not None:
                            mapa["O"] = formatar_data_iso(data_efetiva)
                        elif not conclusao_atual:
                            mapa["O"] = formatar_data_iso(date.today())
                    elif st_prod in ("A Fazer", "Em Produção"):
                        mapa["O"] = ""

                if novo_responsavel is not None and novo_responsavel.strip():
                    mapa["N"] = novo_responsavel.strip()

                obs_atual = str(row[10]).strip() if len(row) > 10 else ""
                if observacao_extra.strip():
                    nova_obs = f"{obs_atual} | {observacao_extra.strip()}" if obs_atual else observacao_extra.strip()
                    mapa["K"] = nova_obs

                if mapa:
                    self.repo.atualizar_celulas_linha("Atelie_Producao_Caixa", linha_idx, mapa)
                return atl_id

        raise ValueError(f"Lançamento '{atl_id}' não encontrado na aba Atelie_Producao_Caixa.")

    # --------------------------------------------------------------------------
    # 2. REGISTRO DIÁRIO DE PONTO COM HORÁRIOS (EXCLUSIVO ADMINISTRADOR)
    # --------------------------------------------------------------------------
    def registrar_ponto_admin(
        self,
        data_ponto: date,
        colaborador: str,
        entrada: time,
        saida_final: time,
        teve_almoco: bool = True,
        saida_almoco: Optional[time] = None,
        volta_almoco: Optional[time] = None,
        jornada_padrao_horas: float = 8.0,
        observacao: str = "",
    ) -> Tuple[int, Dict[str, Any]]:
        """Calcula automaticamente as horas e grava o ponto completo na aba Admin_Ponto_Diario."""
        data_iso = formatar_data_iso(data_ponto)
        mes_ref = extrair_mes_ref(data_iso)
        self.repo.verificar_mes_aberto(mes_ref)

        resumo = calcular_jornada_diaria(
            entrada=entrada,
            saida_final=saida_final,
            teve_almoco=teve_almoco,
            saida_almoco=saida_almoco,
            volta_almoco=volta_almoco,
            jornada_padrao_horas=jornada_padrao_horas,
        )

        ws = self.repo.sheet.worksheet("Admin_Ponto_Diario")
        coluna_a = ws.col_values(1)
        linha_vazia = None
        for idx in range(1, len(coluna_a)):
            if str(coluna_a[idx]).strip() == "":
                linha_vazia = idx + 1
                break
        if linha_vazia is None:
            linha_vazia = len(coluna_a) + 1

        mapa = {
            "A": data_iso,
            "C": colaborador,
            "D": resumo["horas_normais"],
            "E": resumo["horas_extras"],
            "F": observacao,
            "G": resumo["entrada_str"],
            "H": resumo["saida_almoco_str"],
            "I": resumo["volta_almoco_str"],
            "J": resumo["saida_final_str"],
        }
        self.repo.atualizar_celulas_linha("Admin_Ponto_Diario", linha_vazia, mapa)
        return linha_vazia, resumo

    # --------------------------------------------------------------------------
    # 3. GESTÃO DE EQUIPE (INCLUI INATIVAR/REATIVAR E EXCLUIR), REGRAS E MESES
    # --------------------------------------------------------------------------
    def cadastrar_colaborador_admin(
        self,
        nome: str,
        cargo: str,
        regime: str,
        meta_horas_mes: float,
        valor_base_mes: float,
        status: str = "Ativo",
    ) -> str:
        """Adiciona um novo colaborador na aba Admin_Equipe."""
        novo_id, linha = self.repo.gerar_proximo_id("Admin_Equipe", "COL")
        valor_hora = round(valor_base_mes / meta_horas_mes, 2) if meta_horas_mes > 0 else 0.0
        mapa = {
            "A": novo_id,
            "B": nome,
            "C": cargo,
            "D": regime,
            "E": float(meta_horas_mes),
            "F": round(float(valor_base_mes), 2),
            "G": valor_hora,
            "H": status,
        }
        self.repo.atualizar_celulas_linha("Admin_Equipe", linha, mapa)
        return novo_id

    def alterar_status_colaborador_admin(self, id_colab: str, novo_status: str) -> None:
        """Ativa ou inativa um colaborador na aba Admin_Equipe preservando o histórico."""
        if novo_status not in ("Ativo", "Inativo"):
            raise ValueError("O status do colaborador deve ser 'Ativo' ou 'Inativo'.")

        ws = self.repo.sheet.worksheet("Admin_Equipe")
        valores = ws.get_all_values()
        for idx in range(1, len(valores)):
            row = valores[idx]
            if row and str(row[0]).strip() == id_colab:
                linha_idx = idx + 1
                self.repo.atualizar_celulas_linha("Admin_Equipe", linha_idx, {"H": novo_status})
                return
        raise ValueError(f"Colaborador '{id_colab}' não encontrado na aba Admin_Equipe.")

    def excluir_colaborador_admin(self, id_colab: str) -> str:
        """Exclui definitivamente um colaborador caso não possua histórico vinculado."""
        ws = self.repo.sheet.worksheet("Admin_Equipe")
        valores = ws.get_all_values()

        linha_alvo = None
        nome_colab = ""
        for idx in range(1, len(valores)):
            row = valores[idx]
            if row and str(row[0]).strip() == id_colab:
                linha_alvo = idx + 1
                nome_colab = str(row[1]).strip() if len(row) > 1 else ""
                break

        if linha_alvo is None:
            raise ValueError(f"Colaborador '{id_colab}' não encontrado na aba Admin_Equipe.")

        df_ponto = self.repo.ler_aba_df("Admin_Ponto_Diario")
        if not df_ponto.empty and "Colaborador" in df_ponto.columns:
            if (df_ponto["Colaborador"].astype(str).str.strip() == nome_colab).any():
                raise ValueError(
                    f"Não é possível excluir '{nome_colab}' porque existem registros de ponto vinculados. "
                    "Altere o status para 'Inativo' para preservá-los no histórico."
                )

        df_atl = self.repo.ler_aba_df("Atelie_Producao_Caixa")
        if not df_atl.empty and "Responsavel_Producao" in df_atl.columns:
            if (df_atl["Responsavel_Producao"].astype(str).str.strip() == nome_colab).any():
                raise ValueError(
                    f"Não é possível excluir '{nome_colab}' porque existem encomendas vinculadas. "
                    "Altere o status para 'Inativo' para preservá-las no histórico."
                )

        ws.delete_rows(linha_alvo)
        return nome_colab

    def alterar_status_mes_admin(
        self,
        mes_ref: str,
        novo_status: str,
        observacao: str = "",
    ) -> None:
        """Abre ou tranca um mês de referência na aba Admin_Controle_Meses."""
        if novo_status not in ("Aberto", "Fechado"):
            raise ValueError("O estado do mês deve ser 'Aberto' ou 'Fechado'.")

        ws = self.repo.sheet.worksheet("Admin_Controle_Meses")
        coluna_a = ws.col_values(1)
        for idx in range(1, len(coluna_a)):
            if str(coluna_a[idx]).strip().startswith(mes_ref):
                linha_idx = idx + 1
                self.repo.atualizar_celulas_linha(
                    "Admin_Controle_Meses",
                    linha_idx,
                    {"B": novo_status, "C": observacao},
                )
                return
        raise ValueError(f"Mês {mes_ref} não encontrado na aba Admin_Controle_Meses.")

    def atualizar_parametro_config(self, chave_sistema: str, novo_valor: Any) -> None:
        """Exclusivo Administrador: atualiza o valor de um parâmetro na aba Admin_Config."""
        ws = self.repo.sheet.worksheet("Admin_Config")
        valores = ws.get_all_values()
        for idx in range(1, len(valores)):
            if len(valores[idx]) >= 2 and str(valores[idx][1]).strip() == chave_sistema:
                linha_idx = idx + 1
                self.repo.atualizar_celulas_linha("Admin_Config", linha_idx, {"C": novo_valor})
                return
        raise ValueError(f"Parâmetro '{chave_sistema}' não encontrado na Admin_Config.")

    # --------------------------------------------------------------------------
    # 4. RELATÓRIO SEMANAL POR FUNCIONÁRIA (META DINÂMICA PELOS DIAS TRABALHADOS)
    # --------------------------------------------------------------------------
    def calcular_relatorio_semanal_funcionario(
        self,
        data_inicio: date,
        data_fim: date,
        colaborador: str = "Daynna",
        meta_horas_semana: Optional[float] = None,
    ) -> Dict[str, Any]:
        """
        Calcula o relatório semanal automaticamente para qualquer colaboradora:
        1. Se meta_horas_semana for None, calcula automaticamente pelos dias trabalhados
           no ponto dentro da semana: Dias_Trabalhados_Semana * (Meta_Horas_Mes / 22).
        2. Desconta a cota proporcional do gasto fixo: (Gasto_Fixo_Mensal / Dias_Mes) * Dias_Semana.
        3. Compensa as horas do período inteiro: só gera hora extra se o total de horas
           trabalhadas na semana ultrapassar a meta calculada pelos dias trabalhados.
        """
        if data_fim < data_inicio:
            raise ValueError("A data final deve ser igual ou posterior à data inicial.")

        config = self.repo.carregar_config()
        custo_fixo_mensal = float(config.get("custo_fixo_atelie", 790.0))
        reserva_min_atelie = float(config.get("reserva_min_atelie", 2370.0))

        df_equipe = self.repo.ler_aba_df("Admin_Equipe")
        qtd_ativos = 1
        regime = "Pró-labore"
        cargo = ""
        meta_horas_mes = float(config.get("meta_horas_atelie", 176.0))
        valor_base_mes = float(config.get("teto_prolabore_atelie", 1621.0))

        if not df_equipe.empty:
            if "Status" in df_equipe.columns:
                ativos = df_equipe[df_equipe["Status"].astype(str).str.strip() == "Ativo"]
                if len(ativos) > 0:
                    qtd_ativos = len(ativos)

            if "Nome" in df_equipe.columns:
                linha_colab = df_equipe[df_equipe["Nome"].astype(str).str.strip() == colaborador.strip()]
                if not linha_colab.empty:
                    r_c = linha_colab.iloc[0]
                    regime = str(r_c.get("Regime", "Pró-labore")).strip() or "Pró-labore"
                    cargo = str(r_c.get("Cargo_Funcao", "")).strip()
                    m_h = parse_brl_float(r_c.get("Meta_Horas_Mes", 0))
                    v_b = parse_brl_float(r_c.get("Valor_Base_Mes", 0))
                    if m_h > 0:
                        meta_horas_mes = m_h
                    if v_b > 0:
                        valor_base_mes = v_b

        eh_prolabore = regime.strip().lower() in ("pró-labore", "pro-labore", "prolabore")
        valor_hora = round(valor_base_mes / meta_horas_mes, 4) if meta_horas_mes > 0 else 0.0
        jornada_diaria_ref = round(meta_horas_mes / 22.0, 2) if meta_horas_mes > 0 else 8.0

        dias_periodo = (data_fim - data_inicio).days + 1
        dias_mes_ref = calendar.monthrange(data_inicio.year, data_inicio.month)[1]

        custo_fixo_atelie_semana = 0.0
        dia_cursor = data_inicio
        while dia_cursor <= data_fim:
            dias_no_mes_cursor = calendar.monthrange(dia_cursor.year, dia_cursor.month)[1]
            custo_fixo_atelie_semana += custo_fixo_mensal / dias_no_mes_cursor
            dia_cursor += timedelta(days=1)

        custo_fixo_atelie_semana = round(custo_fixo_atelie_semana, 2)
        fator_rateio = 1.0 / max(1, qtd_ativos)
        custo_fixo_funcionario = round(custo_fixo_atelie_semana * fator_rateio, 2)
        custo_fixo_diario = round((custo_fixo_mensal / dias_mes_ref) * fator_rateio, 2)

        df_atl = self.repo.ler_aba_df("Atelie_Producao_Caixa")
        recebido_atelie_semana = 0.0
        a_receber_atelie_semana = 0.0
        recebido_colab_semana = 0.0
        a_receber_colab_semana = 0.0
        pecas_concluidas = 0.0
        retiradas_ja_pagas = 0.0

        if not df_atl.empty:
            for _, r in df_atl.iterrows():
                mov = str(r.get("Movimento", "")).strip()
                cat = str(r.get("Categoria_Servico", "")).strip()
                parte = str(r.get("Contratante_Cliente", "")).strip()
                dt_reg = parse_data_planilha(r.get("Data", ""))
                dt_pgto = parse_data_planilha(r.get("Data_Pagamento", ""))
                tot = parse_brl_float(r.get("Valor_Total", 0))
                st_fin = str(r.get("Status_Pagamento", "")).strip()

                dt_caixa = dt_pgto if (st_fin in ("Recebido", "Pago") and dt_pgto is not None) else dt_reg
                dt_venc = dt_pgto if dt_pgto is not None else dt_reg

                if mov == "Saída" and cat == CATEGORIA_RETIRADA_SEMANAL:
                    if parte == colaborador and st_fin == "Pago":
                        if dt_caixa is not None and data_inicio <= dt_caixa <= data_fim:
                            retiradas_ja_pagas += tot
                    continue

                if mov != "Entrada":
                    continue

                resp = str(r.get("Responsavel_Producao", "")).strip() or "Daynna"
                eh_da_colab = (qtd_ativos == 1) or (resp == colaborador)

                if st_fin == "Recebido" and dt_caixa is not None and data_inicio <= dt_caixa <= data_fim:
                    recebido_atelie_semana += tot
                    if eh_da_colab:
                        recebido_colab_semana += tot
                elif st_fin == "A Receber" and dt_venc is not None and data_inicio <= dt_venc <= data_fim:
                    a_receber_atelie_semana += tot
                    if eh_da_colab:
                        a_receber_colab_semana += tot

                st_prod = str(r.get("Status_Producao", "")).strip()
                if st_prod in STATUS_CONCLUIDOS and eh_da_colab:
                    dt_conc = parse_data_planilha(r.get("Data_Conclusao", "")) or dt_reg
                    if dt_conc is not None and data_inicio <= dt_conc <= data_fim:
                        pecas_concluidas += parse_brl_float(r.get("Qtd_Pecas", 0))

        df_ponto = self.repo.ler_aba_df("Admin_Ponto_Diario")
        horas_brutas_sem = 0.0
        datas_trabalhadas_sem = set()
        if not df_ponto.empty:
            for _, p in df_ponto.iterrows():
                if str(p.get("Colaborador", "")).strip() != colaborador:
                    continue
                dt_p = parse_data_planilha(p.get("Data", ""))
                if dt_p is not None and data_inicio <= dt_p <= data_fim:
                    h_n = parse_brl_float(p.get("Horas_Normais", 0))
                    h_e = parse_brl_float(p.get("Horas_Extras", 0))
                    horas_brutas_sem += (h_n + h_e)
                    datas_trabalhadas_sem.add(dt_p)

        horas_brutas_sem = round(horas_brutas_sem, 2)
        dias_trabalhados_sem = len(datas_trabalhadas_sem)

        if meta_horas_semana is None:
            meta_sem = round(dias_trabalhados_sem * jornada_diaria_ref, 2)
            origem_meta_sem = f"{dias_trabalhados_sem} dia(s) × {jornada_diaria_ref:g}h/dia"
        else:
            meta_sem = max(0.0, float(meta_horas_semana))
            origem_meta_sem = "Manual"

        horas_regulares_sem = round(min(horas_brutas_sem, meta_sem), 2) if meta_sem > 0 else horas_brutas_sem
        horas_extras_compensadas_sem = round(max(0.0, horas_brutas_sem - meta_sem), 2) if meta_sem > 0 else 0.0

        if regime == "Diária":
            valor_diaria = (valor_base_mes / 22.0) if valor_base_mes > 300.0 else valor_base_mes
            teto_horas_semana = round(valor_diaria * dias_trabalhados_sem, 2)
        else:
            teto_horas_semana = round(valor_hora * horas_regulares_sem, 2)

        saldo_caixa_atelie_pos_fixo = round(recebido_atelie_semana - custo_fixo_atelie_semana, 2)
        saldo_pos_fixo_colab = round(recebido_colab_semana - custo_fixo_funcionario, 2)

        caixa_base_liberacao = max(0.0, saldo_pos_fixo_colab) if eh_prolabore else max(0.0, saldo_caixa_atelie_pos_fixo)
        remuneracao_bruta_semana = round(min(caixa_base_liberacao, teto_horas_semana), 2)

        saldo_apos_retiradas = round(remuneracao_bruta_semana - retiradas_ja_pagas, 2)
        disponivel_saque = round(max(0.0, saldo_apos_retiradas), 2)
        falta_cobrir = round(max(0.0, -saldo_pos_fixo_colab), 2)

        retido_caixa_atelie = round(
            max(0.0, saldo_caixa_atelie_pos_fixo - max(remuneracao_bruta_semana, retiradas_ja_pagas)),
            2,
        )

        return {
            "data_inicio": data_inicio,
            "data_fim": data_fim,
            "colaborador": colaborador,
            "cargo": cargo,
            "regime": regime,
            "eh_prolabore": eh_prolabore,
            "qtd_ativos": qtd_ativos,
            "meta_horas_mes": round(meta_horas_mes, 2),
            "jornada_diaria_ref": jornada_diaria_ref,
            "meta_horas_semana": round(meta_sem, 2),
            "origem_meta_sem": origem_meta_sem,
            "valor_base_mes": round(valor_base_mes, 2),
            "valor_hora": round(valor_hora, 2),
            "dias_periodo": dias_periodo,
            "dias_mes_ref": dias_mes_ref,
            "dias_trabalhados_sem": dias_trabalhados_sem,
            "custo_fixo_mensal": round(custo_fixo_mensal, 2),
            "reserva_min_atelie": round(reserva_min_atelie, 2),
            "custo_fixo_diario": custo_fixo_diario,
            "custo_fixo_atelie_semana": custo_fixo_atelie_semana,
            "custo_fixo_semana": custo_fixo_funcionario,
            "recebido_atelie_semana": round(recebido_atelie_semana, 2),
            "a_receber_atelie_semana": round(a_receber_atelie_semana, 2),
            "recebido_semana": round(recebido_colab_semana, 2),
            "a_receber_semana": round(a_receber_colab_semana, 2),
            "saldo_caixa_atelie_pos_fixo": saldo_caixa_atelie_pos_fixo,
            "saldo_pos_fixo_colab": saldo_pos_fixo_colab,
            "teto_horas_semana": teto_horas_semana,
            "remuneracao_bruta_semana": remuneracao_bruta_semana,
            "retido_caixa_atelie": retido_caixa_atelie,
            "retiradas_ja_pagas": round(retiradas_ja_pagas, 2),
            "disponivel_saque": disponivel_saque,
            "falta_cobrir": falta_cobrir,
            "pecas_concluidas": round(pecas_concluidas, 1),
            "horas_trabalhadas_sem": horas_brutas_sem,
            "horas_normais": horas_regulares_sem,
            "horas_extras": horas_extras_compensadas_sem,
        }

    # --------------------------------------------------------------------------
    # 5. ESTOQUE & INSUMOS DO ATELIÊ (Atelie_Estoque_Insumos)
    # --------------------------------------------------------------------------
    def _garantir_aba_estoque(self):
        """Retorna a worksheet Atelie_Estoque_Insumos, criando cabeçalhos se necessário."""
        cabecalhos = [
            "ID_Mov",
            "Data",
            "Mes_Ref",
            "Tipo_Movimento",
            "Insumo",
            "Categoria_Insumo",
            "Unidade",
            "Quantidade",
            "Custo_Unitario",
            "Custo_Total",
            "Pedido_Ref",
            "Estoque_Minimo",
            "Observacao",
        ]
        try:
            ws = self.repo.sheet.worksheet("Atelie_Estoque_Insumos")
        except Exception:
            ws = self.repo.sheet.add_worksheet(title="Atelie_Estoque_Insumos", rows=500, cols=13)
            ws.update("A1:M1", [cabecalhos])
            return ws

        cab_atual = ws.row_values(1)
        if not cab_atual or str(cab_atual[0]).strip() == "":
            ws.update("A1:M1", [cabecalhos])
        return ws

    def registrar_movimento_estoque(
        self,
        data_mov: date,
        tipo_movimento: str,
        insumo: str,
        categoria_insumo: str,
        unidade: str,
        quantidade: float,
        custo_unitario: float = 0.0,
        pedido_ref: str = "-",
        estoque_minimo: float = 0.0,
        observacao: str = "",
        lancar_saida_caixa: bool = False,
        fornecedor: str = "Armarinho / Fornecedor",
        status_pagamento_caixa: str = "Pago",
    ) -> Tuple[str, Optional[str]]:
        """
        Registra entrada (compra), consumo/uso ou ajuste na aba Atelie_Estoque_Insumos.
        Se lancar_saida_caixa=True em uma compra, lança também a saída financeira no Ateliê.
        """
        if not insumo.strip():
            raise ValueError("Informe o nome do insumo.")
        if quantidade <= 0:
            raise ValueError("A quantidade deve ser maior que zero.")

        data_iso = formatar_data_iso(data_mov)
        mes_ref = extrair_mes_ref(data_iso)
        self.repo.verificar_mes_aberto(mes_ref)

        self._garantir_aba_estoque()
        novo_id, linha = self.repo.gerar_proximo_id("Atelie_Estoque_Insumos", "EST")

        qtd_val = round(float(quantidade), 3)
        unit_val = round(float(custo_unitario), 2)
        ped_str = pedido_ref.strip() if pedido_ref.strip() else "-"

        mapa = {
            "A": novo_id,
            "B": data_iso,
            "C": mes_ref,
            "D": tipo_movimento,
            "E": insumo.strip(),
            "F": categoria_insumo,
            "G": unidade,
            "H": qtd_val,
            "I": unit_val,
            "J": f'=SE(A{linha}="";"";H{linha}*I{linha})',
            "K": ped_str,
            "L": round(float(estoque_minimo), 2),
            "M": observacao.strip(),
        }
        self.repo.atualizar_celulas_linha("Atelie_Estoque_Insumos", linha, mapa)

        atl_id_gerado = None
        if lancar_saida_caixa and tipo_movimento == "Compra / Entrada" and (qtd_val * unit_val) > 0:
            obs_caixa = f"[{novo_id}] {insumo.strip()} ({qtd_val:g} {unidade})"
            if observacao.strip():
                obs_caixa += f" | {observacao.strip()}"
            atl_id_gerado = self.lancar_atelie(
                data_mov=data_mov,
                movimento="Saída",
                categoria_servico="Insumos / Aviamentos",
                contratante=fornecedor.strip() or "Fornecedor de Insumos",
                qtd_pecas=qtd_val,
                valor_unitario=unit_val,
                status_pagamento=status_pagamento_caixa,
                observacao=obs_caixa,
                data_pagamento=data_mov if status_pagamento_caixa == "Pago" else None,
            )

        return novo_id, atl_id_gerado

    def resumir_estoque_insumos(self, mes_ref: Optional[str] = None) -> Dict[str, Any]:
        """Consolida saldo atual de cada insumo, alertas de reposição e consumo no mês."""
        try:
            df_est = self.repo.ler_aba_df("Atelie_Estoque_Insumos")
        except Exception:
            df_est = None

        if df_est is None or df_est.empty:
            return {
                "itens": [],
                "custo_compras_mes": 0.0,
                "custo_consumo_mes": 0.0,
                "itens_em_alerta": 0,
                "valor_total_estoque": 0.0,
            }

        saldos: Dict[str, Dict[str, Any]] = {}
        custo_compras_mes = 0.0
        custo_consumo_mes = 0.0

        for _, r in df_est.iterrows():
            nome = str(r.get("Insumo", "")).strip()
            if not nome:
                continue
            chave = nome.lower()
            tipo = str(r.get("Tipo_Movimento", "")).strip()
            cat = str(r.get("Categoria_Insumo", "Outros Insumos")).strip()
            unid = str(r.get("Unidade", "unid")).strip()
            qtd = parse_brl_float(r.get("Quantidade", 0))
            custo_u = parse_brl_float(r.get("Custo_Unitario", 0))
            custo_t = parse_brl_float(r.get("Custo_Total", 0))
            if custo_t <= 0 and qtd > 0 and custo_u > 0:
                custo_t = round(qtd * custo_u, 2)
            est_min = parse_brl_float(r.get("Estoque_Minimo", 0))
            m_row = str(r.get("Mes_Ref", "")).strip()[:7]

            if chave not in saldos:
                saldos[chave] = {
                    "Insumo": nome,
                    "Categoria": cat,
                    "Unidade": unid,
                    "Entradas": 0.0,
                    "Consumo_Total": 0.0,
                    "Consumo_Mes": 0.0,
                    "Custo_Consumo_Mes": 0.0,
                    "Saldo_Atual": 0.0,
                    "Ultimo_Custo_Unit": custo_u,
                    "Estoque_Minimo": est_min,
                }

            item = saldos[chave]
            if est_min > 0:
                item["Estoque_Minimo"] = est_min
            if custo_u > 0:
                item["Ultimo_Custo_Unit"] = custo_u
            if unid:
                item["Unidade"] = unid
            if cat:
                item["Categoria"] = cat

            if tipo == "Compra / Entrada":
                item["Entradas"] += qtd
                item["Saldo_Atual"] += qtd
                if mes_ref and m_row == mes_ref:
                    custo_compras_mes += custo_t
            elif tipo == "Consumo / Uso":
                item["Consumo_Total"] += qtd
                item["Saldo_Atual"] -= qtd
                custo_efetivo_uso = custo_t if custo_t > 0 else round(qtd * item["Ultimo_Custo_Unit"], 2)
                if mes_ref and m_row == mes_ref:
                    item["Consumo_Mes"] += qtd
                    item["Custo_Consumo_Mes"] += custo_efetivo_uso
                    custo_consumo_mes += custo_efetivo_uso
            elif tipo == "Ajuste (+)":
                item["Saldo_Atual"] += qtd
            elif tipo == "Ajuste (-)":
                item["Saldo_Atual"] -= qtd

        lista_itens: List[Dict[str, Any]] = []
        itens_em_alerta = 0
        valor_total_estoque = 0.0

        for item in saldos.values():
            saldo = round(item["Saldo_Atual"], 3)
            minimo = round(item["Estoque_Minimo"], 3)
            val_est = round(max(0.0, saldo) * item["Ultimo_Custo_Unit"], 2)
            valor_total_estoque += val_est

            if saldo <= 0:
                status_est = "🔴 Zerado"
                itens_em_alerta += 1
            elif minimo > 0 and saldo <= minimo:
                status_est = "🟠 Repor (Baixo)"
                itens_em_alerta += 1
            else:
                status_est = "🟢 OK"

            lista_itens.append(
                {
                    "Status": status_est,
                    "Insumo": item["Insumo"],
                    "Categoria": item["Categoria"],
                    "Unidade": item["Unidade"],
                    "Saldo_Atual": saldo,
                    "Estoque_Minimo": minimo,
                    "Ultimo_Custo_Unit": round(item["Ultimo_Custo_Unit"], 2),
                    "Valor_Em_Estoque": val_est,
                    "Consumo_Mes": round(item["Consumo_Mes"], 3),
                    "Custo_Consumo_Mes": round(item["Custo_Consumo_Mes"], 2),
                    "Consumo_Total": round(item["Consumo_Total"], 3),
                }
            )

        lista_itens.sort(key=lambda x: (0 if x["Status"].startswith("🔴") else (1 if x["Status"].startswith("🟠") else 2), x["Insumo"]))

        return {
            "itens": lista_itens,
            "custo_compras_mes": round(custo_compras_mes, 2),
            "custo_consumo_mes": round(custo_consumo_mes, 2),
            "itens_em_alerta": itens_em_alerta,
            "valor_total_estoque": round(valor_total_estoque, 2),
        }

    # --------------------------------------------------------------------------
    # 6. AUDITORIA COMPLETA E DADOS ANALÍTICOS PARA GRÁFICOS DO ADMINISTRADOR
    # --------------------------------------------------------------------------
    def gerar_auditoria_administrativa(self, mes_ref: str) -> Dict[str, Any]:
        """
        Gera indicadores gerenciais, tabelas para gráficos e alertas de auditoria
        para o administrador acompanhar equipe, categorias, insumos e saúde do caixa.
        """
        config = self.repo.carregar_config()
        df_atl = self.repo.ler_aba_df("Atelie_Producao_Caixa")
        df_ponto = self.repo.ler_aba_df("Admin_Ponto_Diario")
        df_equipe = self.repo.ler_aba_df("Admin_Equipe")

        hoje = date.today()
        alertas: List[Dict[str, str]] = []

        nomes_colab: List[str] = []
        mapa_equipe: Dict[str, Dict[str, Any]] = {}
        if not df_equipe.empty and "Nome" in df_equipe.columns:
            for _, r in df_equipe.iterrows():
                nome = str(r.get("Nome", "")).strip()
                if not nome:
                    continue
                nomes_colab.append(nome)
                m_h = parse_brl_float(r.get("Meta_Horas_Mes", 176)) or 176.0
                v_b = parse_brl_float(r.get("Valor_Base_Mes", 1621)) or 1621.0
                mapa_equipe[nome] = {
                    "regime": str(r.get("Regime", "Pró-labore")).strip(),
                    "status": str(r.get("Status", "Ativo")).strip(),
                    "meta_horas": m_h,
                    "valor_base": v_b,
                    "valor_hora": round(v_b / m_h, 2) if m_h > 0 else 0.0,
                }
        if not nomes_colab:
            nomes_colab = ["Daynna"]
            mapa_equipe["Daynna"] = {
                "regime": "Pró-labore",
                "status": "Ativo",
                "meta_horas": 176.0,
                "valor_base": 1621.0,
                "valor_hora": 9.21,
            }

        rendimento_equipe: List[Dict[str, Any]] = []
        for nome in nomes_colab:
            info_eq = mapa_equipe[nome]
            prod = self.calcular_produtividade_equipe(mes_ref, nome)
            fecho = self.calcular_fechamento_atelie(mes_ref, nome)
            horas_tot = float(fecho.get("horas_trabalhadas_mes", 0.0))
            custo_rem = float(fecho.get("salario_liberado", 0.0))
            val_prod = float(prod.get("valor_produzido", 0.0))
            retorno_por_real = round(val_prod / custo_rem, 2) if custo_rem > 0 else 0.0

            if horas_tot > 0 or val_prod > 0 or info_eq["status"] == "Ativo":
                rendimento_equipe.append(
                    {
                        "Colaboradora": nome,
                        "Regime": info_eq["regime"],
                        "Dias_Trabalhados": prod["dias_trabalhados"],
                        "Horas_Totais": horas_tot,
                        "Horas_Regulares": fecho["horas_normais"],
                        "Horas_Extras": fecho["horas_extras"],
                        "Pecas_Concluidas": prod["pecas_concluidas"],
                        "Media_Pecas_Dia": prod["media_pecas_dia"],
                        "Pecas_Por_Hora": prod["pecas_por_hora"],
                        "Valor_Produzido_RS": val_prod,
                        "Remuneracao_Liberada_RS": custo_rem,
                        "Retorno_Por_Real_Pago": retorno_por_real,
                    }
                )

        cat_mes: Dict[str, Dict[str, Any]] = {}
        cat_geral: Dict[str, Dict[str, Any]] = {}

        if not df_atl.empty:
            for _, r in df_atl.iterrows():
                atl_id = str(r.get("ID", "")).strip()
                mov = str(r.get("Movimento", "")).strip()
                cat = str(r.get("Categoria_Servico", "Outros")).strip() or "Outros"
                cli = str(r.get("Contratante_Cliente", "")).strip()
                qtd = parse_brl_float(r.get("Qtd_Pecas", 0))
                tot = parse_brl_float(r.get("Valor_Total", 0))
                st_fin = str(r.get("Status_Pagamento", "")).strip()
                st_prod = str(r.get("Status_Producao", "")).strip()
                dt_iso = str(r.get("Data", "")).strip()
                dt_ent = parse_data_planilha(r.get("Data_Entrega", ""))
                dt_pgto = parse_data_planilha(r.get("Data_Pagamento", ""))
                m_ref_row = str(r.get("Mes_Ref", "")).strip()[:7] or extrair_mes_ref(dt_iso)

                if mov == "Entrada":
                    for target_dict, cond in ((cat_geral, True), (cat_mes, m_ref_row == mes_ref)):
                        if not cond:
                            continue
                        if cat not in target_dict:
                            target_dict[cat] = {
                                "Categoria": cat,
                                "Qtd_Pedidos": 0,
                                "Qtd_Pecas": 0.0,
                                "Faturamento_Total": 0.0,
                                "Recebido": 0.0,
                                "A_Receber": 0.0,
                            }
                        d = target_dict[cat]
                        d["Qtd_Pedidos"] += 1
                        d["Qtd_Pecas"] += qtd
                        d["Faturamento_Total"] += tot
                        if st_fin == "Recebido":
                            d["Recebido"] += tot
                        elif st_fin == "A Receber":
                            d["A_Receber"] += tot

                    if st_prod in ("A Fazer", "Em Produção") and dt_ent is not None and dt_ent < hoje:
                        alertas.append(
                            {
                                "Severidade": "🔴 Crítico",
                                "Tipo": "Encomenda Atrasada",
                                "Referencia": f"{atl_id} ({cli})",
                                "Detalhe": f"Prazo venceu em {dt_ent.strftime('%d/%m/%Y')} ({(hoje - dt_ent).days}d de atraso) — status: {st_prod}.",
                            }
                        )
                    if st_prod == "Entregue" and st_fin == "A Receber":
                        if dt_pgto is not None and dt_pgto < hoje:
                            alertas.append(
                                {
                                    "Severidade": "🔴 Crítico",
                                    "Tipo": "Recebimento Vencido (Já Entregue)",
                                    "Referencia": f"{atl_id} ({cli})",
                                    "Detalhe": f"Peça já entregue, mas R$ {tot:.2f} venceu em {dt_pgto.strftime('%d/%m/%Y')} e segue 'A Receber'.",
                                }
                            )
                        elif dt_pgto is None:
                            alertas.append(
                                {
                                    "Severidade": "🟡 Atenção",
                                    "Tipo": "Entregue sem Data de Pagamento",
                                    "Referencia": f"{atl_id} ({cli})",
                                    "Detalhe": f"Peça entregue com R$ {tot:.2f} 'A Receber', mas sem Data_Pagamento prevista preenchida.",
                                }
                            )
                    if tot <= 0:
                        alertas.append(
                            {
                                "Severidade": "🟡 Atenção",
                                "Tipo": "Lançamento Zerado",
                                "Referencia": f"{atl_id} ({cli})",
                                "Detalhe": "Valor_Total está R$ 0,00. Verifique quantidade e valor unitário.",
                            }
                        )

        def finalizar_categorias(mapa_cat: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
            saida = []
            for d in mapa_cat.values():
                peds = d["Qtd_Pedidos"]
                pcs = d["Qtd_Pecas"]
                fat = round(d["Faturamento_Total"], 2)
                saida.append(
                    {
                        "Categoria": d["Categoria"],
                        "Qtd_Pedidos": peds,
                        "Qtd_Pecas": round(pcs, 1),
                        "Faturamento_Total": fat,
                        "Recebido": round(d["Recebido"], 2),
                        "A_Receber": round(d["A_Receber"], 2),
                        "Ticket_Medio_Pedido": round(fat / peds, 2) if peds > 0 else 0.0,
                        "Valor_Medio_Peca": round(fat / pcs, 2) if pcs > 0 else 0.0,
                    }
                )
            saida.sort(key=lambda x: x["Faturamento_Total"], reverse=True)
            return saida

        if not df_ponto.empty:
            datas_vistas = set()
            for _, p in df_ponto.iterrows():
                colab_p = str(p.get("Colaborador", "")).strip()
                dt_p = str(p.get("Data", "")).strip()[:10]
                h_n = parse_brl_float(p.get("Horas_Normais", 0))
                h_e = parse_brl_float(p.get("Horas_Extras", 0))
                tot_h = h_n + h_e
                chave_dup = (colab_p, dt_p)
                if dt_p and chave_dup in datas_vistas:
                    alertas.append(
                        {
                            "Severidade": "🔴 Crítico",
                            "Tipo": "Ponto Duplicado no Mesmo Dia",
                            "Referencia": f"{colab_p} em {dt_p}",
                            "Detalhe": "Existem dois registros de ponto para a mesma colaboradora nesta data.",
                        }
                    )
                datas_vistas.add(chave_dup)
                if tot_h > 11.0:
                    alertas.append(
                        {
                            "Severidade": "🟡 Atenção",
                            "Tipo": "Jornada Diária Elevada",
                            "Referencia": f"{colab_p} em {dt_p}",
                            "Detalhe": f"Total registrado de {tot_h:.2f}h no dia. Confira os horários de entrada e saída.",
                        }
                    )

        resumo_est = self.resumir_estoque_insumos(mes_ref=mes_ref)
        for item_est in resumo_est["itens"]:
            if item_est["Status"].startswith("🔴"):
                alertas.append(
                    {
                        "Severidade": "🔴 Crítico",
                        "Tipo": "Insumo Zerado no Estoque",
                        "Referencia": item_est["Insumo"],
                        "Detalhe": f"Saldo atual: {item_est['Saldo_Atual']:g} {item_est['Unidade']} (mínimo: {item_est['Estoque_Minimo']:g}).",
                    }
                )
            elif item_est["Status"].startswith("🟠"):
                alertas.append(
                    {
                        "Severidade": "🟡 Atenção",
                        "Tipo": "Estoque Abaixo do Mínimo",
                        "Referencia": item_est["Insumo"],
                        "Detalhe": f"Saldo atual: {item_est['Saldo_Atual']:g} {item_est['Unidade']} (mínimo: {item_est['Estoque_Minimo']:g}).",
                    }
                )

        fecho_principal = self.calcular_fechamento_atelie(mes_ref, nomes_colab[0])
        total_remuneracao_mes = sum(x["Remuneracao_Liberada_RS"] for x in rendimento_equipe)
        custo_insumos_mes = resumo_est["custo_consumo_mes"]
        custo_fixo_ref = float(config.get("custo_fixo_atelie", 790.0))
        fat_recebido_mes = fecho_principal["faturamento_recebido"]
        resultado_liquido_real = round(
            fat_recebido_mes - custo_fixo_ref - total_remuneracao_mes - custo_insumos_mes,
            2,
        )

        return {
            "mes_ref": mes_ref,
            "rendimento_equipe": rendimento_equipe,
            "categorias_mes": finalizar_categorias(cat_mes),
            "categorias_geral": finalizar_categorias(cat_geral),
            "estoque": resumo_est,
            "alertas_auditoria": alertas,
            "dre_resumo": {
                "faturamento_recebido": fat_recebido_mes,
                "faturamento_a_receber": fecho_principal["faturamento_a_receber"],
                "custo_fixo": custo_fixo_ref,
                "remuneracao_equipe": round(total_remuneracao_mes, 2),
                "insumos_consumidos": custo_insumos_mes,
                "resultado_liquido_real": resultado_liquido_real,
            },
        }

    # --------------------------------------------------------------------------
    # 7. APURAÇÃO MENSAL, PRODUTIVIDADE DIÁRIA E TRAVAS DO ATELIÊ
    # --------------------------------------------------------------------------
    def calcular_produtividade_equipe(
        self,
        mes_ref: str,
        colaborador: str = "Daynna",
    ) -> Dict[str, Any]:
        """Calcula a média de produção diária (peças/dia e R$/dia) e ritmo por hora da funcionária."""
        config = self.repo.carregar_config()
        df_atl = self.repo.ler_aba_df("Atelie_Producao_Caixa")
        df_ponto = self.repo.ler_aba_df("Admin_Ponto_Diario")

        pecas_concluidas = 0.0
        valor_produzido = 0.0
        pecas_fila = 0.0
        pedidos_fila = 0
        datas_conclusao = set()

        if not df_atl.empty:
            for _, r in df_atl.iterrows():
                if str(r.get("Movimento", "")).strip() != "Entrada":
                    continue

                resp = str(r.get("Responsavel_Producao", "")).strip()
                if not resp:
                    resp = "Daynna"
                if resp != colaborador:
                    continue

                st_prod = str(r.get("Status_Producao", "")).strip()
                qtd = parse_brl_float(r.get("Qtd_Pecas", 0))
                val_tot = parse_brl_float(r.get("Valor_Total", 0))

                if st_prod in ("A Fazer", "Em Produção"):
                    pecas_fila += qtd
                    pedidos_fila += 1
                elif st_prod in STATUS_CONCLUIDOS:
                    dt_conc = str(r.get("Data_Conclusao", "")).strip()
                    mes_conc = extrair_mes_ref(dt_conc) if len(dt_conc) >= 7 else str(r.get("Mes_Ref", "")).strip()[:7]
                    if mes_conc == mes_ref:
                        pecas_concluidas += qtd
                        valor_produzido += val_tot
                        data_ref_dia = dt_conc[:10] if len(dt_conc) >= 10 else str(r.get("Data", "")).strip()[:10]
                        if data_ref_dia:
                            datas_conclusao.add(data_ref_dia)

        dias_ponto = 0
        horas_trabalhadas = 0.0
        if not df_ponto.empty:
            df_p_mes = df_ponto[
                (df_ponto["Mes_Ref"] == mes_ref)
                & (df_ponto["Colaborador"] == colaborador)
            ]
            if not df_p_mes.empty:
                datas_ponto = {
                    str(d).strip()[:10]
                    for d in df_p_mes["Data"].dropna().tolist()
                    if str(d).strip()
                }
                dias_ponto = len(datas_ponto)
                h_norm = sum(parse_brl_float(x) for x in df_p_mes["Horas_Normais"])
                h_ext = sum(parse_brl_float(x) for x in df_p_mes["Horas_Extras"])
                horas_trabalhadas = round(h_norm + h_ext, 2)

        if dias_ponto > 0:
            dias_base = dias_ponto
            origem_dias = "Ponto Diário"
        else:
            dias_base = len(datas_conclusao)
            origem_dias = "Dias com Entrega"

        media_pecas_dia = round(pecas_concluidas / dias_base, 2) if dias_base > 0 else 0.0
        media_valor_dia = round(valor_produzido / dias_base, 2) if dias_base > 0 else 0.0
        pecas_por_hora = round(pecas_concluidas / horas_trabalhadas, 2) if horas_trabalhadas > 0 else 0.0

        meta_diaria = config.get("meta_diaria_atelie", 109.59)
        pct_meta_diaria = round((media_valor_dia / meta_diaria) * 100, 1) if meta_diaria > 0 else 0.0

        return {
            "mes_ref": mes_ref,
            "colaborador": colaborador,
            "pecas_concluidas": round(pecas_concluidas, 1),
            "valor_produzido": round(valor_produzido, 2),
            "dias_trabalhados": dias_base,
            "origem_dias": origem_dias,
            "horas_trabalhadas": horas_trabalhadas,
            "media_pecas_dia": media_pecas_dia,
            "media_valor_dia": media_valor_dia,
            "pecas_por_hora": pecas_por_hora,
            "meta_diaria_ref": round(meta_diaria, 2),
            "pct_meta_diaria": pct_meta_diaria,
            "pecas_fila": round(pecas_fila, 1),
            "pedidos_fila": pedidos_fila,
        }

    def calcular_fechamento_atelie(
        self,
        mes_ref: str,
        colaborador: str = "Daynna",
        reserva_acumulada_anterior: float = 0.0,
    ) -> Dict[str, Any]:
        """
        Calcula o pró-labore liberado (com compensação de horas até a meta mensal de 176h,
        descontando retiradas semanais e respeitando Data_Pagamento) e valida horas extras.
        """
        config = self.repo.carregar_config()
        df_atl = self.repo.ler_aba_df("Atelie_Producao_Caixa")
        df_ponto = self.repo.ler_aba_df("Admin_Ponto_Diario")

        faturamento_recebido = 0.0
        faturamento_a_receber = 0.0
        saidas_operacionais_mes = 0.0
        retiradas_semanais_mes = 0.0

        if not df_atl.empty:
            for _, r in df_atl.iterrows():
                tot = parse_brl_float(r.get("Valor_Total", 0))
                mov = str(r.get("Movimento", "")).strip()
                cat = str(r.get("Categoria_Servico", "")).strip()
                parte = str(r.get("Contratante_Cliente", "")).strip()
                st = str(r.get("Status_Pagamento", "")).strip()
                dt_iso = str(r.get("Data", "")).strip()
                dt_pgto = parse_data_planilha(r.get("Data_Pagamento", ""))

                mes_efetivo = (
                    dt_pgto.strftime("%Y-%m")
                    if (st in ("Recebido", "Pago") and dt_pgto is not None)
                    else (str(r.get("Mes_Ref", "")).strip()[:7] or extrair_mes_ref(dt_iso))
                )
                mes_vencimento = (
                    dt_pgto.strftime("%Y-%m")
                    if dt_pgto is not None
                    else (str(r.get("Mes_Ref", "")).strip()[:7] or extrair_mes_ref(dt_iso))
                )

                if mov == "Entrada" and st == "Recebido" and mes_efetivo == mes_ref:
                    faturamento_recebido += tot
                elif mov == "Entrada" and st == "A Receber" and mes_vencimento == mes_ref:
                    faturamento_a_receber += tot
                elif mov == "Saída" and st == "Pago" and mes_efetivo == mes_ref:
                    if cat == CATEGORIA_RETIRADA_SEMANAL:
                        if parte == colaborador:
                            retiradas_semanais_mes += tot
                    else:
                        saidas_operacionais_mes += tot

        custo_fixo_minimo = config.get("custo_fixo_atelie", 790.0)
        custos_considerados = max(custo_fixo_minimo, saidas_operacionais_mes)
        saldo_pos_custos = max(0.0, faturamento_recebido - custos_considerados)

        horas_brutas_mes = 0.0
        if not df_ponto.empty:
            df_p_mes = df_ponto[
                (df_ponto["Mes_Ref"] == mes_ref)
                & (df_ponto["Colaborador"] == colaborador)
            ]
            for _, p in df_p_mes.iterrows():
                horas_brutas_mes += parse_brl_float(p.get("Horas_Normais", 0)) + parse_brl_float(p.get("Horas_Extras", 0))

        horas_brutas_mes = round(horas_brutas_mes, 2)
        meta_horas = config.get("meta_horas_atelie", 176.0)
        teto_prolabore = config.get("teto_prolabore_atelie", 1621.0)
        reserva_min = config.get("reserva_min_atelie", 2370.0)

        horas_normais = round(min(horas_brutas_mes, meta_horas), 2) if meta_horas > 0 else horas_brutas_mes
        horas_extras = round(max(0.0, horas_brutas_mes - meta_horas), 2) if meta_horas > 0 else 0.0

        pct_horas = min(1.0, horas_normais / meta_horas) if meta_horas > 0 else 0.0
        teto_proporcional = round(teto_prolabore * pct_horas, 2)
        salario_liberado = round(min(saldo_pos_custos, teto_proporcional), 2)
        saldo_salario_a_pagar = round(max(0.0, salario_liberado - retiradas_semanais_mes), 2)

        sobra_apos_salario = round(max(0.0, saldo_pos_custos - max(salario_liberado, retiradas_semanais_mes)), 2)
        reserva_total_disponivel = round(reserva_acumulada_anterior + sobra_apos_salario, 2)

        pode_pagar_hora_extra = (
            horas_extras > 0
            and horas_brutas_mes > meta_horas
            and reserva_total_disponivel >= reserva_min
            and sobra_apos_salario > 0
        )

        valor_hora = teto_prolabore / meta_horas if meta_horas > 0 else 0.0
        pagamento_hora_extra = (
            round(min(sobra_apos_salario, horas_extras * valor_hora), 2)
            if pode_pagar_hora_extra
            else 0.0
        )

        return {
            "mes_ref": mes_ref,
            "colaborador": colaborador,
            "faturamento_recebido": round(faturamento_recebido, 2),
            "faturamento_a_receber": round(faturamento_a_receber, 2),
            "custos_fixos_manutencao": round(custos_considerados, 2),
            "saldo_pos_custos": round(saldo_pos_custos, 2),
            "horas_trabalhadas_mes": horas_brutas_mes,
            "horas_normais": horas_normais,
            "pct_meta_horas": round(pct_horas * 100, 1),
            "teto_salario_proporcional": teto_proporcional,
            "salario_liberado": salario_liberado,
            "retiradas_semanais_pagas": round(retiradas_semanais_mes, 2),
            "saldo_salario_a_pagar": saldo_salario_a_pagar,
            "horas_extras": horas_extras,
            "pode_pagar_hora_extra": pode_pagar_hora_extra,
            "pagamento_hora_extra_liberado": pagamento_hora_extra,
            "reserva_atelie_resultante": round(reserva_total_disponivel - pagamento_hora_extra, 2),
        }
