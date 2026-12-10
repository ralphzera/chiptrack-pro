import os
import sys
import csv
import io
import time
import threading
import webbrowser
import datetime
import random
from typing import Optional, List
from fastapi import FastAPI, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import create_engine, Column, Integer, String, Float, DateTime, ForeignKey, Boolean
from sqlalchemy.orm import declarative_base, sessionmaker, Session, relationship
from passlib.context import CryptContext
import jwt
import uvicorn

def get_base_dir():
    if getattr(sys, 'frozen', False):
        return sys._MEIPASS
    return os.path.dirname(os.path.abspath(__file__))

def get_data_dir():
    if getattr(sys, 'frozen', False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))

BASE_DIR = get_base_dir()
DATA_DIR = get_data_dir()

# ==========================================
# CONFIGURAÇÕES (Suporta Variáveis de Ambiente p/ Deploy)
# ==========================================
SECRET_KEY = os.getenv("SECRET_KEY", "chave_super_secreta_chiptrack_tcc_2026")
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 480
ADMIN_EMAIL = os.getenv("ADMIN_EMAIL", "admin@chiptrack.com")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "admin123")

DB_PATH = os.path.join(DATA_DIR, "chiptrack_v4.db")
DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{DB_PATH}")
connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}

engine = create_engine(DATABASE_URL, connect_args=connect_args)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login")

# ==========================================
# MODELOS DO BANCO DE DADOS
# ==========================================
class Usuario(Base):
    __tablename__ = "usuarios"
    id = Column(Integer, primary_key=True, index=True)
    nome = Column(String, nullable=False)
    email = Column(String, unique=True, index=True, nullable=False)
    senha_hash = Column(String, nullable=False)
    perfil = Column(String, default="admin")

class Chip(Base):
    __tablename__ = "chips"
    iccid = Column(String(20), primary_key=True, index=True)
    numero_linha = Column(String(20), nullable=False)
    operadora = Column(String(30), nullable=False)
    franquia_mb = Column(Float, default=1024.0)
    consumo_mb = Column(Float, default=0.0)
    status = Column(String(20), default="ESTOQUE") # ESTOQUE | ATIVO | BLOQUEADO
    
    # Inferência Técnica (POS vs Celular)
    tipo_dispositivo = Column(String(20), default="NAO_DETECTADO")
    modelo_hardware = Column(String(60), default="Aguardando conexão na torre")
    score_confianca = Column(Integer, default=0) # 0 a 100%
    justificativa_ia = Column(String(250), default="Chip virgem no almoxarifado")
    
    # Alertas de Divergência / Risco
    alerta_divergencia = Column(Boolean, default=False)
    motivo_alerta = Column(String(200), nullable=True)
    
    # Dados de Rede / ERB
    imei_atual = Column(String(15), nullable=True)
    apn_conectada = Column(String(50), nullable=True)
    mcc = Column(String(5), default="724")
    mnc = Column(String(5), default="06")
    lac = Column(String(10), nullable=True)
    cell_id = Column(String(15), nullable=True)
    trocas_torre_1h = Column(Integer, default=0)
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    endereco_torre = Column(String(120), default="Almoxarifado Central")
    data_cadastro = Column(DateTime, default=datetime.datetime.utcnow)
    ultima_sincronizacao = Column(DateTime, default=datetime.datetime.utcnow)

    logs = relationship("TelemetriaLog", back_populates="chip", cascade="all, delete-orphan")

class TelemetriaLog(Base):
    __tablename__ = "telemetria_logs"
    id = Column(Integer, primary_key=True, index=True)
    iccid = Column(String(20), ForeignKey("chips.iccid"))
    evento = Column(String(250))
    cell_id = Column(String(15), nullable=True)
    dispositivo_detectado = Column(String(20))
    operador_responsavel = Column(String(80), default="Sistema / ERB")
    data_hora = Column(DateTime, default=datetime.datetime.utcnow)
    chip = relationship("Chip", back_populates="logs")

Base.metadata.create_all(bind=engine)

# ==========================================
# BASE DE CONHECIMENTO DE TORRES E HARDWARE
# ==========================================
TAC_DATABASE = {
    "35489210": ("POS", "Ingenico Move/5000 (Maquininha)"),
    "35910422": ("POS", "PAX A920 Smart POS"),
    "35721109": ("POS", "Gertec MP35P"),
    "35209941": ("CELULAR", "Samsung Galaxy A54 5G"),
    "35681204": ("CELULAR", "Motorola Moto G84"),
    "35390188": ("CELULAR", "Apple iPhone 13")
}

TORRES_ERB_DB = {
    "ERB-724-101": {"lac": "4102", "lat": -20.1286, "lng": -40.3078, "local": "Torre Serra Centro (Av. Central)"},
    "ERB-724-205": {"lac": "4105", "lat": -20.1965, "lng": -40.2580, "local": "Torre Laranjeiras (Av. Civit)"},
    "ERB-724-309": {"lac": "4110", "lat": -20.2976, "lng": -40.2958, "local": "Torre Vitória (Reta da Penha)"},
    "ERB-724-412": {"lac": "4118", "lat": -20.3412, "lng": -40.3881, "local": "Torre Cariacica (Campo Grande)"},
    "ERB-724-518": {"lac": "4122", "lat": -20.3297, "lng": -40.2925, "local": "Torre Vila Velha (Praia da Costa)"},
}

def analisar_telemetria_rede(imei: str, apn: str, trocas_torre_1h: int, consumo_adicional_mb: float, novo_total_mb: float, franquia_mb: float):
    """
    Calcula:
    1. Tipo de dispositivo (POS vs CELULAR)
    2. Score de confiança (0-100%)
    3. Justificativa técnica detalhada para auditoria
    4. Detecção de anomalias / divergências operacionais
    """
    tac = imei[:8] if imei and len(imei) >= 8 else ""
    tac_info = TAC_DATABASE.get(tac)
    is_apn_m2m = any(k in apn.lower() for k in ["m2m", "pos", "iot"])
    
    score = 50
    fatores = []
    alerta = False
    motivos_alerta = []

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

    if novo_total_mb >= franquia_mb * 0.85:
        alerta = True
        pct = round((novo_total_mb / franquia_mb) * 100)
        motivos_alerta.append(f"Consumo crítico: {pct}% da franquia atingida")

    score = max(55, min(99, score))
    justificativa = " • ".join(fatores)
    motivo_alerta_str = " | ".join(motivos_alerta) if motivos_alerta else None
    return tipo_disp, modelo_hw, score, justificativa, alerta, motivo_alerta_str

# ==========================================
# SCHEMAS PYDANTIC
# ==========================================
class ChipCreate(BaseModel):
    iccid: str = Field(..., min_length=19, max_length=20)
    numero_linha: str
    operadora: str
    franquia_mb: float = 1024.0

class TelemetriaIngestao(BaseModel):
    iccid: str
    imei: str
    apn: str
    cell_id: str
    trocas_torre_1h: int
    consumo_adicional_mb: float

# ==========================================
# DEPENDÊNCIAS E AUTENTICAÇÃO
# ==========================================
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

def criar_token_acesso(data: dict):
    to_encode = data.copy()
    expire = datetime.datetime.utcnow() + datetime.timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)

def get_usuario_atual(token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)):
    cred_exc = HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Sessão inválida ou expirada")
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        email: str = payload.get("sub")
        if email is None:
            raise cred_exc
    except jwt.PyJWTError:
        raise cred_exc
    user = db.query(Usuario).filter(Usuario.email == email).first()
    if user is None:
        raise cred_exc
    return user

def popular_dados_iniciais():
    db = SessionLocal()
    if not db.query(Usuario).filter(Usuario.email == ADMIN_EMAIL).first():
        admin = Usuario(
            nome="Gestor Telecom",
            email=ADMIN_EMAIL,
            senha_hash=pwd_context.hash(ADMIN_PASSWORD),
            perfil="admin"
        )
        db.add(admin)
    
    if db.query(Chip).count() == 0:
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
                latitude=-20.1965, longitude=-40.2580, endereco_torre="Torre Laranjeiras (Av. Civit)"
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
                latitude=-20.2976, longitude=-40.2958, endereco_torre="Torre Vitória (Reta da Penha)"
            ),
            Chip(
                iccid="8955041030001192834", numero_linha="(27) 99601-8832", operadora="TIM",
                franquia_mb=500.0, consumo_mb=0.0, status="ESTOQUE",
                tipo_dispositivo="NAO_DETECTADO", modelo_hardware="Chip virgem no estoque",
                score_confianca=0,
                justificativa_ia="Aguardando primeira autenticação na torre (ERB)",
                endereco_torre="Almoxarifado Central"
            )
        ]
        db.add_all(exemplos)
        db.commit()
        db.add_all([
            TelemetriaLog(iccid="8955061020004819201", evento="Autenticação ERB-724-205 confirmada como POS (Score 99%)", cell_id="ERB-724-205", dispositivo_detectado="POS", operador_responsavel="Antena ERB"),
            TelemetriaLog(iccid="8955022090007718345", evento="Alerta de franquia (89%) na ERB-724-309 — Smartphone", cell_id="ERB-724-309", dispositivo_detectado="CELULAR", operador_responsavel="Antena ERB"),
            TelemetriaLog(iccid="8955041030001192834", evento="Lote cadastrado no estoque via leitor de código de barras ICCID", dispositivo_detectado="ESTOQUE", operador_responsavel="Gestor Telecom")
        ])
    db.commit()
    db.close()

popular_dados_iniciais()

# ==========================================
# APLICAÇÃO FASTAPI E ROTAS
# ==========================================
app = FastAPI(title="ChipTrack Pro v4 API")
STATIC_DIR = os.path.join(BASE_DIR, "static")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

@app.get("/")
def servir_frontend():
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))

@app.post("/api/auth/login")
def login(form_data: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    user = db.query(Usuario).filter(Usuario.email == form_data.username).first()
    if not user or not pwd_context.verify(form_data.password, user.senha_hash):
        raise HTTPException(status_code=400, detail="E-mail ou senha incorretos")
    token = criar_token_acesso({"sub": user.email, "nome": user.nome})
    return {"access_token": token, "token_type": "bearer", "usuario": {"nome": user.nome, "email": user.email}}

@app.get("/api/chips")
def listar_chips(db: Session = Depends(get_db), user: Usuario = Depends(get_usuario_atual)):
    chips = db.query(Chip).all()
    logs = db.query(TelemetriaLog).order_by(TelemetriaLog.data_hora.desc()).limit(30).all()
    
    # Cálculo de estoque mínimo por operadora (alerta se < 2 unidades livres)
    operadoras = ["Vivo", "Claro", "TIM", "Arqia M2M"]
    estoque_por_operadora = {}
    for op in operadoras:
        qtd = sum(1 for c in chips if c.operadora == op and c.status == "ESTOQUE")
        estoque_por_operadora[op] = {"disponivel": qtd, "baixo": qtd < 2}

    return {
        "chips": chips,
        "logs": logs,
        "estoque_por_operadora": estoque_por_operadora
    }

@app.get("/api/chips/{iccid}/historico")
def historico_chip(iccid: str, db: Session = Depends(get_db), user: Usuario = Depends(get_usuario_atual)):
    chip = db.query(Chip).filter(Chip.iccid == iccid).first()
    if not chip:
        raise HTTPException(status_code=404, detail="Chip não encontrado")
    logs = db.query(TelemetriaLog).filter(TelemetriaLog.iccid == iccid).order_by(TelemetriaLog.data_hora.desc()).all()
    return {"chip": chip, "historico": logs}

@app.post("/api/chips")
def cadastrar_chip(dados: ChipCreate, db: Session = Depends(get_db), user: Usuario = Depends(get_usuario_atual)):
    if not dados.iccid.isdigit():
        raise HTTPException(status_code=400, detail="O código ICCID deve conter apenas números (19 ou 20 dígitos).")
    if db.query(Chip).filter(Chip.iccid == dados.iccid).first():
        raise HTTPException(status_code=400, detail="Este ICCID já está cadastrado no sistema.")
    
    novo_chip = Chip(
        iccid=dados.iccid,
        numero_linha=dados.numero_linha,
        operadora=dados.operadora,
        franquia_mb=dados.franquia_mb,
        status="ESTOQUE",
        justificativa_ia="Aguardando primeira autenticação na torre (ERB)"
    )
    db.add(novo_chip)
    db.add(TelemetriaLog(
        iccid=dados.iccid,
        evento="Chip cadastrado no estoque via leitor ICCID",
        dispositivo_detectado="ESTOQUE",
        operador_responsavel=user.nome
    ))
    db.commit()
    return {"mensagem": "Chip cadastrado com sucesso no estoque!"}

@app.post("/api/telemetria/sinal-torre")
def receber_sinal_torre(payload: TelemetriaIngestao, db: Session = Depends(get_db), user: Usuario = Depends(get_usuario_atual)):
    chip = db.query(Chip).filter(Chip.iccid == payload.iccid).first()
    if not chip:
        raise HTTPException(status_code=404, detail="ICCID não encontrado.")
    
    torre = TORRES_ERB_DB.get(payload.cell_id)
    if not torre:
        raise HTTPException(status_code=400, detail="Cell ID de torre não reconhecido.")

    novo_total_mb = round(chip.consumo_mb + payload.consumo_adicional_mb, 2)
    tipo_disp, modelo_hw, score, justificativa, alerta, motivo_alerta = analisar_telemetria_rede(
        payload.imei, payload.apn, payload.trocas_torre_1h, payload.consumo_adicional_mb, novo_total_mb, chip.franquia_mb
    )
    
    chip.status = "ATIVO"
    chip.imei_atual = payload.imei
    chip.apn_conectada = payload.apn
    chip.tipo_dispositivo = tipo_disp
    chip.modelo_hardware = modelo_hw
    chip.score_confianca = score
    chip.justificativa_ia = justificativa
    chip.alerta_divergencia = alerta
    chip.motivo_alerta = motivo_alerta
    chip.cell_id = payload.cell_id
    chip.lac = torre["lac"]
    chip.trocas_torre_1h = payload.trocas_torre_1h
    chip.latitude = torre["lat"] + random.uniform(-0.002, 0.002)
    chip.longitude = torre["lng"] + random.uniform(-0.002, 0.002)
    chip.endereco_torre = torre["local"]
    chip.consumo_mb = novo_total_mb
    chip.ultima_sincronizacao = datetime.datetime.utcnow()

    evento_txt = f"Sinal ERB {payload.cell_id} ({torre['local']}) | {tipo_disp} (Score {score}%) | +{payload.consumo_adicional_mb}MB"
    if alerta and motivo_alerta:
        evento_txt += f" ⚠️ [{motivo_alerta}]"

    log = TelemetriaLog(
        iccid=chip.iccid,
        evento=evento_txt,
        cell_id=payload.cell_id,
        dispositivo_detectado=tipo_disp,
        operador_responsavel=f"ERB / {user.nome}"
    )
    db.add(log)
    db.commit()
    return {
        "mensagem": f"Chip classificado como {tipo_disp} ({score}% de confiança) na {torre['local']}." + (f" ALERTA: {motivo_alerta}" if alerta else "")
    }

@app.put("/api/chips/{iccid}/devolver-estoque")
def devolver_estoque(iccid: str, db: Session = Depends(get_db), user: Usuario = Depends(get_usuario_atual)):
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
    chip.imei_atual = None
    chip.cell_id = None
    chip.latitude = None
    chip.longitude = None
    chip.endereco_torre = "Almoxarifado Central"
    db.add(TelemetriaLog(
        iccid=iccid,
        evento="Chip recolhido fisicamente para o estoque",
        dispositivo_detectado="ESTOQUE",
        operador_responsavel=user.nome
    ))
    db.commit()
    return {"mensagem": "Chip devolvido ao estoque."}

@app.get("/api/relatorio/csv")
def exportar_csv(db: Session = Depends(get_db), user: Usuario = Depends(get_usuario_atual)):
    chips = db.query(Chip).all()
    output = io.StringIO()
    writer = csv.writer(output, delimiter=";")
    writer.writerow([
        "ICCID", "Linha", "Operadora", "Status", "Tipo_Dispositivo",
        "Modelo_Hardware", "Score_Confianca_%", "Alerta_Risco", "Motivo_Alerta",
        "IMEI", "APN", "Cell_ID", "LAC", "Local_Torre", "Consumo_MB", "Franquia_MB"
    ])
    for c in chips:
        writer.writerow([
            f'="{c.iccid}"', c.numero_linha, c.operadora, c.status, c.tipo_dispositivo,
            c.modelo_hardware, c.score_confianca, "SIM" if c.alerta_divergencia else "NAO",
            c.motivo_alerta or "", c.imei_atual or "", c.apn_conectada or "",
            c.cell_id or "", c.lac or "", c.endereco_torre, c.consumo_mb, c.franquia_mb
        ])
    output.seek(0)
    return StreamingResponse(
        iter([output.getvalue().encode("utf-8-sig")]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=inventario_chiptrack_pro.csv"}
    )

def abrir_navegador():
    time.sleep(1.5)
    webbrowser.open("http://127.0.0.1:8000")

if __name__ == "__main__":
    print("====================================================")
    print("  ChipTrack Pro v4.0 - Servidor Iniciado!")
    print("  Acesse: http://127.0.0.1:8000")
    print(f"  Login: {ADMIN_EMAIL} | Senha: {ADMIN_PASSWORD}")
    print("  Não feche esta janela enquanto usar o sistema.")
    print("====================================================")
    threading.Thread(target=abrir_navegador, daemon=True).start()
    uvicorn.run(app, host="127.0.0.1", port=8000, log_level="warning")
