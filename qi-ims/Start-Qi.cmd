@echo off
rem Inventory Management System powered by Qi - one-click start on Windows.
rem Builds the dashboard if frontend\dist is missing, starts the server on 127.0.0.1:8800 and opens the browser.
setlocal
cd /d "%~dp0"
set "QI_URL=http://127.0.0.1:8800"

where python >nul 2>nul
if errorlevel 1 (
  echo Python was not found. Install Python 3.12 and run: python -m pip install -r backend\requirements.txt
  pause
  exit /b 1
)

if not exist "frontend\dist\index.html" (
  echo Building the dashboard ^(first start only^)...
  where npm >nul 2>nul
  if errorlevel 1 (
    echo Node.js ^(npm^) was not found and frontend\dist is missing. Install Node.js 20+ or copy a built dist folder.
    pause
    exit /b 1
  )
  pushd frontend
  if not exist "node_modules" call npm install
  call npm run build
  if errorlevel 1 (
    popd
    echo The dashboard build failed. See the messages above.
    pause
    exit /b 1
  )
  popd
)

echo Starting Qi on %QI_URL% ...
start "" cmd /c "timeout /t 4 >nul && start "" %QI_URL%"
python -m uvicorn qi.main:app --app-dir backend --host 127.0.0.1 --port 8800
echo.
echo Qi stopped.
pause
