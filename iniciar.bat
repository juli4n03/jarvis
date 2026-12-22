@echo off
chcp 65001 >nul
title Jarvis
cd /d "%~dp0"
set PYTHONUTF8=1
app\.venv\Scripts\python.exe app\servidor.py
if errorlevel 1 pause
