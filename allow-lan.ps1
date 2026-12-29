$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$venvCfg = Join-Path $Root 'backend\.venv\pyvenv.cfg'

# 找出虚拟环境实际使用的 Python。Windows 防火墙的「阻止」规则可能挂在这个真实 exe 上，
# 仅新增 8010 放行规则会被显式阻止规则覆盖，所以先只停用它的 TCP 入站阻止规则。
$pythonExe = $null
if (Test-Path -LiteralPath $venvCfg) {
  $line = Get-Content -LiteralPath $venvCfg | Where-Object { $_ -match '^\s*executable\s*=' } | Select-Object -First 1
  if ($line) { $pythonExe = ($line -split '=', 2)[1].Trim().Trim('"') }
}
if ($pythonExe -and (Test-Path -LiteralPath $pythonExe)) {
  $exeKey = $pythonExe.ToLowerInvariant()
  $disabled = 0
  foreach ($rule in @(Get-NetFirewallRule -Direction Inbound -Action Block -Enabled True -ErrorAction SilentlyContinue)) {
    $app = $rule | Get-NetFirewallApplicationFilter -ErrorAction SilentlyContinue
    $port = $rule | Get-NetFirewallPortFilter -ErrorAction SilentlyContinue
    if ($app -and $app.Program -and $port -and "$($port.Protocol)" -eq 'TCP') {
      if ($app.Program.Trim().Trim('"').ToLowerInvariant() -eq $exeKey) {
        Disable-NetFirewallRule -Name $rule.Name
        $disabled += 1
      }
    }
  }
  if ($disabled -gt 0) { Write-Host "已停用 $disabled 条针对本项目 Python 的旧 TCP 阻止规则。" }
} else {
  Write-Warning '没有读到 venv 的 Python 路径，将直接添加 8010 端口放行规则。'
}

$ruleName = 'Jiexi Files 8010 TCP-In'
Get-NetFirewallRule -DisplayName $ruleName -ErrorAction SilentlyContinue | Remove-NetFirewallRule
New-NetFirewallRule -Name 'JiexiFiles-8010-TCP-In' -DisplayName $ruleName `
  -Description '允许同一局域网访问解析文件 8010 单端口服务' `
  -Direction Inbound -Action Allow -Protocol TCP -LocalPort 8010 -Profile Any -Enabled True | Out-Null

Write-Host '已放行 TCP 8010。手机和电脑需连接同一 Wi-Fi；如果路由器开启了设备隔离，还需要改用手机热点。'
