@echo off
rem Gera dist\ChipTrackPro.exe usando Python 3.10+.
setlocal
cd /d "%~dp0"
python -m venv .venv-build || goto erro
call .venv-build\Scripts\activate.bat
python -m pip install --upgrade pip || goto erro
pip install -r requirements-dev.txt || goto erro
pyinstaller --noconfirm --clean ChipTrackPro.spec || goto erro
echo.
echo Pronto: %~dp0dist\ChipTrackPro.exe
pause
exit /b 0
:erro
echo.
echo Falhou. Veja a mensagem acima.
pause
exit /b 1
