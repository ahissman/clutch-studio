@echo off
setlocal EnableDelayedExpansion
title Instalador do Clutch Studio
cd /d "%~dp0"

echo ============================================================
echo   Clutch Studio - instalacao de primeira execucao
echo   (pode rodar de novo a qualquer momento: so completa o que falta)
echo ============================================================
echo.
echo REGRA: o essencial (atalho + launcher) e criado ANTES de qualquer
echo download. Falha de dependencia vira aviso, nunca aborta no meio.
echo.

set "AVISOS="
set "WINGET=1"
where winget >nul 2>nul
if errorlevel 1 (
  set "WINGET="
  set "AVISOS=1"
  echo [AVISO] winget nao encontrado - Windows desatualizado. Os downloads
  echo         automaticos serao pulados; instale as pendencias pela loja/manual.
  echo.
)

rem ---------------- 1/5: atalho na area de trabalho (essencial primeiro) ----------------
echo [1/5] Criando o atalho na area de trabalho...
powershell -NoProfile -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop')+'\Clutch Studio.lnk'); $s.TargetPath='%~dp0Clutch Studio.bat'; $s.WorkingDirectory='%~dp0'; $s.IconLocation='%SystemRoot%\System32\imageres.dll,187'; $s.Save()" >nul 2>nul
if errorlevel 1 (
  set "AVISOS=1"
  echo [AVISO] Nao consegui criar o atalho - abra pelo arquivo "Clutch Studio.bat".
)

rem ---------------- 2/5: Python (uv + CPython 3.12) ----------------
rem Deteccao 100%% por sistema de arquivos: nunca executa py/python para descobrir.
set "UV="
where uv >nul 2>nul && for /f "delims=" %%U in ('where uv') do if not defined UV set "UV=%%U"
if not defined UV if exist "%LOCALAPPDATA%\Microsoft\WinGet\Links\uv.exe" set "UV=%LOCALAPPDATA%\Microsoft\WinGet\Links\uv.exe"

set "TEMPY="
for /d %%D in ("%APPDATA%\uv\python\cpython-3.12*") do if exist "%%~fD\python.exe" set "TEMPY=%%~fD\python.exe"
if not defined TEMPY for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python312") do if exist "%%~fD\python.exe" set "TEMPY=%%~fD\python.exe"

if defined TEMPY (
  echo [2/5] Python 3.12 ja instalado.
) else (
  if not defined UV if defined WINGET (
    echo [2/5] Instalando o uv gerenciador de Python...
    winget install --id astral-sh.uv -e --silent --accept-package-agreements --accept-source-agreements
    if exist "%LOCALAPPDATA%\Microsoft\WinGet\Links\uv.exe" set "UV=%LOCALAPPDATA%\Microsoft\WinGet\Links\uv.exe"
  )
  if defined UV (
    echo [2/5] Instalando o Python 3.12 - o OpenCV 4.x so tem wheel ate o 3.12...
    "!UV!" python install 3.12
  ) else (
    set "AVISOS=1"
    echo [AVISO] Nao consegui instalar o Python automaticamente.
    echo         Instale manualmente: winget install astral-sh.uv  e  uv python install 3.12
  )
)

rem ---------------- 3/5: ffmpeg ----------------
where ffmpeg >nul 2>nul
if not errorlevel 1 (
  echo [3/5] ffmpeg ja instalado.
) else (
  if exist "%LOCALAPPDATA%\Microsoft\WinGet\Links\ffmpeg.exe" (
    echo [3/5] ffmpeg ja instalado via winget.
  ) else if defined WINGET (
    echo [3/5] Instalando o ffmpeg...
    winget install --id Gyan.FFmpeg -e --silent --accept-package-agreements --accept-source-agreements
  ) else (
    set "AVISOS=1"
    echo [AVISO] Instale o ffmpeg manualmente: winget install Gyan.FFmpeg
  )
)

rem ---------------- 4/5: deno (ajuda o yt-dlp a resolver o player do YouTube) ----------------
where deno >nul 2>nul
if not errorlevel 1 (
  echo [4/5] deno ja instalado.
) else (
  if exist "%LOCALAPPDATA%\Microsoft\WinGet\Links\deno.exe" (
    echo [4/5] deno ja instalado via winget.
  ) else if defined WINGET (
    echo [4/5] Instalando o deno (opcional, melhora o download do YouTube)...
    winget install --id DenoLand.Deno -e --silent --accept-package-agreements --accept-source-agreements
  ) else (
    echo [AVISO] deno nao instalado - o yt-dlp funciona sem ele na maioria dos casos.
  )
)

rem ---------------- 5/5: abrir o app ----------------
echo [5/5] Abrindo o Clutch Studio...
echo.
if defined AVISOS (
  echo Instalacao concluida COM AVISOS - resolva os itens acima e rode
  echo este instalador de novo se algo nao funcionar.
) else (
  echo Instalacao concluida. O OpenCV, o yt-dlp e o Whisper local sao
  echo instalados pelo proprio app: botao "Instalar dependencias" no painel
  echo do canal (cria o venv-cortes em C:\Users\Public\GameClipStudio).
)
echo Depois: cole o cookies.txt do YouTube em C:\Users\Public\GameClipStudio
echo (manual do produto, secao 6) (a chave OpenAI e opcional: tudo roda local por padrao).
echo.
call "%~dp0Clutch Studio.bat"
pause
