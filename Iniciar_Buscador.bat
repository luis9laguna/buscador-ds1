@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Buscador Inmobiliario Chile
echo Iniciando Buscador Inmobiliario Chile...
".venv\Scripts\python.exe" main.py
pause
