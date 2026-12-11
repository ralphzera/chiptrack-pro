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
        with engine.begin() as conn:
            cols = {row[1] for row in conn.execute(text("PRAGMA table_info(chips)")).fetchall()}
            if cols and "imei_anterior" not in cols:
                conn.execute(text("ALTER TABLE chips ADD COLUMN imei_anterior VARCHAR(16)"))


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
