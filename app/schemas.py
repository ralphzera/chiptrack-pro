"""Schemas Pydantic com validações estritas para entrada da API."""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator


class ChipCreate(BaseModel):
    iccid: str = Field(..., min_length=19, max_length=20)
    numero_linha: str = Field("A definir (Estoque)", min_length=8, max_length=25)
    operadora: str = Field(..., min_length=2, max_length=40)
    franquia_mb: float = Field(1024.0, gt=0, le=1048576)

    @field_validator("numero_linha", mode="before")
    @classmethod
    def normalizar_numero_linha(cls, v: Optional[str]) -> str:
        if v is None or not str(v).strip():
            return "A definir (Estoque)"
        return str(v).strip()

    @field_validator("iccid")
    @classmethod
    def validar_iccid(cls, v: str) -> str:
        limpo = v.strip()
        if not limpo.isdigit():
            raise ValueError("O código ICCID deve conter apenas números (19 ou 20 dígitos).")
        return limpo


class ChipUpdate(BaseModel):
    numero_linha: Optional[str] = Field(None, min_length=8, max_length=25)
    operadora: Optional[str] = Field(None, min_length=2, max_length=40)
    franquia_mb: Optional[float] = Field(None, gt=0, le=1048576)


class ChipStatusUpdate(BaseModel):
    status: Literal["ATIVO", "BLOQUEADO", "ESTOQUE"]
    motivo: Optional[str] = Field(None, max_length=180)


class MedicaoERBVizinha(BaseModel):
    cell_id: str = Field(..., min_length=3, max_length=30)
    rsrp_dbm: float = Field(..., ge=-140, le=-40)
    timing_advance: Optional[int] = Field(None, ge=0, le=3846)
    tecnologia: Literal["5G_NR", "4G_LTE", "2G_GSM"] = "4G_LTE"
    azimute_graus: Optional[float] = Field(None, ge=0, le=360)
    latitude: Optional[float] = Field(None, ge=-90, le=90)
    longitude: Optional[float] = Field(None, ge=-180, le=180)
    local_torre: Optional[str] = Field(None, max_length=120)


class TelemetriaIngestao(BaseModel):
    iccid: str = Field(..., min_length=19, max_length=20)
    imei: str = Field(..., min_length=8, max_length=16)
    apn: str = Field(..., min_length=2, max_length=80)
    cell_id: str = Field(..., min_length=3, max_length=30)
    trocas_torre_1h: int = Field(..., ge=0, le=500)
    consumo_adicional_mb: float = Field(..., ge=0, le=1048576)
    latitude: Optional[float] = Field(None, ge=-90, le=90)
    longitude: Optional[float] = Field(None, ge=-180, le=180)
    local_torre: Optional[str] = Field(None, max_length=120)
    rsrp_dbm: Optional[float] = Field(None, ge=-140, le=-40)
    timing_advance: Optional[int] = Field(None, ge=0, le=3846)
    tecnologia: Literal["5G_NR", "4G_LTE", "2G_GSM"] = "4G_LTE"
    azimute_graus: Optional[float] = Field(None, ge=0, le=360)
    erbs_vizinhas: list[MedicaoERBVizinha] = Field(default_factory=list, max_length=6)

    @field_validator("imei")
    @classmethod
    def validar_imei(cls, v: str) -> str:
        limpo = v.strip()
        if not limpo.isdigit():
            raise ValueError("IMEI deve conter apenas dígitos.")
        return limpo


class ImportacaoLoteRequest(BaseModel):
    linhas_csv: str = Field(..., min_length=5, max_length=200000)


class UsuarioCreate(BaseModel):
    nome: str = Field(..., min_length=2, max_length=80)
    email: str = Field(..., min_length=5, max_length=120)
    senha: str = Field(..., min_length=6, max_length=72)
    perfil: Literal["admin", "operador", "auditor"] = "operador"
