@echo off
chcp 65001 >nul
setlocal

net session >nul 2>&1
if errorlevel 1 (
  echo 需要管理员权限来添加 Windows 防火墙规则，正在请求提升...
  powershell.exe -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
  exit /b
)

echo 正在配置 Windows 防火墙：放行 TCP 8010...
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0allow-lan.ps1"
echo.
pause
