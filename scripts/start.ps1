<#
在后台启动小窝：关掉终端或 Claude 应用后它照样运行。
输出写到 <数据目录>\logs\nookling-<时间>.stdout.log / .stderr.log，只留最近 10 次。

    .\scripts\start.ps1 -DataDir D:\nookling-data            # 指定数据目录（不填就是 $env:NOOKLING_HOME，再没有就是 ~\.nookling）
    .\scripts\start.ps1 -DataDir D:\nookling-data -Restart   # 已经在运行就先停掉再启动
    .\scripts\start.ps1 -DataDir D:\nookling-data -WaitForOwner   # 开机自启用：等主人打开网页或说话，家里才开始活动

只认用这个数据目录启动的小窝：同一台电脑上别的（比如旧项目的 bot）不会被当成它。
#>
param(
    [string]$DataDir = $env:NOOKLING_HOME,
    [int]$Port = 0,
    [switch]$Restart,
    [switch]$WaitForOwner
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
if ($WaitForOwner -and $DataDir) {  # right after logging in, the drive the data is on may not be there yet
    $drive = Split-Path -Qualifier $DataDir -ErrorAction SilentlyContinue
    for ($i = 0; $drive -and -not (Test-Path "$drive\") -and $i -lt 60; $i++) { Start-Sleep -Seconds 2 }
}
$python = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { throw "找不到 $python，先在项目目录运行一次 uv sync" }
if (-not $DataDir) { $DataDir = Join-Path $HOME '.nookling' }
New-Item -ItemType Directory -Force $DataDir | Out-Null
$DataDir = (Resolve-Path $DataDir).Path

$running = & (Join-Path $PSScriptRoot 'stop.ps1') -DataDir $DataDir -List
if ($running) {
    if (-not $Restart) {
        Write-Host "小窝已经在运行（进程 $($running -join ', ')）。要重启就加 -Restart。"
        exit 1
    }
    & (Join-Path $PSScriptRoot 'stop.ps1') -DataDir $DataDir
}

$logs = Join-Path $DataDir 'logs'
New-Item -ItemType Directory -Force $logs | Out-Null
Get-ChildItem $logs -Filter 'nookling-*.log' | Sort-Object LastWriteTime -Descending |
    Select-Object -Skip 20 | Remove-Item -Force
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$out = Join-Path $logs "nookling-$stamp.stdout.log"
$err = Join-Path $logs "nookling-$stamp.stderr.log"

$argv = @('-X', 'utf8', '-u', '-m', 'nookling', '--no-browser', '--data-dir', "`"$DataDir`"")
if ($Port) { $argv += @('--port', $Port) }
if ($WaitForOwner) { $argv += '--wait-for-owner' }
$p = Start-Process -FilePath $python -ArgumentList $argv -WorkingDirectory $root -WindowStyle Hidden `
    -RedirectStandardOutput $out -RedirectStandardError $err -PassThru
Start-Sleep -Seconds 4
if ($p.HasExited) {
    Write-Host "小窝没能启动，看看 $err"
    Get-Content $err -Tail 20
    exit 1
}
Write-Host "小窝已在后台运行（进程 $($p.Id)），数据在 $DataDir。日志：$err"
Write-Host "打开：http://127.0.0.1:$(if ($Port) { $Port } else { 8790 })"
Write-Host "停止：.\scripts\stop.ps1 -DataDir `"$DataDir`""
