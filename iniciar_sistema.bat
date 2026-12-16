@echo off
setlocal
chcp 65001 > nul
cd /d "%~dp0"
title DragonServiceManeger

echo ================================================
echo          DragonServiceManeger
echo ================================================
echo.

REM Confere se o arquivo principal esta na mesma pasta deste atalho.
if not exist "app.py" (
    echo ERRO: app.py nao foi encontrado.
    echo Coloque este arquivo .bat na pasta principal do projeto,
    echo junto com app.py e requirements.txt.
    echo.
    pause
    exit /b 1
)

if not exist "requirements.txt" (
    echo ERRO: requirements.txt nao foi encontrado.
    echo.
    pause
    exit /b 1
)

REM Usa o ambiente virtual do projeto. Aceita tanto venv quanto .venv.
set "PYTHON_EXE="
if exist "venv\Scripts\python.exe" set "PYTHON_EXE=%CD%\venv\Scripts\python.exe"
if not defined PYTHON_EXE if exist ".venv\Scripts\python.exe" set "PYTHON_EXE=%CD%\.venv\Scripts\python.exe"

REM Se ainda nao houver ambiente virtual, cria um chamado venv.
if not defined PYTHON_EXE (
    echo Ambiente virtual nao encontrado. Criando venv...
    where py > nul 2>&1
    if not errorlevel 1 (
        py -3 -m venv venv
    ) else (
        where python > nul 2>&1
        if errorlevel 1 (
            echo ERRO: Python nao foi encontrado no Windows.
            echo Instale o Python 3 e marque a opcao Add Python to PATH.
            echo.
            pause
            exit /b 1
        )
        python -m venv venv
    )

    if errorlevel 1 (
        echo ERRO: nao foi possivel criar o ambiente virtual.
        echo.
        pause
        exit /b 1
    )

    set "PYTHON_EXE=%CD%\venv\Scripts\python.exe"
)

REM Verifica as bibliotecas principais. So instala dependencias se faltar alguma.
echo Verificando bibliotecas...
"%PYTHON_EXE%" -c "import flask, flask_sqlalchemy, flask_login, flask_wtf, dotenv, reportlab, openpyxl, PIL, waitress" > nul 2>&1
if errorlevel 1 (
    echo Algumas bibliotecas estao faltando. Instalando requirements.txt...
    "%PYTHON_EXE%" -m pip install -r requirements.txt
    if errorlevel 1 (
        echo.
        echo ERRO: nao foi possivel instalar as bibliotecas.
        echo Confira sua conexao com a internet e tente novamente.
        echo.
        pause
        exit /b 1
    )
)

REM Inicia o app com o Python exato do ambiente virtual escolhido.
echo.
echo Iniciando DragonServiceManeger...
echo Deixe esta janela aberta enquanto o sistema estiver em uso.
echo Para encerrar, pressione CTRL+C.
echo.
"%PYTHON_EXE%" app.py

if errorlevel 1 (
    echo.
    echo O sistema foi encerrado com erro. Copie a mensagem exibida acima
    echo e envie para verificarmos.
    echo.
)
pause
endlocal
