from datetime import date
from typing import Any, Dict

from conexao_sheets import (
    PlanilhaFinanceiraRepo,
    extrair_mes_ref,
    formatar_data_iso,
    parse_brl_float,
)


class ModuloAtelieAdmin:
    def __init__(self, repo: PlanilhaFinanceiraRepo):
        self.repo = repo

    # --------------------------------------------------------------------------
    # 1. PRODUÇÃO E CAIXA DO ATELIÊ (OPERAÇÃO)
    # --------------------------------------------------------------------------
    def lancar_atelie(
        self,
        data_mov: date,
        movimento: str,          # "Entrada" ou "Saída"
        categoria_servico: str,  # Ex.: "Facção", "Conserto", "Sob Medida", "Despesa Fixa"
        contratante: str,
        qtd_pecas: float,
        valor_unitario: float,
        status_pagamento: str,   # "Recebido", "A Receber", "Pago", "Pendente"
        observacao: str = "",
    ) -> str:
        """Regista uma entrada de produção ou saída operacional na aba Atelie_Producao_Caixa."""
        data_iso = formatar_data_iso(data_mov)
        mes_ref = extrair_mes_ref(data_iso)
        self.repo.verificar_mes_aberto(mes_ref)

        novo_id, linha = self.repo.gerar_proximo_id("Atelie_Producao_Caixa", "ATL")
        mapa = {
            "A": novo_id,
            "B": data_iso,
            "D": movimento,
            "E": categoria_servico,
            "F": contratante,
            "G": float(qtd_pecas),
            "H": round(float(valor_unitario), 2),
            "J": status_pagamento,
            "K": observacao,
        }
        self.repo.atualizar_celulas_linha("Atelie_Producao_Caixa", linha, mapa)
        return novo_id

    # --------------------------------------------------------------------------
    # 2. REGISTO DIÁRIO DE PONTO (EXCLUSIVO ADMINISTRADOR)
    # --------------------------------------------------------------------------
    def registrar_ponto_admin(
        self,
        data_ponto: date,
        colaborador: str,
        horas_normais: float,
        horas_extras: float = 0.0,
        observacao: str = "",
    ) -> int:
        """Lança horas trabalhadas na aba Admin_Ponto_Diario."""
        data_iso = formatar_data_iso(data_ponto)
        mes_ref = extrair_mes_ref(data_iso)
        self.repo.verificar_mes_aberto(mes_ref)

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
            "D": round(float(horas_normais), 2),
            "E": round(float(horas_extras), 2),
            "F": observacao,
        }
        self.repo.atualizar_celulas_linha("Admin_Ponto_Diario", linha_vazia, mapa)
        return linha_vazia

    # --------------------------------------------------------------------------
    # 3. GESTÃO DE EQUIPA E BLOQUEIO DE MESES (EXCLUSIVO ADMINISTRADOR)
    # --------------------------------------------------------------------------
    def cadastrar_colaborador_admin(
        self,
        nome: str,
        cargo: str,
        regime: str,           # "Pró-labore", "CLT", "Diária", "Por Hora"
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

    def alterar_status_mes_admin(
        self,
        mes_ref: str,
        novo_status: str,      # "Aberto" ou "Fechado"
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

    # --------------------------------------------------------------------------
    # 4. APURAÇÃO MENSAL E TRAVAS DE PAGAMENTO DO ATELIÊ
    # --------------------------------------------------------------------------
    def calcular_fechamento_atelie(
        self,
        mes_ref: str,
        colaborador: str = "Daynna",
        reserva_acumulada_anterior: float = 0.0,
    ) -> Dict[str, Any]:
        """Calcula o pró-labore libertado e valida o gatilho de reserva (3 a 6 meses) para horas extras."""
        config = self.repo.carregar_config()
        df_atl = self.repo.ler_aba_df("Atelie_Producao_Caixa")
        df_ponto = self.repo.ler_aba_df("Admin_Ponto_Diario")

        faturamento_recebido = 0.0
        faturamento_a_receber = 0.0
        saidas_pagas_mes = 0.0

        if not df_atl.empty:
            df_mes = df_atl[df_atl["Mes_Ref"] == mes_ref]
            for _, r in df_mes.iterrows():
                tot = parse_brl_float(r["Valor_Total"])
                mov = str(r["Movimento"]).strip()
                st = str(r["Status_Pagamento"]).strip()
                if mov == "Entrada" and st == "Recebido":
                    faturamento_recebido += tot
                elif mov == "Entrada" and st == "A Receber":
                    faturamento_a_receber += tot
                elif mov == "Saída" and st == "Pago":
                    saidas_pagas_mes += tot

        custo_fixo_minimo = config.get("custo_fixo_atelie", 790.0)
        custos_considerados = max(custo_fixo_minimo, saidas_pagas_mes)
        saldo_pos_custos = max(0.0, faturamento_recebido - custos_considerados)

        horas_normais = 0.0
        horas_extras = 0.0
        if not df_ponto.empty:
            df_p_mes = df_ponto[
                (df_ponto["Mes_Ref"] == mes_ref)
                & (df_ponto["Colaborador"] == colaborador)
            ]
            horas_normais = sum(parse_brl_float(x) for x in df_p_mes["Horas_Normais"])
            horas_extras = sum(parse_brl_float(x) for x in df_p_mes["Horas_Extras"])

        meta_horas = config.get("meta_horas_atelie", 176.0)
        teto_prolabore = config.get("teto_prolabore_atelie", 1621.0)
        reserva_min = config.get("reserva_min_atelie", 2370.0)

        pct_horas = min(1.0, horas_normais / meta_horas) if meta_horas > 0 else 0.0
        teto_proporcional = round(teto_prolabore * pct_horas, 2)
        salario_liberado = round(min(saldo_pos_custos, teto_proporcional), 2)

        sobra_apos_salario = round(max(0.0, saldo_pos_custos - salario_liberado), 2)
        reserva_total_disponivel = round(reserva_acumulada_anterior + sobra_apos_salario, 2)

        pode_pagar_hora_extra = (
            horas_extras > 0
            and horas_normais >= meta_horas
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
            "horas_normais": round(horas_normais, 2),
            "pct_meta_horas": round(pct_horas * 100, 1),
            "teto_salario_proporcional": teto_proporcional,
            "salario_liberado": salario_liberado,
            "horas_extras": round(horas_extras, 2),
            "pode_pagar_hora_extra": pode_pagar_hora_extra,
            "pagamento_hora_extra_liberado": pagamento_hora_extra,
            "reserva_atelie_resultante": round(reserva_total_disponivel - pagamento_hora_extra, 2),
        }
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

if __name__ == "__main__":
    SPREADSHEET_ID = "13q_Je6eANIiPB0zlR4UhLmH0SpO4QVTCv_W9pktnI30"
    repo = PlanilhaFinanceiraRepo(SPREADSHEET_ID)
    modulo = ModuloAtelieAdmin(repo)

    equipa = repo.ler_aba_df("Admin_Equipe")
    print("Equipa registada:")
    print(equipa[["ID_Colab", "Nome", "Cargo_Funcao", "Meta_Horas_Mes", "Valor_Base_Mes"]])

    fecho = modulo.calcular_fechamento_atelie("2027-01")
    print("\nSimulação de fecho 2027-01:", fecho)