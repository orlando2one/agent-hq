@echo off
cd /d "%~dp0"
start "" /min pythonw hq_server.py --open
