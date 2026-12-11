"""Configurações de ambiente e caminhos do ChipTrack Pro v2.0."""
from __future__ import annotations

import os
import secrets
import sys

VERSAO = "2.0.0"
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 480
COOKIE_NAME = "chiptrack_session"


def get_base_dir() -> str:
    if getattr(sys, "frozen", False):
        return sys._MEIPASS  # type: ignore[attr-defined]
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def get_data_dir() -> str:
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


BASE_DIR = get_base_dir()
DATA_DIR = get_data_dir()
STATIC_DIR = os.path.join(BASE_DIR, "static")

# Nunca mantém segredo fraco fixo; em desenvolvimento sem variável, gera chave efêmera.
SECRET_KEY = os.getenv("SECRET_KEY") or secrets.token_urlsafe(32)
ADMIN_EMAIL = os.getenv("ADMIN_EMAIL", "admin@chiptrack.com")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "admin123")


def get_database_url() -> str:
    default_db = os.path.join(DATA_DIR, "chiptrack_v4.db")
    url = os.getenv("DATABASE_URL", f"sqlite:///{default_db}")
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    return url
