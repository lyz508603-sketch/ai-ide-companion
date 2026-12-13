@echo off
chcp 65001 >nul
rem 启动猫猫桌宠（2.5D 骨骼猫）。会依次寻找可用的 Python，找不到时打印三条解法。
cd /d "%~dp0"
set "PYW="
if defined AI_IDE_COMPANION_PYTHON if exist "%AI_IDE_COMPANION_PYTHON%" set "PYW=%AI_IDE_COMPANION_PYTHON%"
for %%C in (
  "%~dp0runtime\python\pythonw.exe"
  "%LOCALAPPDATA%\Programs\Python\Python313\pythonw.exe"
  "%LOCALAPPDATA%\Programs\Python\Python312\pythonw.exe"
  "%LOCALAPPDATA%\Programs\Python\Python311\pythonw.exe"
  "%LOCALAPPDATA%\Programs\Python\Python310\pythonw.exe"
  "C:\ProgramData\Miniconda3\pythonw.exe"
  "C:\ProgramData\Anaconda3\pythonw.exe"
) do if not defined PYW if exist %%C set "PYW=%%~C"
if not defined PYW for /f "delims=" %%I in ('where pythonw 2^>nul') do if not defined PYW set "PYW=%%I"
if not defined PYW for /f "delims=" %%I in ('where python 2^>nul') do if not defined PYW set "PYW=%%I"
if defined PYW start "" "%PYW%" "%~dp0adapters\antigravity\brain_bridge.py" --skin zipzippipe-gemini
if not defined PYW goto :nopython
goto :eof

:nopython
echo.
echo [AI-IDE-Companion] 没找到 Python，桌宠起不来。任选一种方式：
echo   1. 安装 Python 3.10 或更高版本，安装时勾选 "Add python.exe to PATH"
echo   2. 设置环境变量 AI_IDE_COMPANION_PYTHON 指向 pythonw.exe 的完整路径
echo   3. 把便携版 Python 解压到 runtime\python\ 目录
echo.
echo 装好后重新双击本文件即可。
pause
