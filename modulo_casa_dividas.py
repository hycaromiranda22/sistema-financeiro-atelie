from datetime import date
from typing import Optional, Tuple

from conexao_sheets import (
    PlanilhaFinanceiraRepo,
    extrair_mes_ref,
    formatar_data_iso,
    parse_brl_float,
)


class ModuloCasaDividas:
    def __init__(self, repo: PlanilhaFinanceiraRepo):
        self.repo = repo

    def calcular_rateio_casal(self, mes_ref: str) -> Tuple[float, float, float, float]:
        """Retorna (renda_daynna, renda_mateus, pct_daynna, pct_mateus) para o mês."""
        config = self.repo.carregar_config()
        df_casa = self.repo.ler_aba_df("Lancamentos_Casa")

        renda_daynna = 0.0
        renda_mateus = 0.0

        if not df_casa.empty:
            df_mes = df_casa[(df_casa["Mes_Ref"] == mes_ref) & (df_casa["Movimento"] == "Entrada")]
            for _, row in df_mes.iterrows():
                val = parse_brl_float(row["Valor_Parcela"])
                if row["Titular"] == "Daynna":
                    renda_daynna += val
                elif row["Titular"] == "Mateus":
                    renda_mateus += val

        if (renda_daynna + renda_mateus) <= 0:
            renda_daynna = config.get("renda_ref_daynna", 1621.0)
            renda_mateus = config.get("renda_ref_mateus", 1621.0)

        total = renda_daynna + renda_mateus
        pct_daynna = renda_daynna / total
        pct_mateus = 1.0 - pct_daynna
        return renda_daynna, renda_mateus, pct_daynna, pct_mateus

    def lancar_movimento_casa(
        self,
        data_mov: date,
        movimento: str,          # "Entrada" ou "Saída"
        descricao: str,
        categoria: str,
        tipo_orcamento: str,     # "Renda", "Essencial", "Lazer", "Dívida"
        titular: str,            # "Casal", "Daynna", "Mateus", "Arthur"
        forma_pagamento: str,    # "Débito / Pix / Dinheiro", "Crédito", "Anotado (Fiado)"
        valor_cheio: float,
        parcela_atual: int = 1,
        total_parcelas: int = 1,
        status: str = "Pago",
    ) -> str:
        data_iso = formatar_data_iso(data_mov)
        mes_ref = extrair_mes_ref(data_iso)
        self.repo.verificar_mes_aberto(mes_ref)

        novo_id, linha = self.repo.gerar_proximo_id("Lancamentos_Casa", "CASA")
        mapa = {
            "A": novo_id,
            "B": data_iso,
            "D": movimento,
            "E": descricao,
            "F": categoria,
            "G": tipo_orcamento,
            "H": titular,
            "I": forma_pagamento,
            "J": round(float(valor_cheio), 2),
            "K": int(parcela_atual),
            "L": int(total_parcelas),
            "R": status,
        }
        self.repo.atualizar_celulas_linha("Lancamentos_Casa", linha, mapa)
        return novo_id

    def salvar_divida(
        self,
        titular: str,
        credor: str,
        descricao: str,
        onda_auvp: str,
        forma_pagamento: str,
        cobra_juros: str,
        valor_parcela: float,
        parcelas_pagas: int,
        total_parcelas: int,
        observacao: str = "",
        divida_id_existente: Optional[str] = None,
    ) -> str:
        """Cadastra nova dívida na próxima linha vazia OU atualiza uma existente pelo ID."""
        ws = self.repo.sheet.worksheet("Controle_Dividas")
        linha_alvo = None
        divida_id = divida_id_existente

        if divida_id_existente:
            coluna_a = ws.col_values(1)
            for idx, val in enumerate(coluna_a):
                if str(val).strip() == divida_id_existente:
                    linha_alvo = idx + 1
                    break
            if linha_alvo is None:
                raise ValueError(f"Dívida {divida_id_existente} não encontrada.")
        else:
            divida_id, linha_alvo = self.repo.gerar_proximo_id("Controle_Dividas", "DIV")

        mapa = {
            "A": divida_id,
            "B": titular,
            "C": credor,
            "D": descricao,
            "E": onda_auvp,
            "F": forma_pagamento,
            "G": cobra_juros,
            "H": round(float(valor_parcela), 2),
            "I": int(parcelas_pagas),
            "J": int(total_parcelas),
            "N": observacao,
        }
        self.repo.atualizar_celulas_linha("Controle_Dividas", linha_alvo, mapa)
        return divida_id

    def registrar_pagamento_divida(
        self,
        divida_id: str,
        data_pagamento: date,
        qtd_parcelas_pagas_agora: int = 1,
        forma_pagamento_override: Optional[str] = None,
    ) -> str:
        """Abate parcela(s) em Controle_Dividas e lança automaticamente em Lancamentos_Casa."""
        data_iso = formatar_data_iso(data_pagamento)
        mes_ref = extrair_mes_ref(data_iso)
        self.repo.verificar_mes_aberto(mes_ref)

        ws = self.repo.sheet.worksheet("Controle_Dividas")
        valores = ws.get_all_values()
        cabecalho = valores[0]
        linha_idx = None
        registro = None

        for idx in range(1, len(valores)):
            if valores[idx] and str(valores[idx][0]).strip() == divida_id:
                linha_idx = idx + 1
                registro = dict(zip(cabecalho, valores[idx]))
                break

        if not registro or linha_idx is None:
            raise ValueError(f"Dívida {divida_id} não encontrada.")

        pagas_atuais = int(parse_brl_float(registro["Parcelas_Pagas"]))
        total_parcelas = int(parse_brl_float(registro["Total_Parcelas"]))
        valor_parcela = parse_brl_float(registro["Valor_Parcela"])

        novas_pagas = min(total_parcelas, pagas_atuais + qtd_parcelas_pagas_agora)
        self.repo.atualizar_celulas_linha("Controle_Dividas", linha_idx, {"I": novas_pagas})

        forma_pgto = forma_pagamento_override or registro.get("Forma_Pagamento") or "Débito / Pix / Dinheiro"
        casa_id = self.lancar_movimento_casa(
            data_mov=data_pagamento,
            movimento="Saída",
            descricao=f"Parcela Dívida: {registro['Credor']} - {registro['Descricao']}",
            categoria="Quitação de Dívidas",
            tipo_orcamento="Dívida",
            titular=registro["Titular"],
            forma_pagamento=forma_pgto,
            valor_cheio=valor_parcela * qtd_parcelas_pagas_agora,
            parcela_atual=novas_pagas,
            total_parcelas=total_parcelas,
            status="Pago",
        )
        return casa_id


# Teste rápido deste bloco:
if __name__ == "__main__":
    # Cole aqui o código que aparece entre /d/ e /edit na URL da sua planilha
    SPREADSHEET_ID = "13q_Je6eANIiPB0zlR4UhLmH0SpO4QVTCv_W9pktnI30"
    repo = PlanilhaFinanceiraRepo(SPREADSHEET_ID)
    modulo = ModuloCasaDividas(repo)

    config = repo.carregar_config()
    print("Conexão OK! Teto pró-labore lido:", config.get("teto_prolabore_atelie"))

    r_daynna, r_mateus, pct_d, pct_m = modulo.calcular_rateio_casal("2027-01")
    print(f"Rateio atual 2027-01 -> Daynna: {pct_d:.1%} | Mateus: {pct_m:.1%}")