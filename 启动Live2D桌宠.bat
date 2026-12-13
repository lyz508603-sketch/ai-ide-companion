@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYW=C:\ProgramData\Miniconda3\pythonw.exe
if not exist "%PYW%" set PYW=pythonw.exe
start "" "%PYW%" "%~dp0adapters\antigravity\brain_bridge.py" --skin live2d-mao
