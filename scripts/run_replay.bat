@echo off
title OBD Live Simulation

cd /d "%~dp0.."

echo ==========================================
echo         OBD LIVE SIMULATION
echo ==========================================
echo.

if not exist ".venv\Scripts\python.exe" (
    echo ERROR: Virtual environment not found.
    pause
    exit /b 1
)

if not exist "results\v1_1_A0-A6\window_features_and_scores.csv" (
    echo ERROR: Updated A0-A6 dataset not found.
    pause
    exit /b 1
)

echo Using updated A0-A6 dataset...
echo.

".venv\Scripts\python.exe" src\replay_simulation_live.py --input ".\results\v1_1_A0-A6\window_features_and_scores.csv" --interval 1 --loop

echo.
echo Simulation stopped.
pause