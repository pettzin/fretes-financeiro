# coding: utf-8
"""
validator.py
Valida os dados lidos da planilha antes de qualquer cálculo.
Nunca lança exceção: retorna listas de erros para o chamador decidir o que fazer.
"""

import pandas as pd
from datetime import datetime, date

TIPOS_VALIDOS = {"Receita", "Despesa"}

CATEGORIAS_VALIDAS = {
    # Receita
    "Frete",
    # Despesa — nomes com acento (como aparecem na planilha)
    "Combustível", "Óleo (KM)", "Troca Óleo Motor",
    "Pedágio", "Manutenção", "Troca de Pneu",
    "IPVA", "Multa", "Seguro", "Contador",
    "Taxa do CNPJ", "Outros",
    # Compatibilidade com nome antigo
    "Troca de óleo",
}

# Migração de nomes antigos para novos
NORMALIZAR_CATEGORIA = {
    "Troca de óleo": "Troca Óleo Motor",
    "Troca de Oleo": "Troca Óleo Motor",
    "Troca Oleo Motor": "Troca Óleo Motor",
    "Oleo (KM)": "Óleo (KM)",
    "Pedagio": "Pedágio",
    "Manutencao": "Manutenção",
    "Combustivel": "Combustível",
    "Óleo": "Óleo (KM)"
}

MESES_ABR_PT = {
    1: "Jan", 2: "Fev", 3: "Mar", 4: "Abr",
    5: "Mai", 6: "Jun", 7: "Jul", 8: "Ago",
    9: "Set", 10: "Out", 11: "Nov", 12: "Dez",
}


def validar(df: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    """
    Recebe o DataFrame bruto da planilha.
    Retorna (df_valido, lista_de_avisos).
    Linhas com problemas críticos são descartadas.
    Problemas menores são corrigidos automaticamente.
    """
    avisos = []
    df = df.copy()

    # Guardar o número original da linha na planilha (cabeçalho na linha 3 -> dados a partir da linha 4)
    df["_linha_planilha"] = range(4, 4 + len(df))

    # 1. Remover linhas completamente vazias (inclusive strings vazias/espaços)
    df_limpo = df.drop(columns=["_linha_planilha"]).replace(r"^\s*$", pd.NA, regex=True)
    df = df[~df_limpo.isna().all(axis=1)].copy()

    # 2. Normalizar nomes de colunas
    df.columns = [str(c).strip().upper() if c != "_linha_planilha" else c for c in df.columns]

    # 3. Renomear para nomes internos padronizados
    mapa_colunas = {
        "DATA": "data",
        "TIPO": "tipo",
        "CATEGORIA": "categoria",
        "VALOR (R$)": "valor",
        "VALOR": "valor",
        "DESCRIÇÃO": "descricao",
        "DESCRICAO": "descricao",
        "MÊS/ANO": "mes_ano",
        "MES/ANO": "mes_ano",
    }
    df.rename(columns={k: v for k, v in mapa_colunas.items() if k in df.columns}, inplace=True)

    colunas_necessarias = ["data", "tipo", "categoria", "valor"]
    for col in colunas_necessarias:
        if col not in df.columns:
            avisos.append(f"CRÍTICO: Coluna '{col}' não encontrada na planilha.")
            return pd.DataFrame(), avisos

    # 4. Remover linhas sem data ou sem valor (incompletas)
    for col in ["data", "valor"]:
        df[col] = df[col].replace(r"^\s*$", pd.NA, regex=True)

    mask_incompleta = df["data"].isna() | df["valor"].isna()
    if mask_incompleta.any():
        linhas_inc = df.loc[mask_incompleta, "_linha_planilha"].tolist()
        avisos.append(
            f"INFO: {len(linhas_inc)} linha(s) ignorada(s) por falta de data ou valor "
            f"(linhas: {linhas_inc[:10]}{'...' if len(linhas_inc) > 10 else ''})."
        )
        df = df[~mask_incompleta].copy()

    if df.empty:
        avisos.append("AVISO: Nenhum dado válido encontrado na planilha.")
        return df.drop(columns=["_linha_planilha"], errors="ignore"), avisos

    # 5. Converter e validar DATA
    datas_brutas = df["data"].copy()

    def parse_data(val):
        if pd.isnull(val):
            return pd.NaT
        if isinstance(val, datetime):
            return val
        s = str(val).strip()
        for fmt in ("%d/%m/%Y", "%d/%m/%y", "%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y %H:%M:%S", "%Y-%m-%d %H:%M:%S"):
            try:
                return datetime.strptime(s, fmt)
            except ValueError:
                continue
        dt = pd.to_datetime(s, dayfirst=True, errors="coerce")
        return dt.to_pydatetime() if pd.notna(dt) else pd.NaT

    df["data"] = df["data"].apply(parse_data)
    mask_data_inv = df["data"].isna()
    if mask_data_inv.any():
        detalhes = [
            f"linha {df.loc[i, '_linha_planilha']} (data={repr(datas_brutas.loc[i])})"
            for i in df.index[mask_data_inv]
        ]
        avisos.append(
            f"AVISO: {mask_data_inv.sum()} linha(s) com data inválida foram removidas: "
            + "; ".join(detalhes)
        )
        df = df[~mask_data_inv].copy()

    # 6. Converter e validar VALOR (seguro para float, int e formato BR/US)
    valores_brutos = df["valor"].copy()

    def parse_valor(val):
        if pd.isna(val):
            return None
        if isinstance(val, (int, float)):
            return abs(float(val))
        try:
            s = str(val).replace("R$", "").replace("\u00a0", "").strip()
            if not s:
                return None
            if "," in s and "." in s:
                # Ex: 1.640,00 -> 1640.00
                s = s.replace(".", "").replace(",", ".")
            elif "," in s:
                # Ex: 291,83 -> 291.83
                s = s.replace(",", ".")
            v = float(s)
            return abs(v)
        except (ValueError, AttributeError):
            return None

    df["valor"] = df["valor"].apply(parse_valor)
    mask_valor_inv = df["valor"].isna()
    if mask_valor_inv.any():
        detalhes = [
            f"linha {df.loc[i, '_linha_planilha']} "
            f"(data={df.loc[i, 'data'].strftime('%d/%m/%Y')}, valor={repr(valores_brutos.loc[i])})"
            for i in df.index[mask_valor_inv]
        ]
        avisos.append(
            f"AVISO: {mask_valor_inv.sum()} linha(s) com valor inválido foram removidas: "
            + "; ".join(detalhes)
        )
        df = df[~mask_valor_inv].copy()

    # 7. Normalizar e validar TIPO
    df["tipo"] = df["tipo"].astype(str).str.strip().str.capitalize()
    tipos_invalidos = ~df["tipo"].isin(TIPOS_VALIDOS)
    if tipos_invalidos.any():
        detalhes = [
            f"linha {df.loc[i, '_linha_planilha']} (tipo={repr(df.loc[i, 'tipo'])})"
            for i in df.index[tipos_invalidos]
        ]
        avisos.append(
            f"AVISO: {tipos_invalidos.sum()} linha(s) com tipo inválido foram removidas: "
            + "; ".join(detalhes)
        )
        df = df[~tipos_invalidos].copy()

    # 8. Normalizar CATEGORIA — migrar nomes antigos e padronizar
    df["categoria"] = df["categoria"].astype(str).str.strip()
    df["categoria"] = df["categoria"].replace(NORMALIZAR_CATEGORIA)

    categorias_desconhecidas = ~df["categoria"].isin(CATEGORIAS_VALIDAS)
    if categorias_desconhecidas.any():
        cats = df.loc[categorias_desconhecidas, "categoria"].unique().tolist()
        avisos.append(
            f"INFO: Categoria(s) não reconhecida(s) classificada(s) como 'Outros': {cats}"
        )
        df.loc[categorias_desconhecidas, "categoria"] = "Outros"

    # 9. Preencher descrição vazia
    if "descricao" in df.columns:
        df["descricao"] = df["descricao"].fillna("").astype(str).str.strip()
    else:
        df["descricao"] = ""

    # 10. Adicionar colunas de período para facilitar cálculos
    df["data"] = pd.to_datetime(df["data"])
    df["ano"] = df["data"].dt.year
    df["mes"] = df["data"].dt.month
    df["semana"] = df["data"].dt.isocalendar().week.astype(int)
    df["ano_semana"] = df["data"].dt.strftime("%Y-S%V")
    df["ano_mes"] = df["data"].dt.to_period("M").astype(str)
    df["mes_label"] = df.apply(lambda r: f"{MESES_ABR_PT[r['mes']]}/{r['ano']}", axis=1)

    # 11. Alerta preventivo para anos fora do padrão (ex: alucinação 2023/2024 da IA)
    ano_atual = date.today().year
    mask_ano_suspeito = (df["ano"] < 2025) | (df["ano"] > ano_atual + 1)
    if mask_ano_suspeito.any():
        detalhes = [
            f"linha {df.loc[i, '_linha_planilha']} "
            f"({df.loc[i, 'data'].strftime('%d/%m/%Y')} - R$ {df.loc[i, 'valor']:,.2f})"
            for i in df.index[mask_ano_suspeito]
        ]
        avisos.append(
            f"AVISO: {mask_ano_suspeito.sum()} lançamento(s) com ano incomum encontrado(s): "
            + "; ".join(detalhes)
        )

    df.drop(columns=["_linha_planilha"], inplace=True, errors="ignore")
    df.reset_index(drop=True, inplace=True)

    avisos.append(f"OK: {len(df)} lançamento(s) válido(s) carregado(s).")
    return df, avisos
