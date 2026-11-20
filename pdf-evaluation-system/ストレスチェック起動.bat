@echo off
rem ============================================================
rem  ストレスチェック集計システム（Windows）  ダブルクリックで起動
rem  初回だけ、必要な部品（ライブラリ）を自動で準備します。
rem  部品は %LOCALAPPDATA%\StressCheck に入るので、フォルダを移動しても使えます。
rem ============================================================
cd /d "%~dp0"
set "VENV=%LOCALAPPDATA%\StressCheck\venv"
set "CHECK=import tkinter, cv2, numpy, PIL, pypdfium2, pypdf, reportlab, openpyxl"

if exist "%VENV%\Scripts\pythonw.exe" (
  "%VENV%\Scripts\python.exe" -c "%CHECK%" >nul 2>nul && goto run
)

echo.
echo  初回の準備をしています（数分かかります）。この画面は閉じないでください。
echo.
set "PY="
py -3.13 -c "import tkinter" >nul 2>nul && set "PY=py -3.13"
if not defined PY py -3.12 -c "import tkinter" >nul 2>nul && set "PY=py -3.12"
if not defined PY python -c "import sys, tkinter; sys.exit(0 if (3, 12) <= sys.version_info[:2] <= (3, 13) else 1)" >nul 2>nul && set "PY=python"
if not defined PY (
  echo  【エラー】Python 3.12 または 3.13 が見つかりません。
  echo  python.org から「Windows installer 64-bit」をダウンロードしてインストールしてください。
  echo  インストール画面では「Add python.exe to PATH」にチェックを入れてください。
  echo.
  start "" "https://www.python.org/downloads/windows/"
  pause
  exit /b 1
)
echo  使用する Python: %PY%
if exist "%VENV%" rmdir /s /q "%VENV%"
%PY% -m venv "%VENV%" || goto fail
if exist "%~dp0wheels" (
  "%VENV%\Scripts\python.exe" -m pip install --disable-pip-version-check --no-index --find-links "%~dp0wheels" -r requirements.txt || goto fail
) else (
  echo  インターネットから部品を取り込んでいます...
  "%VENV%\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt || goto fail
)
"%VENV%\Scripts\python.exe" -c "%CHECK%" || goto fail
echo.
echo  準備ができました。画面を開きます。

:run
start "" "%VENV%\Scripts\pythonw.exe" -m pdfeval.gui
exit /b 0

:fail
echo.
echo  【エラー】準備に失敗しました。インターネット接続を確認して、もう一度ダブルクリックしてください。
echo  直らない場合は、この画面の内容を担当者に送ってください。
pause
exit /b 1
