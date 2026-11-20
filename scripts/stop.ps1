<#
停止用这个数据目录启动的小窝（不管是 start.ps1 在后台启动的，还是在终端里启动的）。
别的数据目录的小窝、旧项目的 bot 都不会被停掉。

    .\scripts\stop.ps1 -DataDir D:\nookling-data          # 停止
    .\scripts\stop.ps1 -DataDir D:\nookling-data -List    # 只列出在运行的进程号
#>
param(
    [string]$DataDir = $env:NOOKLING_HOME,
    [switch]$List
)
$ErrorActionPreference = 'Stop'
if (-not $DataDir) { $DataDir = Join-Path $HOME '.nookling' }
if (Test-Path $DataDir) { $DataDir = (Resolve-Path $DataDir).Path }
$wanted = '--data-dir\s+"?' + [regex]::Escape($DataDir.TrimEnd('\')) + '\\?"?(\s|$)'
$procs = @(Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
    Where-Object { $_.CommandLine -match '-m nookling(\s|$)' -and $_.CommandLine -match $wanted })
if ($List) { return $procs.ProcessId }
if (-not $procs) {
    Write-Host "用 $DataDir 的小窝没有在运行。"
    return
}
# The launcher and the process it started: stopping one can end the other first, which is fine.
foreach ($proc in $procs) { Stop-Process -Id $proc.ProcessId -Force -ErrorAction SilentlyContinue }
Start-Sleep -Milliseconds 300
$left = @(Get-Process -Id $procs.ProcessId -ErrorAction SilentlyContinue)
if ($left) { throw "停不掉进程 $($left.Id -join ', ')" }
Write-Host "已停止小窝（进程 $($procs.ProcessId -join ', ')）。"
