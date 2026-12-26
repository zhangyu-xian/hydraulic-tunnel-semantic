@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  py -3.12 -c "import sys" >nul 2>&1
  if errorlevel 1 (
    python -c "import sys; sys.exit(0 if sys.version_info[:2] >= (3,12) and sys.maxsize > 2**32 else 1)"
    if errorlevel 1 goto fail
    python -m venv .venv
  ) else (
    py -3.12 -m venv .venv
  )
  if errorlevel 1 goto fail
)
if not exist ".venv\hy-tunnel-080-ready" (
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt
  if errorlevel 1 goto fail
  echo ok > ".venv\hy-tunnel-080-ready"
)
if not exist "frontend\dist\index.html" (
  where npm >nul 2>&1
  if errorlevel 1 (
    echo Node.js 22.12+ or 24 is required to build the frontend.
    goto fail
  )
  pushd frontend
  if not exist "node_modules" npm ci
  if errorlevel 1 (popd & goto fail)
  npm run build
  if errorlevel 1 (popd & goto fail)
  popd
)
".venv\Scripts\python.exe" run.py
if errorlevel 1 goto fail
exit /b 0
:fail
echo Please check the error above. Use Python 3.12 (64-bit) and Node.js 22.12+ or 24.
pause
exit /b 1
