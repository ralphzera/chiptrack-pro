"""Modelos ORM (Usuários, Chips e Logs de Telemetria)."""
from __future__ import annotations

import datetime

from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Integer, String
from sqlalchemy.orm import relationship

from .database import Base


def utcnow() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


class Usuario(Base):
    __tablename__ = "usuarios"
    id = Column(Integer, primary_key=True, index=True)
    nome = Column(String, nullable=False)
    email = Column(String, unique=True, index=True, nullable=False)
    senha_hash = Column(String, nullable=False)
    perfil = Column(String, default="admin")  # admin | operador | auditor


class Chip(Base):
    __tablename__ = "chips"
    iccid = Column(String(20), primary_key=True, index=True)
    numero_linha = Column(String(25), nullable=False)
    operadora = Column(String(40), nullable=False)
    franquia_mb = Column(Float, default=1024.0)
    consumo_mb = Column(Float, default=0.0)
    status = Column(String(20), default="ESTOQUE")  # ESTOQUE | ATIVO | BLOQUEADO

    # Inferência Técnica (POS vs Celular)
    tipo_dispositivo = Column(String(20), default="NAO_DETECTADO")
    modelo_hardware = Column(String(80), default="Aguardando conexão na torre")
    score_confianca = Column(Integer, default=0)
    justificativa_ia = Column(String(300), default="Chip virgem no almoxarifado")

    # Alertas de Divergência / Risco
    alerta_divergencia = Column(Boolean, default=False)
    motivo_alerta = Column(String(250), nullable=True)

    # Dados de Rede / ERB
    imei_atual = Column(String(16), nullable=True)
    imei_anterior = Column(String(16), nullable=True)
    apn_conectada = Column(String(80), nullable=True)
    mcc = Column(String(5), default="724")
    mnc = Column(String(5), default="06")
    lac = Column(String(10), nullable=True)
    cell_id = Column(String(30), nullable=True)
    trocas_torre_1h = Column(Integer, default=0)
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    raio_incerteza_m = Column(Float, nullable=True)
    metodo_localizacao = Column(String(90), nullable=True)
    gdop = Column(Float, nullable=True)
    torres_triangulacao_json = Column(String(2000), nullable=True)
    endereco_torre = Column(String(120), default="Almoxarifado Central")
    data_cadastro = Column(DateTime(timezone=True), default=utcnow)
    ultima_sincronizacao = Column(DateTime(timezone=True), default=utcnow)

    logs = relationship("TelemetriaLog", back_populates="chip", cascade="all, delete-orphan")


class TelemetriaLog(Base):
    __tablename__ = "telemetria_logs"
    id = Column(Integer, primary_key=True, index=True)
    iccid = Column(String(20), ForeignKey("chips.iccid"))
    evento = Column(String(300))
    cell_id = Column(String(30), nullable=True)
    dispositivo_detectado = Column(String(20))
    operador_responsavel = Column(String(80), default="Sistema / ERB")
    data_hora = Column(DateTime(timezone=True), default=utcnow)
    chip = relationship("Chip", back_populates="logs")
