@echo off
chcp 65001 > nul
setlocal
cd /d "%~dp0"

echo.
echo ================================================
echo       DragonServiceManeger - Inicializador
echo ================================================
echo.

set "PYTHON_EXE=python"
if exist "venv\Scripts\python.exe" set "PYTHON_EXE=venv\Scripts\python.exe"
if exist ".venv\Scripts\python.exe" set "PYTHON_EXE=.venv\Scripts\python.exe"

if not exist ".env" (
    echo ERRO: arquivo .env nao encontrado.
    echo Copie .env.example para .env e configure SECRET_KEY e DATA_DIR.
    echo.
    pause
    exit /b 1
)

if not exist "requirements.txt" (
    echo ERRO: requirements.txt nao encontrado. Este arquivo deve ficar junto de app.py.
    echo.
    pause
    exit /b 1
)

echo Verificando dependencias...
"%PYTHON_EXE%" -m pip install -r requirements.txt
if errorlevel 1 (
    echo.
    echo ERRO ao instalar/verificar dependencias.
    pause
    exit /b 1
)

echo.
echo Iniciando DragonServiceManeger...
echo Mantenha esta janela aberta enquanto o sistema estiver em uso.
echo.
"%PYTHON_EXE%" app.py
if errorlevel 1 (
    echo.
    echo O sistema encerrou com erro. Confira a mensagem acima.
)
pause
endlocal
