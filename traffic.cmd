@echo off
rem Traffic DWH: project commands for Windows. Example: traffic.cmd status
chcp 65001 >nul
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0traffic.ps1" %*
