"""Ponto de entrada do ChipTrack Pro v2.0 (desktop/servidor local e Uvicorn)."""
from __future__ import annotations

import argparse
import threading
import time
import webbrowser

import uvicorn

from app import config
from app.api import app


def main() -> None:
    ap = argparse.ArgumentParser(description="ChipTrack Pro v2.0 - Telemetria ERB & Inventário SIM")
    ap.add_argument("--porta", type=int, default=8000)
    ap.add_argument("--rede", action="store_true", help="escuta em 0.0.0.0 para acesso na rede local")
    ap.add_argument("--sem-navegador", action="store_true")
    args = ap.parse_args()

    host = "0.0.0.0" if args.rede else "127.0.0.1"
    url = f"http://127.0.0.1:{args.porta}"

    print("====================================================")
    print(f"  ChipTrack Pro v{config.VERSAO} - Servidor Iniciado!")
    print(f"  Acesse: {url}")
    print(f"  Login inicial: {config.ADMIN_EMAIL}")
    print("  Não feche esta janela enquanto usar o sistema.")
    print("====================================================")

    if not args.sem_navegador:
        threading.Thread(target=lambda: (time.sleep(1.2), webbrowser.open(url)), daemon=True).start()

    uvicorn.run(app, host=host, port=args.porta, log_level="warning", log_config=None)


if __name__ == "__main__":
    main()
