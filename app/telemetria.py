"""Motor heurístico de classificação (POS vs Celular), detecção de SIM Swap e torres ERB."""
from __future__ import annotations

import hashlib
from typing import Optional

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
    "ERB-724-101": {"lac": "4102", "lat": -20.1286, "lng": -40.3078, "local": "Torre Serra Centro (Av. Central)"},
    "ERB-724-205": {"lac": "4105", "lat": -20.1965, "lng": -40.2580, "local": "Torre Laranjeiras (Av. Civit)"},
    "ERB-724-309": {"lac": "4110", "lat": -20.2976, "lng": -40.2958, "local": "Torre Vitória (Reta da Penha)"},
    "ERB-724-412": {"lac": "4118", "lat": -20.3412, "lng": -40.3881, "local": "Torre Cariacica (Campo Grande)"},
    "ERB-724-518": {"lac": "4122", "lat": -20.3297, "lng": -40.2925, "local": "Torre Vila Velha (Praia da Costa)"},
}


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
