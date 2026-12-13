@echo off
cd /d "%~dp0"
set "PYBIN=C:\ProgramData\Miniconda3\pythonw.exe"
if not exist "%PYBIN%" set "PYBIN=pythonw"
start "" "%PYBIN%" "%~dp0adapters\antigravity\brain_bridge.py" --skin zipzippipe-gemini
