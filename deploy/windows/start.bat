@echo off
rem StaffGate 起動（Windows）
rem このファイルの2つ上のフォルダ（manage.py がある場所）で起動します
cd /d "%~dp0..\.."
if exist .venv\Scripts\python.exe (set PY=.venv\Scripts\python.exe) else (set PY=python)
rem 院内 LAN の他の PC から使わない場合は --host 127.0.0.1 にしてください
%PY% manage.py run --host 0.0.0.0 --port 8080
pause
