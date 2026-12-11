"""Motor heurístico de classificação (POS vs Celular), detecção de SIM Swap e torres ERB."""
from __future__ import annotations

import hashlib
import re
from typing import Optional

from .triangulacao import distancia_haversine_m

IIN_OPERADORAS: dict[tuple[str, ...], str] = {
    ("895506", "895510", "895511", "895523"): "Vivo",
    ("895505", "895538"): "Claro",
    ("895502", "895503", "895504", "895508"): "TIM",
    ("895518", "895599"): "Arqia M2M",
}


def validar_luhn(numero: str) -> bool:
    """Valida dígito verificador Luhn padrão de cartões SIM (ICCID)."""
    if not numero or not numero.isdigit():
        return False
    soma = 0
    dobrar = False
    for ch in reversed(numero):
        d = int(ch)
        if dobrar:
            d *= 2
            if d > 9:
                d -= 9
        soma += d
        dobrar = not dobrar
    return soma % 10 == 0


def detectar_operadora_iccid(iccid: str) -> Optional[str]:
    """Infere a operadora brasileira a partir do prefixo IIN/MNC (8955xx) do ICCID."""
    for prefixos, operadora in IIN_OPERADORAS.items():
        if iccid.startswith(prefixos):
            return operadora
    return None


def extrair_iccid_de_codigo(bruto: str) -> Optional[str]:
    """Extrai o ICCID (19-20 dígitos) de leituras de código de barras ou QR Code."""
    limpo = re.sub(r"[\s\-().]+", "", (bruto or "").strip().upper())
    if not limpo:
        return None
    m = re.search(r"89\d{17,18}", limpo)
    if m:
        return m.group(0)
    m2 = re.search(r"(?<!\d)\d{19,20}(?!\d)", limpo)
    return m2.group(0) if m2 else None


def analisar_codigo_barras(bruto: str) -> dict:
    iccid = extrair_iccid_de_codigo(bruto)
    if not iccid:
        return {"iccid": None, "operadora_sugerida": None, "luhn_valido": False}
    return {
        "iccid": iccid,
        "operadora_sugerida": detectar_operadora_iccid(iccid),
        "luhn_valido": validar_luhn(iccid),
    }

TAC_DATABASE: dict[str, tuple[str, str]] = {
    "35489210": ("POS", "Ingenico Move/5000 (Maquininha)"),
    "35910422": ("POS", "PAX A920 Smart POS"),
    "35721109": ("POS", "Gertec MP35P"),
    "35814402": ("POS", "Verifone V240m"),
    "35629011": ("POS", "Stone / Sunmi P2"),
    "35190844": ("POS", "Moderninha Pro 2 (PagSeguro)"),
    "35209941": ("CELULAR", "Samsung Galaxy A54 5G"),
    "35681204": ("CELULAR", "Motorola Moto G84"),
    "35390188": ("CELULAR", "Apple iPhone 13"),
    "35412095": ("CELULAR", "Xiaomi Redmi Note 13"),
    "35771230": ("CELULAR", "Samsung Galaxy S23"),
    "35982210": ("CELULAR", "Motorola Edge 40"),
}

TORRES_ERB_DB: dict[str, dict] = {
    "ERB-724-101": {"lac": "4102", "lat": -20.1286, "lng": -40.3078, "local": "Torre Serra Centro (Av. Central)", "freq_mhz": 1800.0, "altura_m": 38.0, "azimute_graus": 110.0, "tecnologia": "4G_LTE"},
    "ERB-724-205": {"lac": "4105", "lat": -20.1965, "lng": -40.2580, "local": "Torre Laranjeiras (Av. Civit)", "freq_mhz": 1800.0, "altura_m": 35.0, "azimute_graus": 75.0, "tecnologia": "4G_LTE"},
    "ERB-724-206": {"lac": "4105", "lat": -20.1872, "lng": -40.2445, "local": "Torre Laranjeiras Norte (Morada)", "freq_mhz": 1800.0, "altura_m": 34.0, "azimute_graus": 210.0, "tecnologia": "4G_LTE"},
    "ERB-724-207": {"lac": "4106", "lat": -20.2038, "lng": -40.2422, "local": "Torre Civit II (Colina)", "freq_mhz": 2600.0, "altura_m": 32.0, "azimute_graus": 320.0, "tecnologia": "4G_LTE"},
    "ERB-724-309": {"lac": "4110", "lat": -20.2976, "lng": -40.2958, "local": "Torre Vitória (Reta da Penha)", "freq_mhz": 1800.0, "altura_m": 40.0, "azimute_graus": 135.0, "tecnologia": "4G_LTE"},
    "ERB-724-310": {"lac": "4110", "lat": -20.2815, "lng": -40.2912, "local": "Torre Jardim da Penha (5G NR)", "freq_mhz": 3500.0, "altura_m": 30.0, "azimute_graus": 205.0, "tecnologia": "5G_NR"},
    "ERB-724-311": {"lac": "4111", "lat": -20.3105, "lng": -40.2895, "local": "Torre Enseada do Suá", "freq_mhz": 2100.0, "altura_m": 42.0, "azimute_graus": 350.0, "tecnologia": "4G_LTE"},
    "ERB-724-412": {"lac": "4118", "lat": -20.3412, "lng": -40.3881, "local": "Torre Cariacica (Campo Grande)", "freq_mhz": 700.0, "altura_m": 45.0, "azimute_graus": 65.0, "tecnologia": "4G_LTE"},
    "ERB-724-518": {"lac": "4122", "lat": -20.3297, "lng": -40.2925, "local": "Torre Vila Velha (Praia da Costa)", "freq_mhz": 1800.0, "altura_m": 36.0, "azimute_graus": 155.0, "tecnologia": "4G_LTE"},
    "ERB-724-519": {"lac": "4122", "lat": -20.3442, "lng": -40.2875, "local": "Torre Itapoã (5G NR)", "freq_mhz": 3500.0, "altura_m": 32.0, "azimute_graus": 335.0, "tecnologia": "5G_NR"},
}


def vizinhas_mais_proximas(cell_id: str, max_vizinhas: int = 2, raio_max_m: float = 6000.0) -> list[str]:
    origem = TORRES_ERB_DB.get(cell_id)
    if not origem:
        return []
    cands = []
    for cid, t in TORRES_ERB_DB.items():
        if cid == cell_id:
            continue
        d = distancia_haversine_m(origem["lat"], origem["lng"], t["lat"], t["lng"])
        if d <= raio_max_m:
            cands.append((d, cid))
    cands.sort()
    return [cid for _, cid in cands[:max_vizinhas]]


def jitter_metros(iccid: str) -> tuple[float, float]:
    """Deslocamento pequeno em metros (~±22m) para evitar sobreposição em célula única."""
    digest = hashlib.sha256(iccid.encode("utf-8")).digest()
    dx = ((digest[0] / 255.0) - 0.5) * 44.0
    dy = ((digest[1] / 255.0) - 0.5) * 44.0
    return dx, dy


def jitter_deterministico(iccid: str) -> tuple[float, float]:
    """Deslocamento pequeno e determinístico para não sobrepor marcadores na mesma ERB."""
    digest = hashlib.sha256(iccid.encode("utf-8")).digest()
    dlat = ((digest[0] / 255.0) - 0.5) * 0.003
    dlng = ((digest[1] / 255.0) - 0.5) * 0.003
    return dlat, dlng


def analisar_telemetria_rede(
    imei: str,
    apn: str,
    trocas_torre_1h: int,
    consumo_adicional_mb: float,
    novo_total_mb: float,
    franquia_mb: float,
    imei_anterior: Optional[str] = None,
) -> tuple[str, str, int, str, bool, Optional[str]]:
    """Classifica o hardware, calcula score de confiança e detecta anomalias (incluindo SIM Swap)."""
    tac = imei[:8] if imei and len(imei) >= 8 else ""
    tac_info = TAC_DATABASE.get(tac)
    is_apn_m2m = any(k in apn.lower() for k in ("m2m", "pos", "iot"))

    score = 50
    fatores: list[str] = []
    alerta = False
    motivos_alerta: list[str] = []

    if tac_info:
        tipo_disp, modelo_hw = tac_info
        score += 30
        fatores.append(f"TAC {tac} homologado ({modelo_hw})")
    else:
        if is_apn_m2m or trocas_torre_1h <= 1:
            tipo_disp = "POS"
            modelo_hw = "Terminal POS Genérico"
            fatores.append("TAC genérico (inferido por perfil de tráfego)")
        else:
            tipo_disp = "CELULAR"
            modelo_hw = "Smartphone Genérico"
            fatores.append("TAC genérico (inferido por mobilidade)")

    if tipo_disp == "POS":
        if is_apn_m2m:
            score += 10
            fatores.append(f"APN dedicada M2M ({apn})")
        else:
            score -= 10
            fatores.append(f"APN pública incomum p/ POS ({apn})")

        if trocas_torre_1h <= 1:
            score += 9
            fatores.append(f"Estacionário ({trocas_torre_1h} troca ERB/h)")
        else:
            score -= 18
            alerta = True
            motivos_alerta.append(f"Maquininha POS em deslocamento ({trocas_torre_1h} trocas de torre/h)")
            fatores.append(f"Anomalia: alta mobilidade ({trocas_torre_1h} ERBs/h)")

        if consumo_adicional_mb > 150:
            alerta = True
            motivos_alerta.append(f"Pico atípico de dados p/ POS (+{consumo_adicional_mb} MB)")
    else:
        if not is_apn_m2m:
            score += 9
            fatores.append(f"APN banda larga ({apn})")
        else:
            score -= 12
            alerta = True
            motivos_alerta.append("Chip M2M inserido em smartphone")
            fatores.append("Anomalia: APN M2M em celular")

        if trocas_torre_1h >= 2:
            score += 9
            fatores.append(f"Mobilidade urbana ({trocas_torre_1h} handovers/h)")
        else:
            fatores.append(f"Baixo deslocamento ({trocas_torre_1h} ERB/h)")

    if imei_anterior and imei_anterior != imei:
        alerta = True
        score -= 15
        motivos_alerta.append(f"Troca de hardware detectada (SIM Swap: {imei_anterior[:8]}* → {imei[:8]}*)")
        fatores.append("Anomalia: IMEI alterado entre sessões")

    if franquia_mb > 0 and novo_total_mb >= franquia_mb * 0.85:
        alerta = True
        pct = round((novo_total_mb / franquia_mb) * 100)
        motivos_alerta.append(f"Consumo crítico: {pct}% da franquia atingida")

    score = max(40, min(99, score))
    justificativa = " • ".join(fatores)
    motivo_alerta_str = " | ".join(motivos_alerta) if motivos_alerta else None
    return tipo_disp, modelo_hw, score, justificativa, alerta, motivo_alerta_str
