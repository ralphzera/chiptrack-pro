"""Testes automatizados do ChipTrack Pro v2.0."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import api, config, database


@pytest.fixture()
def client(tmp_path, monkeypatch):
    db_file = tmp_path / "test_chiptrack.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("ADMIN_EMAIL", "admin@teste.local")
    monkeypatch.setenv("ADMIN_PASSWORD", "Admin#2026")
    monkeypatch.setattr(config, "ADMIN_EMAIL", "admin@teste.local")
    monkeypatch.setattr(config, "ADMIN_PASSWORD", "Admin#2026")

    database.configure_engine(f"sqlite:///{db_file}")
    with TestClient(api.app) as c:
        yield c


def _login(client: TestClient, email: str, senha: str) -> dict:
    r = client.post("/api/auth/login", data={"username": email, "password": senha})
    assert r.status_code == 200, r.text
    return r.json()


def test_health_e_login_cookie_httponly(client: TestClient):
    h = client.get("/api/health")
    assert h.status_code == 200
    assert h.json()["versao"] == "2.0.0"

    assert client.get("/api/chips").status_code == 401
    data = _login(client, "admin@teste.local", "Admin#2026")
    assert data["usuario"]["perfil"] == "admin"
    # Cookie HttpOnly deve autenticar chamadas seguintes automaticamente
    assert client.get("/api/auth/me").status_code == 200
    assert len(client.get("/api/chips").json()["chips"]) == 3


def test_validacao_iccid_e_franquia(client: TestClient):
    _login(client, "admin@teste.local", "Admin#2026")
    r_zero = client.post("/api/chips", json={
        "iccid": "8955061020004819901",
        "numero_linha": "(27) 99999-1111",
        "operadora": "Vivo",
        "franquia_mb": 0,
    })
    assert r_zero.status_code == 422

    r_letras = client.post("/api/chips", json={
        "iccid": "895506102000481990A",
        "numero_linha": "(27) 99999-1111",
        "operadora": "Vivo",
        "franquia_mb": 1024,
    })
    assert r_letras.status_code == 422


def test_classificacao_pos_e_deteccao_sim_swap(client: TestClient):
    _login(client, "admin@teste.local", "Admin#2026")
    iccid = "8955061020004819902"
    assert client.post("/api/chips", json={
        "iccid": iccid,
        "numero_linha": "(27) 99888-2222",
        "operadora": "Vivo",
        "franquia_mb": 1024,
    }).status_code == 200

    # Primeira sessão: POS normal PAX A920
    r1 = client.post("/api/telemetria/sinal-torre", json={
        "iccid": iccid,
        "imei": "359104220099112",
        "apn": "m2m.pos.br",
        "cell_id": "ERB-724-101",
        "trocas_torre_1h": 0,
        "consumo_adicional_mb": 20,
    })
    assert r1.status_code == 200
    assert r1.json()["tipo_dispositivo"] == "POS"
    assert r1.json()["alerta"] is False

    # Segunda sessão: troca abrupta para IMEI de celular -> SIM Swap
    r2 = client.post("/api/telemetria/sinal-torre", json={
        "iccid": iccid,
        "imei": "354120950011223",
        "apn": "bandalarga.br",
        "cell_id": "ERB-724-309",
        "trocas_torre_1h": 5,
        "consumo_adicional_mb": 30,
    })
    assert r2.status_code == 200
    assert r2.json()["alerta"] is True
    assert "SIM Swap" in r2.json()["mensagem"]


def test_bloqueio_impede_telemetria_e_desbloqueio_restaura(client: TestClient):
    _login(client, "admin@teste.local", "Admin#2026")
    iccid = "8955061020004819201"
    r_blk = client.put(f"/api/chips/{iccid}/status", json={"status": "BLOQUEADO", "motivo": "Suspeita de fraude"})
    assert r_blk.status_code == 200

    r_tel = client.post("/api/telemetria/sinal-torre", json={
        "iccid": iccid,
        "imei": "359104220019283",
        "apn": "m2m.vivo.com.br",
        "cell_id": "ERB-724-205",
        "trocas_torre_1h": 0,
        "consumo_adicional_mb": 10,
    })
    assert r_tel.status_code == 409

    assert client.put(f"/api/chips/{iccid}/status", json={"status": "ATIVO"}).status_code == 200


def test_rbac_auditor_nao_escreve_e_admin_cria_e_exclui(client: TestClient):
    _login(client, "admin@teste.local", "Admin#2026")
    r_usr = client.post("/api/usuarios", json={
        "nome": "Auditor Teste",
        "email": "auditor@teste.local",
        "senha": "SenhaSegura1",
        "perfil": "auditor",
    })
    assert r_usr.status_code == 201

    client.post("/api/auth/logout")
    _login(client, "auditor@teste.local", "SenhaSegura1")

    assert client.get("/api/chips").status_code == 200
    assert client.post("/api/chips", json={
        "iccid": "8955061020004819903",
        "numero_linha": "(27) 99777-3333",
        "operadora": "TIM",
        "franquia_mb": 500,
    }).status_code == 403
    assert client.get("/api/usuarios").status_code == 403

    client.post("/api/auth/logout")
    _login(client, "admin@teste.local", "Admin#2026")
    assert client.delete("/api/chips/8955041030001192834").status_code == 200


def test_importacao_lote_e_csv_formula_safe(client: TestClient):
    _login(client, "admin@teste.local", "Admin#2026")
    lote = (
        "iccid;numero_linha;operadora;franquia_mb\n"
        "8955061020004819910;=CMD|calc;Vivo;2048\n"
        "8955061020004819910;(27) 99000-0000;Vivo;2048\n"
        "invalido;123\n"
    )
    r = client.post("/api/chips/importar-lote", json={"linhas_csv": lote})
    assert r.status_code == 200
    body = r.json()
    assert body["importados"] == 1
    assert body["ignorados_duplicados"] == 1
    assert len(body["erros"]) == 1

    csv_resp = client.get("/api/relatorio/csv")
    assert csv_resp.status_code == 200
    assert "'=CMD|calc" in csv_resp.text


def test_decodificar_iccid_e_cadastro_rapido_sem_linha(client: TestClient):
    _login(client, "admin@teste.local", "Admin#2026")

    # Extrai ICCID de leitura com sufixo/espaços e detecta que já existe no seed
    r_seed = client.get("/api/chips/decodificar-iccid", params={"codigo": " 8955061020004819201F "})
    assert r_seed.status_code == 200
    b_seed = r_seed.json()
    assert b_seed["iccid"] == "8955061020004819201"
    assert b_seed["operadora_sugerida"] == "Vivo"
    assert b_seed["ja_cadastrado"] is True

    # Prefixos das operadoras brasileiras
    for codigo, esperada in [
        ("8955051020004819950", "Claro"),
        ("8955041020004819951", "TIM"),
        ("8955181020004819952", "Arqia M2M"),
    ]:
        r_op = client.get("/api/chips/decodificar-iccid", params={"codigo": codigo})
        assert r_op.status_code == 200
        assert r_op.json()["operadora_sugerida"] == esperada
        assert r_op.json()["ja_cadastrado"] is False

    # Código inválido deve retornar 422
    assert client.get("/api/chips/decodificar-iccid", params={"codigo": "ABC-123"}).status_code == 422

    # Cadastro rápido pelo scanner sem informar linha ainda
    r_cad = client.post("/api/chips", json={
        "iccid": "8955051020004819950",
        "numero_linha": "",
        "operadora": "Claro",
        "franquia_mb": 1024,
    })
    assert r_cad.status_code == 200
    chips = client.get("/api/chips").json()["chips"]
    novo = next(c for c in chips if c["iccid"] == "8955051020004819950")
    assert novo["numero_linha"] == "A definir (Estoque)"


def test_bundle_zxing_offline_servido(client: TestClient):
    r = client.get("/static/vendor/zxing.min.js")
    assert r.status_code == 200
    assert "BrowserMultiFormatReader" in r.text


def test_triangulacao_multilateracao_ground_truth():
    from app.telemetria import TORRES_ERB_DB
    from app.triangulacao import (
        AncoraERB,
        distancia_haversine_m,
        estimar_rsrp_esperado_dbm,
        triangular_posicao,
    )

    lat_real, lng_real = -20.1948, -40.2505
    ancoras = []
    for idx, cid in enumerate(["ERB-724-205", "ERB-724-206", "ERB-724-207"]):
        t = TORRES_ERB_DB[cid]
        d = distancia_haversine_m(t["lat"], t["lng"], lat_real, lng_real)
        rsrp = estimar_rsrp_esperado_dbm(d, t["freq_mhz"], t["altura_m"])
        ta = int(d // 78.125) if idx == 0 else None
        ancoras.append(AncoraERB(
            cell_id=cid, lat=t["lat"], lng=t["lng"],
            freq_mhz=t["freq_mhz"], altura_m=t["altura_m"],
            rsrp_dbm=rsrp, timing_advance=ta,
            tecnologia=t["tecnologia"], azimute_graus=t["azimute_graus"],
            local=t["local"],
        ))

    res = triangular_posicao(ancoras)
    erro_m = distancia_haversine_m(lat_real, lng_real, res["latitude"], res["longitude"])
    dist_torre_servidora = distancia_haversine_m(
        TORRES_ERB_DB["ERB-724-205"]["lat"], TORRES_ERB_DB["ERB-724-205"]["lng"],
        lat_real, lng_real,
    )
    assert dist_torre_servidora > 500.0
    assert erro_m < 90.0
    assert res["cep95_m"] < 600.0
    assert res["gdop"] is not None and res["gdop"] < 5.0

    # Modo Multi-RTT / TA nas 3 ERBs reduz CEP95 para < 160m
    for cid_idx, anc in enumerate(ancoras):
        t = TORRES_ERB_DB[anc.cell_id]
        d = distancia_haversine_m(t["lat"], t["lng"], lat_real, lng_real)
        anc.timing_advance = int(d // 78.125)
    res_rtt = triangular_posicao(ancoras)
    erro_rtt = distancia_haversine_m(lat_real, lng_real, res_rtt["latitude"], res_rtt["longitude"])
    assert erro_rtt < 90.0
    assert res_rtt["cep95_m"] < 160.0
    assert res_rtt["cep95_m"] < res["cep95_m"]


def test_triangulacao_incerteza_monotonica_e_colinearidade():
    import math
    from app.telemetria import TORRES_ERB_DB
    from app.triangulacao import AncoraERB, distancia_haversine_m, estimar_rsrp_esperado_dbm, triangular_posicao

    lat_real, lng_real = -20.1948, -40.2505
    ancs = []
    for idx, cid in enumerate(["ERB-724-205", "ERB-724-206", "ERB-724-207"]):
        t = TORRES_ERB_DB[cid]
        d = distancia_haversine_m(t["lat"], t["lng"], lat_real, lng_real)
        ancs.append(AncoraERB(
            cell_id=cid, lat=t["lat"], lng=t["lng"],
            freq_mhz=t["freq_mhz"], altura_m=t["altura_m"],
            rsrp_dbm=estimar_rsrp_esperado_dbm(d, t["freq_mhz"], t["altura_m"]),
            timing_advance=int(d // 78.125) if idx == 0 else None,
            tecnologia=t["tecnologia"], azimute_graus=t["azimute_graus"],
        ))

    r3_ta = triangular_posicao(ancs)
    r2_rsrp = triangular_posicao([
        AncoraERB(cell_id=ancs[0].cell_id, lat=ancs[0].lat, lng=ancs[0].lng, rsrp_dbm=ancs[0].rsrp_dbm, azimute_graus=ancs[0].azimute_graus),
        AncoraERB(cell_id=ancs[1].cell_id, lat=ancs[1].lat, lng=ancs[1].lng, rsrp_dbm=ancs[1].rsrp_dbm, azimute_graus=ancs[1].azimute_graus),
    ])
    r1_rsrp = triangular_posicao([
        AncoraERB(cell_id=ancs[0].cell_id, lat=ancs[0].lat, lng=ancs[0].lng, rsrp_dbm=ancs[0].rsrp_dbm, azimute_graus=ancs[0].azimute_graus),
    ])
    assert r3_ta["cep95_m"] < r2_rsrp["cep95_m"] < r1_rsrp["cep95_m"]

    colineares = [
        AncoraERB(cell_id="C1", lat=-20.2000, lng=-40.2600, rsrp_dbm=-82.0),
        AncoraERB(cell_id="C2", lat=-20.2000, lng=-40.2500, rsrp_dbm=-78.0),
        AncoraERB(cell_id="C3", lat=-20.2000, lng=-40.2400, rsrp_dbm=-84.0),
    ]
    r_col = triangular_posicao(colineares)
    assert math.isfinite(r_col["latitude"]) and math.isfinite(r_col["longitude"]) and math.isfinite(r_col["cep95_m"])


def test_api_telemetria_multilateracao_e_compatibilidade_legada(client: TestClient):
    _login(client, "admin@teste.local", "Admin#2026")
    t_resp = client.get("/api/torres")
    assert t_resp.status_code == 200
    assert len(t_resp.json()["torres"]) >= 10

    iccid = "8955041030001192834"
    # 1. Payload completo com 3 ERBs + RSRP + Timing Advance
    r_multi = client.post("/api/telemetria/sinal-torre", json={
        "iccid": iccid,
        "imei": "359104220099112",
        "apn": "m2m.pos.br",
        "cell_id": "ERB-724-205",
        "trocas_torre_1h": 0,
        "consumo_adicional_mb": 12.0,
        "rsrp_dbm": -78.5,
        "timing_advance": 9,
        "tecnologia": "4G_LTE",
        "erbs_vizinhas": [
            {"cell_id": "ERB-724-206", "rsrp_dbm": -83.2},
            {"cell_id": "ERB-724-207", "rsrp_dbm": -91.4},
        ],
    })
    assert r_multi.status_code == 200
    tri = r_multi.json()["triangulacao"]
    assert "Multilateração WNLS" in tri["metodo"]
    assert len(tri["ancoras"]) == 3

    chips = client.get("/api/chips").json()["chips"]
    chip = next(c for c in chips if c["iccid"] == iccid)
    assert chip["raio_incerteza_m"] == tri["cep95_m"]
    assert chip["gdop"] == tri["gdop"]
    assert "Multilateração WNLS" in chip["metodo_localizacao"]

    # 2. Payload legado sem RSRP/TA/vizinhas continua funcionando
    r_leg = client.post("/api/telemetria/sinal-torre", json={
        "iccid": iccid,
        "imei": "359104220099112",
        "apn": "m2m.pos.br",
        "cell_id": "ERB-724-101",
        "trocas_torre_1h": 0,
        "consumo_adicional_mb": 5.0,
    })
    assert r_leg.status_code == 200
    assert r_leg.json()["triangulacao"]["cep95_m"] > 0
