@echo off
rem Runs update_data.py with the project .venv. Output goes to update_log.txt.
cd /d "%~dp0.."
".venv\Scripts\python.exe" Database\update_data.py >> Database\update_log.txt 2>&1
