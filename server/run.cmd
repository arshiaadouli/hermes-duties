@echo off
rem Restart the backend on port 8002: see run.ps1. Arguments pass through, e.g. run.cmd -Port 8003
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0run.ps1" %*
