# coding: utf-8
"""
main.py
Ponto de entrada do sistema de controle financeiro de fretes.

Uso:
  python main.py                  -> processa + abre dashboard no navegador
  python main.py --sem-dashboard  -> so processa (chamado pelo watcher.py ou CI)

Fluxo:
  1. Backup automatico
  2. Leitura dos dados (Google Sheets via API, com fallback para .xlsx local)
  3. Validacao
  4. Calculos
  5. Geracao dos graficos
  6. Relatorio mensal (se necessario)
  7. Relatorio semanal (se necessario)
  8. Dashboard (opcional)
"""

import os
import sys
import shutil
import logging
import argparse
import traceback
from datetime import datetime
import pandas as pd

# Caminhos
BASE_DIR    = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS_DIR = os.path.join(BASE_DIR, "scripts")
sys.path.insert(0, SCRIPTS_DIR)
sys.path.insert(0, BASE_DIR)

try:
    import config
    DADOS_DIR     = config.DADOS_DIR
    BACKUP_DIR    = config.BACKUP_DIR
    LOGS_DIR      = config.LOGS_DIR
    PLANILHA      = config.PLANILHA_LOCAL
    MAX_BACKUPS   = config.MAX_BACKUPS
    NOME_PLANILHA = config.NOME_PLANILHA
except (ImportError, AttributeError):
    DADOS_DIR     = os.path.join(BASE_DIR, "dados")
    BACKUP_DIR    = os.path.join(DADOS_DIR, "backups")
    LOGS_DIR      = os.path.join(BASE_DIR, "logs")
    PLANILHA      = os.path.join(DADOS_DIR, "fretes.xlsx")
    MAX_BACKUPS   = 30
    NOME_PLANILHA = "fretes"

DASHBOARD = os.path.join(SCRIPTS_DIR, "dashboard.py")

for pasta in [DADOS_DIR, BACKUP_DIR, LOGS_DIR]:
    os.makedirs(pasta, exist_ok=True)

# Flag --sem-dashboard
parser = argparse.ArgumentParser(add_help=False)
parser.add_argument("--sem-dashboard", action="store_true")
args, _ = parser.parse_known_args()
ABRIR_DASHBOARD = not args.sem_dashboard

# Logging
log_file = os.path.join(LOGS_DIR, f"execucao_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
    handlers=[
        logging.FileHandler(log_file, encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ]
)
log = logging.getLogger(__name__)


def fazer_backup() -> bool:
    if not os.path.exists(PLANILHA):
        log.info("Sem planilha local para backup — seguindo para leitura do Google Sheets.")
        return True
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    destino = os.path.join(BACKUP_DIR, f"fretes_backup_{ts}.xlsx")
    shutil.copy2(PLANILHA, destino)
    log.info(f"Backup criado: {os.path.basename(destino)}")
    backups = sorted(
        [f for f in os.listdir(BACKUP_DIR) if f.endswith(".xlsx")],
        reverse=True
    )
    for antigo in backups[MAX_BACKUPS:]:
        os.remove(os.path.join(BACKUP_DIR, antigo))
    return True


def ler_dados() -> pd.DataFrame:
    """
    Tenta ler do Google Sheets primeiro.
    Cai no arquivo .xlsx local se falhar.
    """
    from leitor_sheets import ler_google_sheets, salvar_copia_local

    log.info("Lendo dados do Google Sheets...")
    df, erro = ler_google_sheets(NOME_PLANILHA)

    if not df.empty:
        log.info(f"Google Sheets lido: {len(df)} linhas brutas.")
        if salvar_copia_local(df, PLANILHA):
            log.info("Copia local salva em dados/fretes.xlsx")
        return df

    log.warning(f"Falha ao ler Google Sheets: {erro}")

    # Fallback: arquivo local
    if os.path.exists(PLANILHA):
        log.info("Usando arquivo local como fallback...")
        df = pd.read_excel(PLANILHA, header=2)
        log.info(f"Arquivo local lido: {len(df)} linhas brutas.")
        return df

    raise Exception(f"Nao foi possivel ler os dados. Sheets: {erro} | Local: arquivo nao encontrado.")


def limpar_logs_antigos(manter=30):
    logs = sorted(
        [f for f in os.listdir(LOGS_DIR) if f.startswith("execucao_") and f.endswith(".log")],
        reverse=True
    )
    for antigo in logs[manter:]:
        os.remove(os.path.join(LOGS_DIR, antigo))


def pausar_se_interativo():
    if ABRIR_DASHBOARD and sys.stdin and sys.stdin.isatty():
        input("\nPressione ENTER para fechar...")


def main():
    log.info("=" * 60)
    log.info("SISTEMA DE CONTROLE FINANCEIRO DE FRETES")
    log.info(f"Execucao: {datetime.now().strftime('%d/%m/%Y %H:%M:%S')}")
    log.info(f"Modo: {'interativo' if ABRIR_DASHBOARD else 'automatico (sem dashboard)'}")
    log.info("=" * 60)

    # 1. Backup
    log.info("Etapa 1/5: Backup...")
    fazer_backup()

    # 2. Leitura
    log.info("Etapa 2/5: Lendo dados...")
    try:
        df_bruto = ler_dados()
    except Exception as e:
        log.error(f"Erro ao ler dados: {e}")
        log.error(traceback.format_exc())
        pausar_se_interativo()
        sys.exit(1)

    # 3. Validacao
    log.info("Etapa 3/5: Validando...")
    try:
        from validator import validar
        df, avisos = validar(df_bruto)
        for aviso in avisos:
            if "CRITICO" in aviso or "CRÍTICO" in aviso:
                log.error(aviso)
            elif "AVISO" in aviso:
                log.warning(aviso)
            else:
                log.info(aviso)
        if df.empty:
            log.warning("Nenhum dado valido. Verifique a planilha.")
            pausar_se_interativo()
            sys.exit(0)
    except Exception as e:
        log.error(f"Erro na validacao: {e}")
        log.error(traceback.format_exc())
        pausar_se_interativo()
        sys.exit(1)

    # 4. Calculos
    log.info("Etapa 4/5: Calculando indicadores...")
    try:
        from calculator import calcular_tudo
        resultados = calcular_tudo(df)
        t = resultados["totais"]
        log.info(f"  Receitas : R$ {t['total_receitas']:,.2f}")
        log.info(f"  Despesas : R$ {t['total_despesas']:,.2f}")
        log.info(f"  Lucro    : R$ {t['lucro_total']:,.2f}  ({t['margem_pct']}%)")
    except Exception as e:
        log.error(f"Erro nos calculos: {e}")
        log.error(traceback.format_exc())
        pausar_se_interativo()
        sys.exit(1)

    # 5. Graficos
    log.info("Etapa 5/5: Gerando graficos...")
    try:
        from reporter import gerar_todos
        graficos = gerar_todos(resultados)
        log.info(f"  {len(graficos)} grafico(s) gerado(s).")
    except Exception as e:
        log.warning(f"Erro ao gerar graficos (nao critico): {e}")

    # 6. Relatorio mensal
    try:
        from relatorio import verificar_e_gerar as gerar_mensal
        pdf = gerar_mensal(df)
        if pdf:
            log.info(f"Relatorio mensal gerado: {os.path.basename(pdf)}")
    except Exception as e:
        log.warning(f"Erro ao gerar relatorio mensal (nao critico): {e}")

    # 7. Relatorio semanal
    try:
        from semana import verificar_e_gerar as gerar_semanal
        pdf_sem = gerar_semanal(df)
        if pdf_sem:
            log.info(f"Relatorio semanal gerado: {os.path.basename(pdf_sem)}")
    except Exception as e:
        log.warning(f"Erro ao gerar relatorio semanal (nao critico): {e}")

    limpar_logs_antigos()

    # 8. Dashboard
    if not ABRIR_DASHBOARD:
        log.info("Processamento automatico concluido.")
        sys.exit(0)

    log.info("Abrindo dashboard...")
    try:
        import subprocess
        subprocess.run([
            sys.executable, "-m", "streamlit", "run", DASHBOARD,
            "--server.headless", "false",
            "--browser.gatherUsageStats", "false",
            "--server.port", "8501",
        ])
    except KeyboardInterrupt:
        log.info("Dashboard encerrado.")
    except FileNotFoundError:
        log.error("Streamlit nao encontrado.")
        if sys.stdin and sys.stdin.isatty():
            input("\nPressione ENTER para fechar...")


if __name__ == "__main__":
    main()
