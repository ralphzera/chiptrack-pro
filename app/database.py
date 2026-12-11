"""Conexão SQLAlchemy e inicialização de sessão."""
from __future__ import annotations

from sqlalchemy import create_engine, text
from sqlalchemy.orm import declarative_base, sessionmaker

from .config import get_database_url

Base = declarative_base()
engine = None
SessionLocal = None


def configure_engine(database_url: str | None = None):
    global engine, SessionLocal
    url = database_url or get_database_url()
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    if engine is not None:
        engine.dispose()
    engine = create_engine(url, connect_args=connect_args, pool_pre_ping=True)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    return engine


configure_engine()


def ensure_schema():
    from . import models  # noqa: F401
    Base.metadata.create_all(bind=engine)
    if engine.dialect.name == "sqlite":
        extras = {
            "imei_anterior": "VARCHAR(16)",
            "raio_incerteza_m": "FLOAT",
            "metodo_localizacao": "VARCHAR(90)",
            "gdop": "FLOAT",
            "torres_triangulacao_json": "VARCHAR(2000)",
        }
        with engine.begin() as conn:
            cols = {row[1] for row in conn.execute(text("PRAGMA table_info(chips)")).fetchall()}
            if cols:
                for col, sql_type in extras.items():
                    if col not in cols:
                        conn.execute(text(f"ALTER TABLE chips ADD COLUMN {col} {sql_type}"))


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
