@echo off
chcp 65001 > nul
setlocal
cd /d "%~dp0"
set "PYTHON_EXE=python"
if exist "venv\Scripts\python.exe" set "PYTHON_EXE=venv\Scripts\python.exe"
if exist ".venv\Scripts\python.exe" set "PYTHON_EXE=.venv\Scripts\python.exe"
echo.
echo Criando backup do DragonServiceManeger...
echo O backup sera salvo na pasta externa de dados, em backups.
echo.
"%PYTHON_EXE%" backup_data.py
if errorlevel 1 (
    echo.
    echo Nao foi possivel concluir o backup. Confira a mensagem acima.
) else (
    echo.
    echo Backup concluido. Copie uma segunda via para outro dispositivo/local seguro.
)
echo.
pause
endlocal
