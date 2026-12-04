from datetime import date
from typing import Any, Dict, Optional

import pandas as pd

from conexao_sheets import (
    PlanilhaFinanceiraRepo,
    extrair_mes_ref,
    formatar_data_iso,
    parse_brl_float,
)


class ModuloArthurMetas:
    def __init__(self, repo: PlanilhaFinanceiraRepo):
        self.repo = repo

    # --------------------------------------------------------------------------
    # 1. FUNDO ARTHUR (PATRIMÔNIO BLINDADO + VÁLVULA DE EMERGÊNCIA + CDI)
    # --------------------------------------------------------------------------
    def lancar_fundo_arthur(
        self,
        data_mov: date,
        tipo_movimento: str,   # "Entrada (Pensão)", "Entrada (Bolsa Família)", "Entrada (Extra Arthur)", "Resgate (Válvula Dívidas)"
        origem_destino: str,
        valor: float,
    ) -> str:
        """Registra entradas ou uso da válvula de emergência na aba Fundo_Arthur."""
        data_iso = formatar_data_iso(data_mov)
        mes_ref = extrair_mes_ref(data_iso)
        self.repo.verificar_mes_aberto(mes_ref)

        novo_id, linha = self.repo.gerar_proximo_id("Fundo_Arthur", "ART")
        eh_resgate = tipo_movimento.startswith("Resgate")

        mapa = {
            "A": novo_id,
            "B": data_iso,
            "D": tipo_movimento,
            "E": origem_destino,
            "F": 0.0 if eh_resgate else round(float(valor), 2),
            "G": round(float(valor), 2) if eh_resgate else 0.0,
        }
        self.repo.atualizar_celulas_linha("Fundo_Arthur", linha, mapa)
        return novo_id

    def resumir_fundo_arthur(self) -> Dict[str, Any]:
        """Calcula saldo acumulado, rendimentos compostos por mês e total usado na válvula."""
        config = self.repo.carregar_config()
        taxa_cdi = config.get("taxa_cdi_mensal", 0.0085)
        df = self.repo.ler_aba_df("Fundo_Arthur")

        if df.empty:
            return {
                "total_entradas": 0.0,
                "total_resgates_valvula": 0.0,
                "total_rendimentos": 0.0,
                "saldo_atual_com_rendimento": 0.0,
                "evolucao_mensal": pd.DataFrame(),
            }

        df = df.copy()
        df["entrada_num"] = df["Valor_Entrada"].apply(parse_brl_float)
        df["resgate_num"] = df["Valor_Resgate_Valvula"].apply(parse_brl_float)

        agrupado = (
            df.groupby("Mes_Ref", as_index=False)[["entrada_num", "resgate_num"]]
            .sum()
            .sort_values("Mes_Ref")
        )

        saldo = 0.0
        total_entradas = 0.0
        total_resgates = 0.0
        total_rendimentos = 0.0
        linhas_evolucao = []

        for _, row in agrupado.iterrows():
            ent = float(row["entrada_num"])
            resg = float(row["resgate_num"])
            base_rendimento = max(0.0, saldo + ent - resg)
            rend_mes = round(base_rendimento * taxa_cdi, 2)
            saldo = round(base_rendimento + rend_mes, 2)

            total_entradas += ent
            total_resgates += resg
            total_rendimentos += rend_mes
            linhas_evolucao.append({
                "Mes_Ref": row["Mes_Ref"],
                "Entradas": ent,
                "Resgates_Valvula": resg,
                "Rendimento_Mes": rend_mes,
                "Saldo_Final": saldo,
            })

        return {
            "total_entradas": round(total_entradas, 2),
            "total_resgates_valvula": round(total_resgates, 2),
            "total_rendimentos": round(total_rendimentos, 2),
            "saldo_atual_com_rendimento": saldo,
            "evolucao_mensal": pd.DataFrame(linhas_evolucao),
        }

    # --------------------------------------------------------------------------
    # 2. METAS E SONHOS (INDIVIDUAIS E DO CASAL)
    # --------------------------------------------------------------------------
    def salvar_meta_sonho(
        self,
        titular: str,             # "Casal", "Daynna", "Mateus", "Arthur"
        nome_meta: str,
        horizonte: str,           # "Curto Prazo (até 1 ano)", "Médio Prazo (1 a 3 anos)", "Longo Prazo (+3 anos)"
        valor_alvo: float,
        valor_guardado: float = 0.0,
        aporte_mensal_planejado: float = 0.0,
        meta_id_existente: Optional[str] = None,
    ) -> str:
        """Cadastra uma nova meta/sonho ou atualiza uma existente."""
        ws = self.repo.sheet.worksheet("Metas_e_Sonhos")
        linha_alvo = None
        meta_id = meta_id_existente

        if meta_id_existente:
            coluna_a = ws.col_values(1)
            for idx, val in enumerate(coluna_a):
                if str(val).strip() == meta_id_existente:
                    linha_alvo = idx + 1
                    break
            if linha_alvo is None:
                raise ValueError(f"Meta {meta_id_existente} não encontrada.")
        else:
            meta_id, linha_alvo = self.repo.gerar_proximo_id("Metas_e_Sonhos", "META")

        mapa = {
            "A": meta_id,
            "B": titular,
            "C": nome_meta,
            "D": horizonte,
            "E": round(float(valor_alvo), 2),
            "F": round(float(valor_guardado), 2),
            "I": round(float(aporte_mensal_planejado), 2),
        }
        self.repo.atualizar_celulas_linha("Metas_e_Sonhos", linha_alvo, mapa)
        return meta_id

    def aportar_meta_sonho(self, meta_id: str, valor_aporte: float) -> float:
        """Soma um novo depósito ao Valor_Guardado de uma meta existente e retorna o novo saldo."""
        ws = self.repo.sheet.worksheet("Metas_e_Sonhos")
        valores = ws.get_all_values()
        cabecalho = valores[0]
        linha_idx = None
        registro = None

        for idx in range(1, len(valores)):
            if valores[idx] and str(valores[idx][0]).strip() == meta_id:
                linha_idx = idx + 1
                registro = dict(zip(cabecalho, valores[idx]))
                break

        if not registro or linha_idx is None:
            raise ValueError(f"Meta {meta_id} não encontrada.")

        guardado_atual = parse_brl_float(registro["Valor_Guardado"])
        novo_guardado = round(guardado_atual + float(valor_aporte), 2)
        self.repo.atualizar_celulas_linha("Metas_e_Sonhos", linha_idx, {"F": novo_guardado})
        return novo_guardado


if __name__ == "__main__":
    SPREADSHEET_ID = "COLE_O_ID_DA_SUA_PLANILHA_AQUI"
    repo = PlanilhaFinanceiraRepo(SPREADSHEET_ID)
    modulo = ModuloArthurMetas(repo)

    metas = repo.ler_aba_df("Metas_e_Sonhos")
    print("Metas atuais na planilha:")
    print(metas[["ID", "Titular", "Nome_Meta_Sonho", "Valor_Alvo", "Meses_Restantes"]])

    resumo = modulo.resumir_fundo_arthur()
    print("Saldo atual Fundo Arthur:", resumo["saldo_atual_com_rendimento"])