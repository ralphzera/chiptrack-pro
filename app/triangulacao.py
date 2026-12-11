"""Motor de geolocalização celular 3GPP (Multilateração WNLS Levenberg-Marquardt).

Combina:
- Inversão empírica de perda de percurso (Okumura-Hata, COST-231 Hata e 3GPP TR 38.901 UMa);
- Resolução de Timing Advance (5G NR 39,0625 m, 4G LTE 78,125 m, 2G GSM 553,5 m);
- Restrição direcional por azimute setorial;
- Fusão por variância mínima + otimização Levenberg-Marquardt com cálculo de GDOP e CEP95.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional

RAIO_TERRA_M = 6371008.8
PASSOS_TA_M: dict[str, tuple[float, float]] = {
    "5G_NR": (39.0625, 38.0),
    "4G_LTE": (78.125, 62.0),
    "2G_GSM": (553.5, 320.0),
}


@dataclass
class AncoraERB:
    cell_id: str
    lat: float
    lng: float
    freq_mhz: float = 1800.0
    altura_m: float = 35.0
    rsrp_dbm: Optional[float] = None
    timing_advance: Optional[int] = None
    tecnologia: str = "4G_LTE"
    azimute_graus: Optional[float] = None
    abertura_graus: float = 120.0
    local: str = ""


def latlng_para_enu(lat: float, lng: float, lat0: float, lng0: float) -> tuple[float, float]:
    d_lat = math.radians(lat - lat0)
    d_lng = math.radians(lng - lng0)
    x = RAIO_TERRA_M * d_lng * math.cos(math.radians(lat0))
    y = RAIO_TERRA_M * d_lat
    return x, y


def enu_para_latlng(x: float, y: float, lat0: float, lng0: float) -> tuple[float, float]:
    lat = lat0 + math.degrees(y / RAIO_TERRA_M)
    cos_lat = max(1e-6, math.cos(math.radians(lat0)))
    lng = lng0 + math.degrees(x / (RAIO_TERRA_M * cos_lat))
    return lat, lng


def distancia_haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlmb = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlmb / 2.0) ** 2
    return 2.0 * RAIO_TERRA_M * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


def passo_ta_metros(tecnologia: str) -> tuple[float, float]:
    return PASSOS_TA_M.get(tecnologia, PASSOS_TA_M["4G_LTE"])


def _hata_ab(freq_mhz: float, h_b: float, h_r: float = 1.5) -> tuple[float, float]:
    log_f = math.log10(max(150.0, freq_mhz))
    log_hb = math.log10(max(10.0, min(200.0, h_b)))
    a_hr = (1.1 * log_f - 0.7) * h_r - (1.56 * log_f - 0.8)
    if freq_mhz < 1500.0:
        a_const = 69.55 + 26.16 * log_f - 13.82 * log_hb - a_hr
    else:
        c_m = 3.0
        a_const = 46.3 + 33.9 * log_f - 13.82 * log_hb - a_hr + c_m
    b_slope = 44.9 - 6.55 * log_hb
    return a_const, b_slope


def estimar_path_loss_db(distancia_m: float, freq_mhz: float = 1800.0, h_b: float = 35.0) -> float:
    d_m = max(25.0, float(distancia_m))
    if freq_mhz > 2700.0:
        f_ghz = freq_mhz / 1000.0
        return 13.54 + 39.08 * math.log10(d_m) + 20.0 * math.log10(f_ghz)
    a_const, b_slope = _hata_ab(freq_mhz, h_b)
    return a_const + b_slope * math.log10(d_m / 1000.0)


def estimar_rsrp_esperado_dbm(
    distancia_m: float,
    freq_mhz: float = 1800.0,
    h_b: float = 35.0,
    eirp_re_dbm: float = 28.2,
) -> float:
    return round(eirp_re_dbm - estimar_path_loss_db(distancia_m, freq_mhz, h_b), 2)


def estimar_distancia_rsrp_m(
    rsrp_dbm: float,
    freq_mhz: float = 1800.0,
    h_b: float = 35.0,
    eirp_re_dbm: float = 28.2,
) -> tuple[float, float]:
    l_b = eirp_re_dbm - rsrp_dbm
    if freq_mhz > 2700.0:
        f_ghz = freq_mhz / 1000.0
        exp = (l_b - 13.54 - 20.0 * math.log10(f_ghz)) / 39.08
        d_m = 10.0 ** max(-2.0, min(6.0, exp))
    else:
        a_const, b_slope = _hata_ab(freq_mhz, h_b)
        exp_km = (l_b - a_const) / max(10.0, b_slope)
        d_m = 1000.0 * (10.0 ** max(-3.0, min(3.0, exp_km)))
    d_clamped = max(25.0, min(25000.0, d_m))
    sigma_rsrp = max(75.0, 0.44 * d_clamped)
    return d_clamped, sigma_rsrp


def _estimar_pseudo_range(ancora: AncoraERB) -> tuple[float, float]:
    d_ta = sig_ta = None
    if ancora.timing_advance is not None:
        passo, sig_ta = passo_ta_metros(ancora.tecnologia)
        d_ta = max(15.0, (ancora.timing_advance + 0.5) * passo)

    d_rsrp = sig_rsrp = None
    if ancora.rsrp_dbm is not None:
        d_rsrp, sig_rsrp = estimar_distancia_rsrp_m(
            ancora.rsrp_dbm, freq_mhz=ancora.freq_mhz, h_b=ancora.altura_m
        )

    if d_ta is not None and d_rsrp is not None:
        w_ta = 1.0 / (sig_ta ** 2)
        w_rsrp = 1.0 / (sig_rsrp ** 2)
        d_fusao = (w_ta * d_ta + w_rsrp * d_rsrp) / (w_ta + w_rsrp)
        sig_fusao = 1.0 / math.sqrt(w_ta + w_rsrp)
        return d_fusao, sig_fusao
    if d_ta is not None and sig_ta is not None:
        return d_ta, sig_ta
    if d_rsrp is not None and sig_rsrp is not None:
        return d_rsrp, sig_rsrp
    return 180.0, 350.0


def _wrap_rad(rad: float) -> float:
    return math.atan2(math.sin(rad), math.cos(rad))


def triangular_posicao(ancoras: list[AncoraERB], jitter_xy: tuple[float, float] = (0.0, 0.0)) -> dict:
    if not ancoras:
        raise ValueError("Ao menos uma âncora ERB é necessária para triangular posição.")

    lat0, lng0 = ancoras[0].lat, ancoras[0].lng
    jx, jy = jitter_xy
    pontos: list[dict] = []
    tem_ta = any(a.timing_advance is not None for a in ancoras)
    tem_rsrp = any(a.rsrp_dbm is not None for a in ancoras)

    for a in ancoras:
        ax, ay = latlng_para_enu(a.lat, a.lng, lat0, lng0)
        d_hat, sig = _estimar_pseudo_range(a)
        pontos.append({
            "ancora": a,
            "x": ax,
            "y": ay,
            "d": d_hat,
            "sig": sig,
        })

    if len(pontos) == 1:
        p0 = pontos[0]
        a0 = p0["ancora"]
        if a0.azimute_graus is not None:
            th = math.radians(a0.azimute_graus)
            x = p0["d"] * math.sin(th) + jx
            y = p0["d"] * math.cos(th) + jy
            sig_perp = max(45.0, p0["d"] * math.radians(a0.abertura_graus) / 3.46)
            cep95 = round(max(30.0, min(2500.0, 1.7308 * math.sqrt(p0["sig"] ** 2 + sig_perp ** 2))), 1)
            metodo = "Setor + TA/RSRP (1 ERB)" if (tem_ta or tem_rsrp) else "Célula Setorial (1 ERB)"
        else:
            x, y = jx, jy
            cep95 = round(max(60.0, min(2500.0, 2.4477 * max(p0["sig"], p0["d"] * 0.65))), 1)
            metodo = "Célula Única (1 ERB)"
        gdop = None
    else:
        # Chute inicial ponderado pelo inverso da variância (usando direção setorial se disponível)
        sum_w = sx = sy = 0.0
        for p in pontos:
            w = 1.0 / (p["sig"] ** 2)
            a = p["ancora"]
            if a.azimute_graus is not None:
                th = math.radians(a.azimute_graus)
                gx = p["x"] + p["d"] * math.sin(th)
                gy = p["y"] + p["d"] * math.cos(th)
            else:
                gx, gy = p["x"], p["y"]
            sx += w * gx
            sy += w * gy
            sum_w += w
        x = sx / sum_w + jx * 0.1
        y = sy / sum_w + jy * 0.1

        def _avaliar(cx: float, cy: float):
            a00 = a01 = a11 = g0 = g1 = cost = 0.0
            n_obs = 0
            for p in pontos:
                dx = cx - p["x"]
                dy = cy - p["y"]
                rho = math.sqrt(dx * dx + dy * dy + 1.0)
                r_d = rho - p["d"]
                w_d = 1.0 / (p["sig"] ** 2)
                j0, j1 = dx / rho, dy / rho
                a00 += w_d * j0 * j0
                a01 += w_d * j0 * j1
                a11 += w_d * j1 * j1
                g0 += w_d * j0 * r_d
                g1 += w_d * j1 * r_d
                cost += w_d * r_d * r_d
                n_obs += 1

                az = p["ancora"].azimute_graus
                if az is not None and rho > 15.0:
                    psi = math.atan2(dx, dy)
                    r_th = _wrap_rad(psi - math.radians(az))
                    sig_th = math.radians(max(15.0, p["ancora"].abertura_graus) / 3.464)
                    w_th = 1.0 / (sig_th ** 2)
                    rho2 = rho * rho
                    jt0, jt1 = dy / rho2, -dx / rho2
                    a00 += w_th * jt0 * jt0
                    a01 += w_th * jt0 * jt1
                    a11 += w_th * jt1 * jt1
                    g0 += w_th * jt0 * r_th
                    g1 += w_th * jt1 * r_th
                    cost += w_th * r_th * r_th
                    n_obs += 1
            return cost, a00, a01, a11, g0, g1, n_obs

        lam = 1e-2
        cost, a00, a01, a11, g0, g1, n_obs = _avaliar(x, y)
        for _ in range(35):
            m00 = a00 + lam
            m11 = a11 + lam
            det = m00 * m11 - a01 * a01
            if abs(det) < 1e-12:
                break
            dx_step = (-g0 * m11 + g1 * a01) / det
            dy_step = (-m00 * g1 + a01 * g0) / det
            if math.hypot(dx_step, dy_step) < 0.05:
                break
            ncost, na00, na01, na11, ng0, ng1, _ = _avaliar(x + dx_step, y + dy_step)
            if ncost <= cost:
                x += dx_step
                y += dy_step
                cost, a00, a01, a11, g0, g1 = ncost, na00, na01, na11, ng0, ng1
                lam = max(1e-6, lam * 0.3)
            else:
                lam = min(1e6, lam * 5.0)

        # Covariância (A + eps*I)^-1 escalada pelo fator de resíduo reduzido
        c00 = a00 + 1e-6
        c11 = a11 + 1e-6
        det_c = max(1e-12, c00 * c11 - a01 * a01)
        inv00 = c11 / det_c
        inv11 = c00 / det_c
        dof = max(1, n_obs - 2)
        fator_escala = max(1.0, min(4.0, cost / dof))
        cep95 = round(max(20.0, min(2500.0, 1.7308 * math.sqrt(max(0.0, (inv00 + inv11) * fator_escala)))), 1)

        # GDOP geométrico a partir do Jacobiano unitário das distâncias
        h00 = h01 = h11 = 0.0
        for p in pontos:
            dx = x - p["x"]
            dy = y - p["y"]
            rho = math.sqrt(dx * dx + dy * dy + 1.0)
            ux, uy = dx / rho, dy / rho
            h00 += ux * ux
            h01 += ux * uy
            h11 += uy * uy
        h00 += 1e-3
        h11 += 1e-3
        det_h = max(1e-12, h00 * h11 - h01 * h01)
        gdop = round(math.sqrt((h00 + h11) / det_h), 2)

        if len(pontos) >= 3 and tem_ta:
            metodo = f"Multilateração WNLS ({len(pontos)} ERBs + TA/RSRP)"
        elif len(pontos) >= 3:
            metodo = f"Multilateração WNLS ({len(pontos)} ERBs RSRP)"
        else:
            metodo = "Bissetriz Setorial WNLS (2 ERBs)"

    lat_est, lng_est = enu_para_latlng(x, y, lat0, lng0)
    ancoras_out = []
    for p in pontos:
        a = p["ancora"]
        ancoras_out.append({
            "cell_id": a.cell_id,
            "local": a.local or a.cell_id,
            "lat": a.lat,
            "lng": a.lng,
            "distancia_m": round(p["d"], 1),
            "sigma_m": round(p["sig"], 1),
            "rsrp_dbm": a.rsrp_dbm,
            "timing_advance": a.timing_advance,
            "tecnologia": a.tecnologia,
            "azimute_graus": a.azimute_graus,
        })

    return {
        "latitude": round(lat_est, 6),
        "longitude": round(lng_est, 6),
        "cep95_m": cep95,
        "gdop": gdop,
        "metodo": metodo,
        "ancoras": ancoras_out,
    }
