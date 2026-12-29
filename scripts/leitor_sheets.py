# coding: utf-8
"""
leitor_sheets.py
Le os dados diretamente do Google Sheets via API.
Usado pelo watcher, main e GitHub Actions quando nao ha arquivo .xlsx local.
"""

import os
import sys
import json
import pandas as pd

BASE_DIR         = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CREDENTIALS_FILE = os.path.join(BASE_DIR, "credentials.json")

sys.path.insert(0, BASE_DIR)

# ID fixo da planilha no Google Drive (pode ser sobrescrito via env var no CI)
SPREADSHEET_ID = os.environ.get(
    "SPREADSHEET_ID",
    "1ZeIKLKf6coDk3GbW-ZRpwbg_VMofCCze2OnKLj-8Qb0",
)


def _carregar_credenciais() -> tuple[dict | None, str]:
    """Carrega credenciais da Service Account via env var (CI) ou credentials.json (local)."""
    creds_env = os.environ.get("GCP_CREDENTIALS_JSON", "").strip()
    if creds_env:
        try:
            creds_dict = json.loads(creds_env)
        except json.JSONDecodeError as e:
            return None, f"GCP_CREDENTIALS_JSON invalido: {e}"
    elif os.path.exists(CREDENTIALS_FILE):
        try:
            with open(CREDENTIALS_FILE, encoding="utf-8") as f:
                creds_dict = json.load(f)
        except Exception as e:
            return None, f"Erro ao ler credentials.json: {e}"
    else:
        return None, f"Credenciais nao encontradas (GCP_CREDENTIALS_JSON ou {CREDENTIALS_FILE})"

    if isinstance(creds_dict, dict) and "private_key" in creds_dict:
        creds_dict["private_key"] = creds_dict["private_key"].replace("\\n", "\n")

    return creds_dict, ""


def ler_google_sheets(nome_planilha: str = "fretes", aba: str = "📋 Lançamentos") -> tuple[pd.DataFrame, str]:
    """
    Le os dados do Google Sheets via API usando o ID da planilha.
    Retorna (DataFrame bruto, mensagem_erro).
    """
    try:
        import gspread
        from google.oauth2.service_account import Credentials

        creds_dict, erro_creds = _carregar_credenciais()
        if creds_dict is None:
            return pd.DataFrame(), erro_creds

        scopes = [
            "https://www.googleapis.com/auth/spreadsheets.readonly",
            "https://www.googleapis.com/auth/drive.readonly",
        ]
        creds = Credentials.from_service_account_info(creds_dict, scopes=scopes)
        gc = gspread.authorize(creds)

        spreadsheet_id = os.environ.get("SPREADSHEET_ID", SPREADSHEET_ID)

        # Abrir pelo ID (mais confiavel que pelo nome)
        sh = gc.open_by_key(spreadsheet_id)

        # Tentar abrir a aba de lancamentos
        try:
            ws = sh.worksheet(aba)
        except gspread.WorksheetNotFound:
            ws = sh.get_worksheet(0)

        dados = ws.get_all_values()

        if len(dados) < 4:
            return pd.DataFrame(), "Planilha com menos de 4 linhas — sem dados suficientes."

        # Linha 3 (indice 2) e o cabecalho
        df = pd.DataFrame(dados[3:], columns=dados[2])

        # Remover linhas completamente vazias
        df = df.replace("", None)
        df.dropna(how="all", inplace=True)

        return df, ""

    except Exception as e:
        return pd.DataFrame(), str(e)


def salvar_copia_local(df: pd.DataFrame, caminho: str) -> bool:
    """Salva copia local do DataFrame como Excel para backup."""
    try:
        os.makedirs(os.path.dirname(caminho), exist_ok=True)
        df.to_excel(caminho, index=False)
        return True
    except Exception:
        return False
