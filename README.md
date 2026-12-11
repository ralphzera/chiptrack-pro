# ChipTrack Pro (v2.0)

Sistema web/desktop (FastAPI + SQLAlchemy + JWT/Cookie HttpOnly) para controle de inventário de cartões SIM/M2M (ICCID), estoque mínimo por operadora, rastreamento por estação rádio base (ERB) e motor heurístico de classificação **POS vs. Celular** com detecção de anomalias e **SIM Swap**.

> **Nota sobre o modo de demonstração:** os eventos de torre (`POST /api/telemetria/sinal-torre`) funcionam tanto com o simulador embutido no painel quanto com payloads externos (incluindo coordenadas customizadas de ERB).

## Melhorias da v2.0
- **Scanner Local de Código de Barras (Hardware Local):**
  - **Câmera local / Webcam / Celular:** decodificação 100% offline via `@zxing/library` embutido em `/static/vendor/zxing.min.js` + `BarcodeDetector` nativo (suporta Code 128, ITF, Code 39, EAN-13, QR Code, DataMatrix e PDF417), seletor de câmera, lanterna (quando suportada) e leitura de foto/imagem.
  - **Leitor Físico USB / Bluetooth (Pistola Laser HID):** captura automática de rajadas de leitura + campo dedicado no modal do scanner.
  - **Modo Unitário e Modo Contínuo (Almoxarifado):** no modo contínuo, cada chip bipado é decodificado via `GET /api/chips/decodificar-iccid` (com detecção automática de operadora pelo prefixo `8955xx` e validação Luhn) e cadastrado imediatamente no estoque sem precisar digitar o número da linha.
- **Triangulação RF Híbrida 3GPP (`app/triangulacao.py`):**
  - Substitui a aproximação simples por torre única por um motor de **Multilateração WNLS (Levenberg-Marquardt)** sobre plano tangente local (ENU).
  - Inversão de perda de percurso adaptada à frequência (**Okumura-Hata** `<1500 MHz`, **COST-231 Hata** `1500–2700 MHz` e **3GPP TR 38.901 UMa** `>2700 MHz`), fundida por variância mínima com **Timing Advance** (`5G NR 39,0625 m`, `4G LTE 78,125 m`, `2G GSM 553,5 m`) e **azimute setorial** das ERBs.
  - Calcula e exibe no mapa **GDOP**, raio de incerteza **CEP95** e raios de alcance para as ERBs âncora.
- **Arquitetura modular (`app/`):** separação limpa entre `config.py`, `database.py`, `models.py`, `auth.py`, `schemas.py`, `telemetria.py`, `triangulacao.py` e `api.py`.
- **Segurança reforçada:**
  - Sessão via cookie `HttpOnly` (`SameSite=Lax`) além de suporte a Bearer JWT.
  - Remoção de senha hardcoded no `render.yaml` (`generateValue: true`) e chave JWT efêmera se `SECRET_KEY` não for definida.
  - Escape completo de HTML no frontend (proteção contra XSS) e proteção contra *CSV Formula Injection* em `/api/relatorio/csv`.
  - Controle de acesso por perfil (**RBAC**): `admin`, `operador` e `auditor` (somente leitura).
- **Novas funcionalidades operacionais:**
  - Detecção automática de **SIM Swap** (alteração abrupta de IMEI entre sessões).
  - **Importação em lote (CSV)** de ICCIDs (`POST /api/chips/importar-lote`).
  - **Bloqueio / Desbloqueio** preventivo de linha (`PUT /api/chips/{iccid}/status`), edição (`PATCH`) e exclusão administrativa (`DELETE`).
  - Jitter geográfico determinístico por ICCID e suporte a ERBs externas com latitude/longitude próprias.
  - Banco **PostgreSQL** pré-configurado no `render.yaml` para persistência em nuvem.
- **Qualidade e empacotamento:** suíte `pytest`, workflow CI/CD no GitHub Actions e empacotamento Windows (`ChipTrackPro.spec` / `build.bat`).

## Estrutura
```
main.py                    ponto de entrada (CLI + Uvicorn)
app/
  config.py                variáveis de ambiente e caminhos
  database.py              engine SQLAlchemy e migração leve de esquema
  models.py                modelos Usuario, Chip e TelemetriaLog
  auth.py                  bcrypt, JWT, cookie HttpOnly e RBAC
  schemas.py               validações Pydantic v2
  telemetria.py            base TAC/ERB, motor de score e SIM Swap
  api.py                   rotas REST e seed inicial
static/index.html          painel web (com fallback offline)
tests/test_chiptrack.py    suíte de testes automatizados
```

## Rodar localmente
```bash
pip install -r requirements.txt
python main.py
# ou com reload:
uvicorn main:app --reload
```
Acesse `http://127.0.0.1:8000` (em `localhost`, a tela exibe um atalho para preencher as credenciais padrão de demonstração local `ADMIN_EMAIL` / `ADMIN_PASSWORD`).

## Testes
```bash
pip install -r requirements-dev.txt
pytest -q tests
```

## Gerar executável Windows (.exe)
Execute `build.bat` ou:
```bash
pyinstaller --noconfirm --clean ChipTrackPro.spec
```
O executável final é gerado em `dist\ChipTrackPro.exe`.
