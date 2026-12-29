$ErrorActionPreference = 'Continue'
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$port = 8010
$stopped = $false
$pidFile = Join-Path $Root '.workbuddy\run\backend-8010.pid'

function Stop-ProjectProcess([int]$TargetPid) {
  if ($TargetPid -le 0) { return $false }
  $info = Get-CimInstance Win32_Process -Filter "ProcessId=$TargetPid" -ErrorAction SilentlyContinue
  if ($null -eq $info) { return $false }
  $cmd = [string]$info.CommandLine
  if ($cmd -match 'uvicorn' -and $cmd -match 'app\.main:app' -and $cmd -match "8010") {
    Stop-Process -Id $TargetPid -Force -ErrorAction SilentlyContinue
    Write-Host "已停止解析文件后端（PID $TargetPid）"
    return $true
  }
  return $false
}

$listeners = @(Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue | Select-Object -ExpandProperty OwningProcess -Unique)
foreach ($ownerPid in $listeners) {
  if (Stop-ProjectProcess ([int]$ownerPid)) {
    $stopped = $true
  } else {
    Write-Warning "端口 $port 被非本项目进程占用（PID $ownerPid），未停止它。"
  }
}

if (Test-Path -LiteralPath $pidFile) {
  try {
    $pidValue = [int](Get-Content -LiteralPath $pidFile -ErrorAction Stop | Select-Object -First 1)
    if (Stop-ProjectProcess $pidValue) { $stopped = $true }
  } catch {}
  Remove-Item -LiteralPath $pidFile -Force -ErrorAction SilentlyContinue
}

if ($stopped) {
  for ($i = 0; $i -lt 20; $i++) {
    Start-Sleep -Milliseconds 200
    $left = @(Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue)
    if ($left.Count -eq 0) { break }
  }
  Write-Host '解析文件已停止。'
  exit 0
}

$remaining = @(Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue)
if ($remaining.Count -eq 0) {
  Write-Host '解析文件后端当前没有运行。'
  exit 0
}
exit 1
