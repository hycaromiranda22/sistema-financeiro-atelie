import re


def normalizar_formula_ptbr(valor):
    """Converte fórmulas em inglês com vírgula para português com ponto e vírgula."""
    if not isinstance(valor, str) or not valor.startswith("="):
        return valor

    mapa_funcoes = {
        "IFERROR": "SEERRO",
        "SUMIFS": "SOMASES",
        "SUMIF": "SOMASE",
        "ROUNDUP": "ARREDONDAR.PARA.CIMA",
        "ROUNDDOWN": "ARREDONDAR.PARA.BAIXO",
        "ROUND": "ARRED",
        "TEXT": "TEXTO",
        "SUM": "SOMA",
        "MAX": "MÁXIMO",
        "MIN": "MÍNIMO",
        "AND": "E",
        "OR": "OU",
        "IF": "SE",
    }

    partes = re.split(r'("[^"]*")', valor)
    for i in range(0, len(partes), 2):
        trecho = partes[i].replace(",", ";")
        for eng, pt in mapa_funcoes.items():
            trecho = re.sub(rf"\b{eng}\s*\(", f"{pt}(", trecho, flags=re.IGNORECASE)
        partes[i] = trecho

    return "".join(partes)
from datetime import date, datetime
from typing import Any, Dict, Optional, Tuple

import gspread
import pandas as pd
from google.oauth2.service_account import Credentials

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]


def parse_brl_float(valor: Any) -> float:
    """Converte strings monetárias/percentuais pt-BR ('R$ 1.621,00', '0,85%') em float."""
    if valor is None or valor == "":
        return 0.0
    if isinstance(valor, (int, float)):
        return float(valor)

    texto = str(valor).strip()
    eh_percentual = texto.endswith("%")
    texto = texto.replace("R$", "").replace("%", "").strip()

    if "," in texto:
        texto = texto.replace(".", "").replace(",", ".")

    try:
        numero = float(texto)
        return numero / 100.0 if eh_percentual else numero
    except ValueError:
        return 0.0


def formatar_data_iso(data_valor: Any) -> str:
    """Padroniza datas no formato YYYY-MM-DD compatível com a planilha."""
    if isinstance(data_valor, (date, datetime)):
        return data_valor.strftime("%Y-%m-%d")
    return str(data_valor).strip()


def extrair_mes_ref(data_iso: str) -> str:
    """Extrai YYYY-MM de uma data YYYY-MM-DD."""
    return formatar_data_iso(data_iso)[:7]


def extrair_id_planilha(valor: str) -> str:
    """Extrai o código da planilha mesmo se o usuário colar o link completo."""
    texto = str(valor).strip()
    if "COLE_O_ID" in texto or not texto:
        raise ValueError("Substitua 'COLE_O_ID_DA_SUA_PLANILHA_AQUI' pelo link ou código da planilha!")
    busca = re.search(r"/spreadsheets/d/([a-zA-Z0-9-_]+)", texto)
    if busca:
        return busca.group(1)
    return texto.split("/")[0].split("?")[0].split("#")[0]


class PlanilhaFinanceiraRepo:
    def __init__(
        self,
        spreadsheet_id: str,
        credentials_dict: Optional[Dict] = None,
        credentials_path: Optional[str] = "credentials.json",
    ):
        id_limpo = extrair_id_planilha(spreadsheet_id)
        if credentials_dict:
            creds = Credentials.from_service_account_info(credentials_dict, scopes=SCOPES)
        elif credentials_path:
            creds = Credentials.from_service_account_file(credentials_path, scopes=SCOPES)
        else:
            raise ValueError("Forneça credentials_dict ou credentials_path.")

        self.client = gspread.authorize(creds)
        self.sheet = self.client.open_by_key(id_limpo)

    def ler_aba_df(self, nome_aba: str) -> pd.DataFrame:
        """Lê uma aba ignorando linhas onde a coluna A está vazia."""
        ws = self.sheet.worksheet(nome_aba)
        valores = ws.get_all_values()
        if not valores or len(valores) < 2:
            return pd.DataFrame()

        cabecalho = valores[0]
        linhas_validas = [linha for linha in valores[1:] if linha and str(linha[0]).strip() != ""]
        if not linhas_validas:
            return pd.DataFrame(columns=cabecalho)

        return pd.DataFrame(linhas_validas, columns=cabecalho)

    def carregar_config(self) -> Dict[str, Any]:
        """Lê a aba Admin_Config e retorna um dicionário tipado."""
        df = self.ler_aba_df("Admin_Config")
        config: Dict[str, Any] = {}
        for _, row in df.iterrows():
            chave = str(row["Chave_Sistema"]).strip()
            unidade = str(row["Unidade_Tipo"]).strip()
            valor_bruto = row["Valor"]
            if unidade in ("AAAA-MM", "Texto"):
                config[chave] = str(valor_bruto).strip()
            else:
                config[chave] = parse_brl_float(valor_bruto)
        return config

    def verificar_mes_aberto(self, mes_ref: str) -> None:
        """Bloqueia alterações se o mês estiver marcado como 'Fechado' pelo Administrador."""
        df_meses = self.ler_aba_df("Admin_Controle_Meses")
        if df_meses.empty:
            return
        filtro = df_meses[df_meses["Mes_Ref"].str.startswith(mes_ref)]
        if not filtro.empty:
            status = str(filtro.iloc[0]["Status_Mes"]).strip()
            if status == "Fechado":
                raise PermissionError(f"O mês {mes_ref} está FECHADO pelo Administrador.")

    def gerar_proximo_id(self, nome_aba: str, prefixo: str) -> Tuple[str, int]:
        """Encontra a primeira linha vazia na coluna A e gera o próximo ID sequencial."""
        ws = self.sheet.worksheet(nome_aba)
        coluna_a = ws.col_values(1)
        maior_num = 0
        primeira_linha_vazia = None

        for idx in range(1, len(coluna_a)):
            val = str(coluna_a[idx]).strip()
            if val == "" and primeira_linha_vazia is None:
                primeira_linha_vazia = idx + 1
            elif val.startswith(f"{prefixo}-"):
                try:
                    num = int(val.split("-")[1])
                    maior_num = max(maior_num, num)
                except ValueError:
                    pass

        if primeira_linha_vazia is None:
            primeira_linha_vazia = len(coluna_a) + 1

        novo_id = f"{prefixo}-{maior_num + 1:03d}"
        return novo_id, primeira_linha_vazia

    def atualizar_celulas_linha(self, nome_aba: str, linha_idx: int, mapa_colunas: Dict[str, Any]) -> None:
        """Atualiza apenas as colunas especificadas, preservando todas as fórmulas da linha."""
        ws = self.sheet.worksheet(nome_aba)
        batch = [{"range": f"{col}{linha_idx}", "values": [[normalizar_formula_ptbr(val)]]} for col, val in mapa_colunas.items()]
        ws.batch_update(batch, value_input_option="USER_ENTERED")
        