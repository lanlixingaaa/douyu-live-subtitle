@echo off
setlocal
cd /d "%~dp0"
if not defined DY_HOME set "DY_HOME=F:\Workbench\opencode\douyu-live-subtitle\runtime"
if not exist "%DY_HOME%" mkdir "%DY_HOME%" || goto fail
set "TMP=%DY_HOME%"
set "TEMP=%DY_HOME%"
set "PIP_DISABLE_PIP_VERSION_CHECK=1"
set "PIP_NO_CACHE_DIR=1"
set "PYTHONDONTWRITEBYTECODE=1"
set "HF_HOME=%DY_HOME%\hf"
set "HF_HUB_OFFLINE=1"
set "CUDA_CACHE_PATH=%DY_HOME%\cache"
set "PY=%DY_HOME%\env\Scripts\python.exe"
set "DEVICE="
if not exist "%PY%" py -3.12 -m venv "%DY_HOME%\env" || goto fail
if exist "%DY_HOME%\installed-v2" goto run
"%PY%" -m pip install -r requirements.txt || goto fail
"%PY%" -m pip check || goto fail
if /i "%DY_CPU%"=="1" goto run
if not exist "%DY_HOME%\gpu\nvidia\cublas\bin\cublas64_12.dll" "%PY%" -m pip install --no-deps --target "%DY_HOME%\gpu" nvidia-cublas-cu12==12.6.4.1 || goto fallback
if not exist "%DY_HOME%\dnn\nvidia\cudnn\bin\cudnn64_9.dll" "%PY%" -m pip install --no-deps --target "%DY_HOME%\dnn" nvidia-cudnn-cu12==9.5.1.17 || goto fallback
echo ok>"%DY_HOME%\installed-v2"
goto run
:fallback
echo GPU package unavailable. Using CPU for this session.
set "DY_CPU=1"
:run
"%PY%" prepare.py || goto fail
if /i "%DY_CPU%"=="1" set "DEVICE=--cpu"
"%PY%" -u control.py %DEVICE% %*
if errorlevel 1 goto fail
exit /b 0
:fail
echo Check Python 3.12 x64, network, disk space and port. See README.md.
pause
exit /b 1
