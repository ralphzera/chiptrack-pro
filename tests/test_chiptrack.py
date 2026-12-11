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
