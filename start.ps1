[CmdletBinding()]
param(
  [switch]$NoBrowser,
  [switch]$SkipBuild
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$backend = Join-Path $Root 'backend'
$frontend = Join-Path $Root 'frontend'
$python = Join-Path $backend '.venv\Scripts\python.exe'
$port = 8010
$baseUrl = "http://127.0.0.1:$port"

if (-not (Test-Path -LiteralPath $python)) {
  throw "找不到后端虚拟环境：$python。请先按 README 安装 backend/requirements.txt。"
}

$dist = Join-Path $frontend 'dist'
$nextDist = Join-Path $frontend 'dist.next'
$oldDist = Join-Path $frontend 'dist.prev'
$distIndex = Join-Path $dist 'index.html'

# 只有 dist 不存在，或源码比上次构建更新时才构建。桌面快捷方式正常启动通常直接复用最新 dist。
$needBuild = -not (Test-Path -LiteralPath $distIndex)
if (-not $SkipBuild -and -not $needBuild) {
  $builtAt = (Get-Item -LiteralPath $distIndex).LastWriteTimeUtc
  $watch = @(
    (Join-Path $frontend 'src'), (Join-Path $frontend 'public'),
    (Join-Path $frontend 'index.html'), (Join-Path $frontend 'package.json'),
    (Join-Path $frontend 'package-lock.json'), (Join-Path $frontend 'vite.config.ts'),
    (Join-Path $frontend 'tailwind.config.js'), (Join-Path $frontend 'tsconfig.json')
  )
  foreach ($item in $watch) {
    if (-not (Test-Path -LiteralPath $item)) { continue }
    $newest = Get-ChildItem -LiteralPath $item -Recurse -File -ErrorAction SilentlyContinue |
      Sort-Object LastWriteTimeUtc -Descending | Select-Object -First 1
    if ($newest -and $newest.LastWriteTimeUtc -gt $builtAt) { $needBuild = $true; break }
  }
}

if (-not $SkipBuild -and $needBuild) {
  if (-not (Get-Command npm.cmd -ErrorAction SilentlyContinue)) {
    if (-not (Test-Path -LiteralPath $distIndex)) {
      throw '找不到 npm，且 frontend/dist 尚未构建。请安装 Node.js 后运行 npm run build。'
    }
    Write-Warning '未找到 npm，跳过前端构建，直接使用已有 frontend/dist。'
  } else {
    Write-Host '[1/3] 正在构建前端生产版本…'
    # 先构建到临时目录，成功后再替换；即使中途关掉窗口，也不会删坏正在使用的 dist。
    foreach ($tmp in @($nextDist, $oldDist)) {
      if (Test-Path -LiteralPath $tmp) { Remove-Item -LiteralPath $tmp -Recurse -Force }
    }
    # esbuild 在系统 TEMP 下偶发权限问题，统一改用项目内可写的临时目录。
    $buildTemp = Join-Path $Root '.workbuddy\temp'
    New-Item -ItemType Directory -Force -Path $buildTemp | Out-Null
    $env:TEMP = $buildTemp
    $env:TMP = $buildTemp
    Push-Location -LiteralPath $frontend
    try {
      & npm.cmd run build -- --outDir dist.next --emptyOutDir
      $buildOk = ($LASTEXITCODE -eq 0) -and (Test-Path -LiteralPath (Join-Path $nextDist 'index.html'))
    } finally {
      Pop-Location
    }
    if ($buildOk) {
      if (Test-Path -LiteralPath $dist) {
        Rename-Item -LiteralPath $dist -NewName 'dist.prev'
        try {
          Rename-Item -LiteralPath $nextDist -NewName 'dist'
        } catch {
          Rename-Item -LiteralPath $oldDist -NewName 'dist'
          throw
        }
        Remove-Item -LiteralPath $oldDist -Recurse -Force -ErrorAction SilentlyContinue
      } else {
        Rename-Item -LiteralPath $nextDist -NewName 'dist'
      }
      Write-Host '前端构建完成。'
    } else {
      if (Test-Path -LiteralPath $nextDist) { Remove-Item -LiteralPath $nextDist -Recurse -Force -ErrorAction SilentlyContinue }
      if (-not (Test-Path -LiteralPath $distIndex)) { throw '前端构建失败，且没有可用的旧 dist。' }
      Write-Warning '前端构建失败，继续使用上一次正常的 dist。可查看上面的构建错误。'
    }
  }
} elseif (-not $SkipBuild) {
  Write-Host '[1/3] 前端构建已是最新，跳过构建。'
}

if (-not (Test-Path -LiteralPath $distIndex)) {
  throw 'frontend/dist/index.html 不存在，请先在 frontend 目录运行 npm run build。'
}

$listeners = @(Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue | Select-Object -ExpandProperty OwningProcess -Unique)
if ($listeners.Count -gt 0) {
  $healthy = $false
  try {
    $health = Invoke-RestMethod -Uri "$baseUrl/api/health" -TimeoutSec 2
    $healthy = $health.status -eq 'ok'
  } catch {}
  if ($healthy) {
    Write-Host "解析文件已在运行：$baseUrl（PID $($listeners -join ', ')）"
    if (-not $NoBrowser) { Start-Process $baseUrl }
    exit 0
  }
  throw "端口 $port 已被其它程序占用（PID $($listeners -join ', ')），未启动。请先关闭占用程序或运行 stop.ps1。"
}

$runDir = Join-Path $Root '.workbuddy\run'
$logDir = Join-Path $Root '.workbuddy\logs'
New-Item -ItemType Directory -Force -Path $runDir, $logDir | Out-Null
$outLog = Join-Path $logDir 'backend-8010.out.log'
$errLog = Join-Path $logDir 'backend-8010.err.log'

# 避免从开发终端继承的特殊环境变量干扰后台服务。
Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue
Remove-Item Env:NODE_OPTIONS -ErrorAction SilentlyContinue
$env:PYTHONUTF8 = '1'

Write-Host "[2/3] 正在启动单端口服务（API + 前端页面）…"
$proc = Start-Process -FilePath $python -ArgumentList '-m', 'uvicorn', 'app.main:app', '--host', '0.0.0.0', '--port', "$port" `
  -WorkingDirectory $backend -RedirectStandardOutput $outLog -RedirectStandardError $errLog -WindowStyle Hidden -PassThru
Set-Content -LiteralPath (Join-Path $runDir 'backend-8010.pid') -Value "$($proc.Id)" -Encoding ascii

$healthy = $false
for ($i = 0; $i -lt 80; $i++) {
  Start-Sleep -Milliseconds 250
  try {
    $health = Invoke-RestMethod -Uri "$baseUrl/api/health" -TimeoutSec 2
    if ($health.status -eq 'ok') { $healthy = $true; break }
  } catch {}
  if ($proc.HasExited) { break }
}
if (-not $healthy) {
  if (-not $proc.HasExited) { Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue }
  if (Test-Path -LiteralPath $errLog) { Get-Content -LiteralPath $errLog -Tail 30 -ErrorAction SilentlyContinue | Write-Host }
  throw '后端启动失败，未通过健康检查。日志：.workbuddy/logs/backend-8010.err.log'
}

Write-Host "[3/3] 启动成功"
Write-Host "  本机访问：$baseUrl"
$lan = @(Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
  Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' } |
  Select-Object -ExpandProperty IPAddress -Unique)
foreach ($ip in $lan) { Write-Host "  局域网访问：http://${ip}:$port" }
Write-Host "  日志目录：$logDir"
Write-Host "  停止服务：右键运行 stop.bat，或在 PowerShell 执行 .\stop.ps1"

if (-not $NoBrowser) { Start-Process $baseUrl }
