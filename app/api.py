"""Aplicação FastAPI, seed inicial e rotas REST do ChipTrack Pro v2.0."""
from __future__ import annotations

import csv
import io
import json
import os
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Query, Response
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.security import OAuth2PasswordRequestForm
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session

from . import config, database
from .auth import criar_token_acesso, exigir_perfil, get_usuario_atual, hash_senha, verificar_senha
from .models import Chip, TelemetriaLog, Usuario, utcnow
from .schemas import (
    ChipCreate,
    ChipStatusUpdate,
    ChipUpdate,
    ImportacaoLoteRequest,
    TelemetriaIngestao,
    UsuarioCreate,
)
from .telemetria import (
    TORRES_ERB_DB,
    analisar_codigo_barras,
    analisar_telemetria_rede,
    jitter_metros,
    vizinhas_mais_proximas,
)
from .triangulacao import (
    AncoraERB,
    distancia_haversine_m,
    estimar_rsrp_esperado_dbm,
    triangular_posicao,
)


def _csv_safe(v):
    if isinstance(v, str) and v and v[0] in ("=", "+", "-", "@", "\t", "\r"):
        try:
            float(v.replace(",", "."))
        except ValueError:
            return "'" + v
    return v


def popular_dados_iniciais():
    db = database.SessionLocal()
    try:
        if not db.query(Usuario).filter(Usuario.email == config.ADMIN_EMAIL).first():
            admin = Usuario(
                nome="Gestor Telecom",
                email=config.ADMIN_EMAIL,
                senha_hash=hash_senha(config.ADMIN_PASSWORD),
                perfil="admin",
            )
            db.add(admin)

        if db.query(Chip).count() == 0:
            def _seed_tri(cids: list[str], target_lat: float, target_lng: float, use_ta: bool = True) -> dict:
                ancs = []
                for idx, cid in enumerate(cids):
                    t = TORRES_ERB_DB[cid]
                    d = distancia_haversine_m(t["lat"], t["lng"], target_lat, target_lng)
                    rsrp = estimar_rsrp_esperado_dbm(d, t["freq_mhz"], t["altura_m"])
                    ta = int(d // 78.125) if (use_ta and idx == 0) else None
                    ancs.append(AncoraERB(
                        cell_id=cid, lat=t["lat"], lng=t["lng"],
                        freq_mhz=t["freq_mhz"], altura_m=t["altura_m"],
                        rsrp_dbm=rsrp, timing_advance=ta,
                        tecnologia=t["tecnologia"], azimute_graus=t["azimute_graus"],
                        local=t["local"],
                    ))
                return triangular_posicao(ancs)

            tri_pos = _seed_tri(["ERB-724-205", "ERB-724-206", "ERB-724-207"], -20.1948, -40.2505, use_ta=True)
            tri_cel = _seed_tri(["ERB-724-309", "ERB-724-310", "ERB-724-311"], -20.2950, -40.2925, use_ta=True)

            exemplos = [
                Chip(
                    iccid="8955061020004819201", numero_linha="(27) 99812-4401", operadora="Vivo",
                    franquia_mb=500.0, consumo_mb=142.5, status="ATIVO",
                    tipo_dispositivo="POS", modelo_hardware="PAX A920 Smart POS",
                    score_confianca=99,
                    justificativa_ia="TAC 35910422 homologado (PAX A920 Smart POS) • APN dedicada M2M (m2m.vivo.com.br) • Estacionário (0 troca ERB/h)",
                    alerta_divergencia=False,
                    imei_atual="359104220019283", apn_conectada="m2m.vivo.com.br",
                    lac="4105", cell_id="ERB-724-205", trocas_torre_1h=0,
                    latitude=tri_pos["latitude"], longitude=tri_pos["longitude"],
                    raio_incerteza_m=tri_pos["cep95_m"], metodo_localizacao=tri_pos["metodo"],
                    gdop=tri_pos["gdop"], torres_triangulacao_json=json.dumps(tri_pos["ancoras"], ensure_ascii=False),
                    endereco_torre="Torre Laranjeiras (Av. Civit)",
                ),
                Chip(
                    iccid="8955022090007718345", numero_linha="(27) 99744-1099", operadora="Claro",
                    franquia_mb=10240.0, consumo_mb=9120.0, status="ATIVO",
                    tipo_dispositivo="CELULAR", modelo_hardware="Samsung Galaxy A54 5G",
                    score_confianca=98,
                    justificativa_ia="TAC 35209941 homologado (Samsung Galaxy A54 5G) • APN banda larga (java.claro.com.br) • Mobilidade urbana (6 handovers/h)",
                    alerta_divergencia=True,
                    motivo_alerta="Consumo crítico: 89% da franquia atingida",
                    imei_atual="352099418827162", apn_conectada="java.claro.com.br",
                    lac="4110", cell_id="ERB-724-309", trocas_torre_1h=6,
                    latitude=tri_cel["latitude"], longitude=tri_cel["longitude"],
                    raio_incerteza_m=tri_cel["cep95_m"], metodo_localizacao=tri_cel["metodo"],
                    gdop=tri_cel["gdop"], torres_triangulacao_json=json.dumps(tri_cel["ancoras"], ensure_ascii=False),
                    endereco_torre="Torre Vitória (Reta da Penha)",
                ),
                Chip(
                    iccid="8955041030001192834", numero_linha="(27) 99601-8832", operadora="TIM",
                    franquia_mb=500.0, consumo_mb=0.0, status="ESTOQUE",
                    tipo_dispositivo="NAO_DETECTADO", modelo_hardware="Chip virgem no estoque",
                    score_confianca=0,
                    justificativa_ia="Aguardando primeira autenticação na torre (ERB)",
                    endereco_torre="Almoxarifado Central",
                ),
            ]
            db.add_all(exemplos)
            db.commit()
            db.add_all([
                TelemetriaLog(iccid="8955061020004819201", evento="Autenticação ERB-724-205 confirmada como POS (Score 99%)", cell_id="ERB-724-205", dispositivo_detectado="POS", operador_responsavel="Antena ERB"),
                TelemetriaLog(iccid="8955022090007718345", evento="Alerta de franquia (89%) na ERB-724-309 — Smartphone", cell_id="ERB-724-309", dispositivo_detectado="CELULAR", operador_responsavel="Antena ERB"),
                TelemetriaLog(iccid="8955041030001192834", evento="Lote cadastrado no estoque via leitor de código de barras ICCID", dispositivo_detectado="ESTOQUE", operador_responsavel="Gestor Telecom"),
            ])
        db.commit()
    finally:
        db.close()


def inicializar_banco():
    database.ensure_schema()
    popular_dados_iniciais()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    inicializar_banco()
    yield


app = FastAPI(title="ChipTrack Pro API", version=config.VERSAO, lifespan=lifespan)
app.mount("/static", StaticFiles(directory=config.STATIC_DIR), name="static")


@app.get("/")
def servir_frontend():
    return FileResponse(os.path.join(config.STATIC_DIR, "index.html"))


@app.get("/api/health")
def health():
    return {"status": "ok", "versao": config.VERSAO}


# ------------------------------------------------------------------ Autenticação e Usuários

@app.post("/api/auth/login")
def login(response: Response, form_data: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(database.get_db)):
    user = db.query(Usuario).filter(Usuario.email == form_data.username).first()
    if not user or not verificar_senha(form_data.password, user.senha_hash):
        raise HTTPException(status_code=400, detail="E-mail ou senha incorretos")
    token = criar_token_acesso({"sub": user.email, "nome": user.nome, "perfil": user.perfil})
    response.set_cookie(
        key=config.COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        max_age=config.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
    )
    return {
        "access_token": token,
        "token_type": "bearer",
        "usuario": {"nome": user.nome, "email": user.email, "perfil": user.perfil},
    }


@app.post("/api/auth/logout")
def logout(response: Response):
    response.delete_cookie(key=config.COOKIE_NAME)
    return {"mensagem": "Sessão encerrada"}


@app.get("/api/auth/me")
def me(user: Usuario = Depends(get_usuario_atual)):
    return {"nome": user.nome, "email": user.email, "perfil": user.perfil}


@app.get("/api/usuarios")
def listar_usuarios(db: Session = Depends(database.get_db), _user: Usuario = Depends(exigir_perfil("admin"))):
    usuarios = db.query(Usuario).order_by(Usuario.id.asc()).all()
    return [{"id": u.id, "nome": u.nome, "email": u.email, "perfil": u.perfil} for u in usuarios]


@app.post("/api/usuarios", status_code=201)
def criar_usuario(
    dados: UsuarioCreate,
    db: Session = Depends(database.get_db),
    _user: Usuario = Depends(exigir_perfil("admin")),
):
    email_limpo = dados.email.strip().lower()
    if db.query(Usuario).filter(Usuario.email == email_limpo).first():
        raise HTTPException(status_code=400, detail="Já existe um usuário com este e-mail.")
    u = Usuario(nome=dados.nome.strip(), email=email_limpo, senha_hash=hash_senha(dados.senha), perfil=dados.perfil)
    db.add(u)
    db.commit()
    db.refresh(u)
    return {"id": u.id, "nome": u.nome, "email": u.email, "perfil": u.perfil}


# ------------------------------------------------------------------ Chips & Estoque

@app.get("/api/chips/decodificar-iccid")
def decodificar_iccid(
    codigo: str = Query(..., min_length=4, max_length=120),
    db: Session = Depends(database.get_db),
    _user: Usuario = Depends(get_usuario_atual),
):
    info = analisar_codigo_barras(codigo)
    if not info["iccid"]:
        raise HTTPException(
            status_code=422,
            detail="Nenhum ICCID válido (19 ou 20 dígitos) encontrado no código lido.",
        )
    ja_cadastrado = db.query(Chip).filter(Chip.iccid == info["iccid"]).first() is not None
    return {**info, "ja_cadastrado": ja_cadastrado}


@app.get("/api/chips")
def listar_chips(db: Session = Depends(database.get_db), _user: Usuario = Depends(get_usuario_atual)):
    chips = db.query(Chip).all()
    logs = db.query(TelemetriaLog).order_by(TelemetriaLog.data_hora.desc()).limit(30).all()

    operadoras = ["Vivo", "Claro", "TIM", "Arqia M2M"]
    estoque_por_operadora = {}
    for op in operadoras:
        qtd = sum(1 for c in chips if c.operadora == op and c.status == "ESTOQUE")
        estoque_por_operadora[op] = {"disponivel": qtd, "baixo": qtd < 2}

    return {"chips": chips, "logs": logs, "estoque_por_operadora": estoque_por_operadora}


@app.get("/api/chips/{iccid}/historico")
def historico_chip(iccid: str, db: Session = Depends(database.get_db), _user: Usuario = Depends(get_usuario_atual)):
    chip = db.query(Chip).filter(Chip.iccid == iccid).first()
    if not chip:
        raise HTTPException(status_code=404, detail="Chip não encontrado")
    logs = db.query(TelemetriaLog).filter(TelemetriaLog.iccid == iccid).order_by(TelemetriaLog.data_hora.desc()).all()
    return {"chip": chip, "historico": logs}


@app.post("/api/chips")
def cadastrar_chip(
    dados: ChipCreate,
    db: Session = Depends(database.get_db),
    user: Usuario = Depends(exigir_perfil("admin", "operador")),
):
    if db.query(Chip).filter(Chip.iccid == dados.iccid).first():
        raise HTTPException(status_code=400, detail="Este ICCID já está cadastrado no sistema.")

    novo_chip = Chip(
        iccid=dados.iccid,
        numero_linha=dados.numero_linha.strip(),
        operadora=dados.operadora.strip(),
        franquia_mb=dados.franquia_mb,
        status="ESTOQUE",
        justificativa_ia="Aguardando primeira autenticação na torre (ERB)",
    )
    db.add(novo_chip)
    db.add(TelemetriaLog(
        iccid=dados.iccid,
        evento="Chip cadastrado no estoque via leitor ICCID",
        dispositivo_detectado="ESTOQUE",
        operador_responsavel=user.nome,
    ))
    db.commit()
    return {"mensagem": "Chip cadastrado com sucesso no estoque!"}


@app.post("/api/chips/importar-lote")
def importar_lote(
    payload: ImportacaoLoteRequest,
    db: Session = Depends(database.get_db),
    user: Usuario = Depends(exigir_perfil("admin", "operador")),
):
    importados = 0
    duplicados = 0
    erros: list[str] = []
    vistos: set[str] = set()

    for idx, raw in enumerate(payload.linhas_csv.splitlines(), start=1):
        linha = raw.strip()
        if not linha or linha.lower().startswith("iccid"):
            continue
        sep = ";" if ";" in linha else ","
        partes = [p.strip() for p in linha.split(sep)]
        if len(partes) < 3:
            erros.append(f"Linha {idx}: formato esperado iccid;numero_linha;operadora[;franquia_mb]")
            continue
        try:
            franquia = float(partes[3]) if len(partes) >= 4 and partes[3] else 1024.0
            item = ChipCreate(iccid=partes[0], numero_linha=partes[1], operadora=partes[2], franquia_mb=franquia)
        except Exception as exc:
            erros.append(f"Linha {idx}: {exc}")
            continue
        if item.iccid in vistos or db.query(Chip).filter(Chip.iccid == item.iccid).first():
            duplicados += 1
            continue
        vistos.add(item.iccid)
        db.add(Chip(
            iccid=item.iccid,
            numero_linha=item.numero_linha,
            operadora=item.operadora,
            franquia_mb=item.franquia_mb,
            status="ESTOQUE",
            justificativa_ia="Importado em lote para o estoque",
        ))
        db.add(TelemetriaLog(
            iccid=item.iccid,
            evento="Chip importado em lote CSV",
            dispositivo_detectado="ESTOQUE",
            operador_responsavel=user.nome,
        ))
        importados += 1

    db.commit()
    return {"importados": importados, "ignorados_duplicados": duplicados, "erros": erros}


@app.patch("/api/chips/{iccid}")
def atualizar_chip(
    iccid: str,
    dados: ChipUpdate,
    db: Session = Depends(database.get_db),
    user: Usuario = Depends(exigir_perfil("admin", "operador")),
):
    chip = db.query(Chip).filter(Chip.iccid == iccid).first()
    if not chip:
        raise HTTPException(status_code=404, detail="Chip não encontrado")
    if dados.numero_linha is not None:
        chip.numero_linha = dados.numero_linha.strip()
    if dados.operadora is not None:
        chip.operadora = dados.operadora.strip()
    if dados.franquia_mb is not None:
        chip.franquia_mb = dados.franquia_mb
    db.add(TelemetriaLog(
        iccid=iccid,
        evento="Dados cadastrais do chip atualizados",
        dispositivo_detectado=chip.tipo_dispositivo,
        operador_responsavel=user.nome,
    ))
    db.commit()
    return {"mensagem": "Chip atualizado com sucesso."}


@app.put("/api/chips/{iccid}/status")
def alterar_status_chip(
    iccid: str,
    dados: ChipStatusUpdate,
    db: Session = Depends(database.get_db),
    user: Usuario = Depends(exigir_perfil("admin", "operador")),
):
    chip = db.query(Chip).filter(Chip.iccid == iccid).first()
    if not chip:
        raise HTTPException(status_code=404, detail="Chip não encontrado")
    anterior = chip.status
    chip.status = dados.status
    motivo = f" ({dados.motivo})" if dados.motivo else ""
    if dados.status == "BLOQUEADO":
        chip.alerta_divergencia = True
        chip.motivo_alerta = dados.motivo or "Linha bloqueada preventivamente"
    elif anterior == "BLOQUEADO" and dados.status == "ATIVO":
        chip.alerta_divergencia = False
        chip.motivo_alerta = None
    db.add(TelemetriaLog(
        iccid=iccid,
        evento=f"Status alterado de {anterior} para {dados.status}{motivo}",
        dispositivo_detectado=chip.tipo_dispositivo,
        operador_responsavel=user.nome,
    ))
    db.commit()
    return {"mensagem": f"Status do chip atualizado para {dados.status}."}


@app.put("/api/chips/{iccid}/devolver-estoque")
def devolver_estoque(
    iccid: str,
    db: Session = Depends(database.get_db),
    user: Usuario = Depends(exigir_perfil("admin", "operador")),
):
    chip = db.query(Chip).filter(Chip.iccid == iccid).first()
    if not chip:
        raise HTTPException(status_code=404, detail="Chip não encontrado")
    chip.status = "ESTOQUE"
    chip.tipo_dispositivo = "NAO_DETECTADO"
    chip.modelo_hardware = "Recolhido ao estoque"
    chip.score_confianca = 0
    chip.justificativa_ia = "Chip recolhido ao almoxarifado; pronto para realocação"
    chip.alerta_divergencia = False
    chip.motivo_alerta = None
    chip.imei_anterior = None
    chip.imei_atual = None
    chip.cell_id = None
    chip.latitude = None
    chip.longitude = None
    chip.raio_incerteza_m = None
    chip.metodo_localizacao = None
    chip.gdop = None
    chip.torres_triangulacao_json = None
    chip.endereco_torre = "Almoxarifado Central"
    db.add(TelemetriaLog(
        iccid=iccid,
        evento="Chip recolhido fisicamente para o estoque",
        dispositivo_detectado="ESTOQUE",
        operador_responsavel=user.nome,
    ))
    db.commit()
    return {"mensagem": "Chip devolvido ao estoque."}


@app.delete("/api/chips/{iccid}")
def excluir_chip(
    iccid: str,
    db: Session = Depends(database.get_db),
    _user: Usuario = Depends(exigir_perfil("admin")),
):
    chip = db.query(Chip).filter(Chip.iccid == iccid).first()
    if not chip:
        raise HTTPException(status_code=404, detail="Chip não encontrado")
    db.delete(chip)
    db.commit()
    return {"mensagem": "Chip removido do inventário."}


# ------------------------------------------------------------------ Telemetria & Relatório

@app.get("/api/torres")
def listar_torres(_user: Usuario = Depends(get_usuario_atual)):
    return {
        "torres": [
            {**info, "cell_id": cid, "vizinhas": vizinhas_mais_proximas(cid, max_vizinhas=2)}
            for cid, info in TORRES_ERB_DB.items()
        ]
    }


@app.post("/api/telemetria/sinal-torre")
def receber_sinal_torre(
    payload: TelemetriaIngestao,
    db: Session = Depends(database.get_db),
    user: Usuario = Depends(exigir_perfil("admin", "operador")),
):
    chip = db.query(Chip).filter(Chip.iccid == payload.iccid).first()
    if not chip:
        raise HTTPException(status_code=404, detail="ICCID não encontrado.")
    if chip.status == "BLOQUEADO":
        raise HTTPException(status_code=409, detail="Chip está BLOQUEADO. Desbloqueie antes de registrar tráfego.")

    torre = TORRES_ERB_DB.get(payload.cell_id)
    if torre:
        lat_base, lng_base = torre["lat"], torre["lng"]
        lac = torre["lac"]
        local_torre = torre["local"]
        freq_srv = torre.get("freq_mhz", 1800.0)
        alt_srv = torre.get("altura_m", 35.0)
        tec_srv = payload.tecnologia or torre.get("tecnologia", "4G_LTE")
        az_srv = payload.azimute_graus if payload.azimute_graus is not None else torre.get("azimute_graus")
    elif payload.latitude is not None and payload.longitude is not None:
        lat_base, lng_base = payload.latitude, payload.longitude
        lac = "EXT"
        local_torre = payload.local_torre or f"Torre Externa ({payload.cell_id})"
        freq_srv = 1800.0
        alt_srv = 35.0
        tec_srv = payload.tecnologia
        az_srv = payload.azimute_graus
    else:
        raise HTTPException(status_code=400, detail="Cell ID de torre não reconhecido (informe latitude/longitude para ERB externa).")

    ancoras: list[AncoraERB] = [
        AncoraERB(
            cell_id=payload.cell_id,
            lat=lat_base,
            lng=lng_base,
            freq_mhz=freq_srv,
            altura_m=alt_srv,
            rsrp_dbm=payload.rsrp_dbm,
            timing_advance=payload.timing_advance,
            tecnologia=tec_srv,
            azimute_graus=az_srv,
            local=local_torre,
        )
    ]
    for viz in payload.erbs_vizinhas:
        tv = TORRES_ERB_DB.get(viz.cell_id)
        if tv:
            vlat, vlng = tv["lat"], tv["lng"]
            vlocal = tv["local"]
            vfreq = tv.get("freq_mhz", 1800.0)
            valt = tv.get("altura_m", 35.0)
            vaz = viz.azimute_graus if viz.azimute_graus is not None else tv.get("azimute_graus")
            vtec = viz.tecnologia or tv.get("tecnologia", "4G_LTE")
        elif viz.latitude is not None and viz.longitude is not None:
            vlat, vlng = viz.latitude, viz.longitude
            vlocal = viz.local_torre or viz.cell_id
            vfreq, valt = 1800.0, 35.0
            vaz = viz.azimute_graus
            vtec = viz.tecnologia
        else:
            raise HTTPException(status_code=400, detail=f"ERB vizinha '{viz.cell_id}' não reconhecida.")
        ancoras.append(
            AncoraERB(
                cell_id=viz.cell_id,
                lat=vlat,
                lng=vlng,
                freq_mhz=vfreq,
                altura_m=valt,
                rsrp_dbm=viz.rsrp_dbm,
                timing_advance=viz.timing_advance,
                tecnologia=vtec,
                azimute_graus=vaz,
                local=vlocal,
            )
        )

    tri = triangular_posicao(ancoras, jitter_xy=jitter_metros(chip.iccid))

    novo_total_mb = round(chip.consumo_mb + payload.consumo_adicional_mb, 2)
    imei_ant = chip.imei_atual
    tipo_disp, modelo_hw, score, justificativa, alerta, motivo_alerta = analisar_telemetria_rede(
        payload.imei,
        payload.apn,
        payload.trocas_torre_1h,
        payload.consumo_adicional_mb,
        novo_total_mb,
        chip.franquia_mb,
        imei_anterior=imei_ant,
    )

    chip.status = "ATIVO"
    chip.imei_anterior = imei_ant
    chip.imei_atual = payload.imei
    chip.apn_conectada = payload.apn
    chip.tipo_dispositivo = tipo_disp
    chip.modelo_hardware = modelo_hw
    chip.score_confianca = score
    chip.justificativa_ia = justificativa
    chip.alerta_divergencia = alerta
    chip.motivo_alerta = motivo_alerta
    chip.cell_id = payload.cell_id
    chip.lac = lac
    chip.trocas_torre_1h = payload.trocas_torre_1h
    chip.latitude = tri["latitude"]
    chip.longitude = tri["longitude"]
    chip.raio_incerteza_m = tri["cep95_m"]
    chip.metodo_localizacao = tri["metodo"]
    chip.gdop = tri["gdop"]
    chip.torres_triangulacao_json = json.dumps(tri["ancoras"], ensure_ascii=False)
    chip.endereco_torre = local_torre
    chip.consumo_mb = novo_total_mb
    chip.ultima_sincronizacao = utcnow()

    evento_txt = (
        f"Sinal ERB {payload.cell_id} ({local_torre}) | {tipo_disp} (Score {score}%) | "
        f"{tri['metodo']} (±{tri['cep95_m']}m) | +{payload.consumo_adicional_mb}MB"
    )
    if alerta and motivo_alerta:
        evento_txt += f" ⚠️ [{motivo_alerta}]"

    db.add(TelemetriaLog(
        iccid=chip.iccid,
        evento=evento_txt,
        cell_id=payload.cell_id,
        dispositivo_detectado=tipo_disp,
        operador_responsavel=f"ERB / {user.nome}",
    ))
    db.commit()
    return {
        "mensagem": f"Chip classificado como {tipo_disp} ({score}% conf.) via {tri['metodo']} (±{tri['cep95_m']}m)."
        + (f" ALERTA: {motivo_alerta}" if alerta else ""),
        "alerta": alerta,
        "score": score,
        "tipo_dispositivo": tipo_disp,
        "triangulacao": tri,
    }


@app.get("/api/relatorio/csv")
def exportar_csv(db: Session = Depends(database.get_db), _user: Usuario = Depends(get_usuario_atual)):
    chips = db.query(Chip).all()
    output = io.StringIO()
    writer = csv.writer(output, delimiter=";")
    writer.writerow([
        "ICCID", "Linha", "Operadora", "Status", "Tipo_Dispositivo",
        "Modelo_Hardware", "Score_Confianca_%", "Alerta_Risco", "Motivo_Alerta",
        "IMEI", "APN", "Cell_ID", "LAC", "Local_Torre", "Consumo_MB", "Franquia_MB",
    ])
    for c in chips:
        writer.writerow([
            f'="{c.iccid}"',
            _csv_safe(c.numero_linha),
            _csv_safe(c.operadora),
            _csv_safe(c.status),
            _csv_safe(c.tipo_dispositivo),
            _csv_safe(c.modelo_hardware),
            c.score_confianca,
            "SIM" if c.alerta_divergencia else "NAO",
            _csv_safe(c.motivo_alerta or ""),
            c.imei_atual or "",
            _csv_safe(c.apn_conectada or ""),
            _csv_safe(c.cell_id or ""),
            _csv_safe(c.lac or ""),
            _csv_safe(c.endereco_torre),
            c.consumo_mb,
            c.franquia_mb,
        ])
    output.seek(0)
    return StreamingResponse(
        iter([output.getvalue().encode("utf-8-sig")]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=inventario_chiptrack_pro.csv"},
    )
