@echo off
chcp 65001 > nul
cd /d "%~dp0"
if exist "venv\Scripts\activate.bat" call "venv\Scripts\activate.bat"
echo.
echo Iniciando DragonServiceManeger...
echo Deixe esta janela aberta enquanto o site estiver em uso.
echo.
python app.py
pause
