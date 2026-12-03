@echo off
setlocal EnableDelayedExpansion
title Clutch Studio - launcher
cd /d "%~dp0"

rem ---------------------------------------------------------------------
rem Acha o Python SEM executar nada para detectar (deteccao 100%% por
rem sistema de arquivos; "python" do PATH pode ser o stub da Store).
rem Ordem: python_path.txt (override manual) > uv 3.12 > uv (qualquer) >
rem        instalacao classica em %%LOCALAPPDATA%%\Programs\Python.
rem O app em si e stdlib pura: qualquer Python 3.10+ serve. O OpenCV fica
rem no venv-cortes separado (botao "Instalar dependencias" dentro do app).
rem ---------------------------------------------------------------------
set "PY="

if exist "%~dp0python_path.txt" (
  set /p PY=<"%~dp0python_path.txt"
  if not exist "!PY!" set "PY="
)

if not defined PY (
  for /d %%D in ("%APPDATA%\uv\python\cpython-3.12*") do (
    if exist "%%~fD\python.exe" set "PY=%%~fD\python.exe"
  )
)
if not defined PY (
  for /d %%D in ("%APPDATA%\uv\python\cpython-*") do (
    if exist "%%~fD\python.exe" set "PY=%%~fD\python.exe"
  )
)
if not defined PY (
  for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do (
    if exist "%%~fD\python.exe" set "PY=%%~fD\python.exe"
  )
)

if not defined PY (
  echo.
  echo  [ERRO] Nenhum Python encontrado.
  echo  Rode "Instalar Clutch Studio.bat" ou instale com:
  echo    winget install astral-sh.uv   e depois:  uv python install 3.12
  echo  Ou grave o caminho completo do python.exe em python_path.txt ao lado deste .bat
  echo.
  pause
  exit /b 1
)

rem ---------------------------------------------------------------------
rem Sobe o servidor em SEGUNDO PLANO (pythonw = sem janela preta que o
rem usuario fecha sem querer, matando o app). Encerrar = botao "encerrar
rem o app" dentro da propria interface. Erros de boot ficam em app.log.
rem ---------------------------------------------------------------------
set "PYW=!PY:python.exe=pythonw.exe!"
if exist "!PYW!" (
  start "" "!PYW!" app.py
  echo Clutch Studio iniciando em segundo plano - a janela do app abre sozinha.
  ping -n 3 127.0.0.1 >nul
  exit /b 0
)

echo Usando: !PY!
echo Fechar esta janela ENCERRA o app (e o agendador).
"!PY!" app.py
pause
