<#
登录 Windows 时自动在后台启动小窝：在「启动」文件夹放一个快捷方式，运行 start.ps1。
任务管理器的「启动应用」里也能看到和关掉它。
家门是关着的：不调用任何模型，等你打开网页或说话，她们才开始活动（door.py）。

    .\scripts\install-autostart.ps1 -DataDir D:\nookling-data    # 设置
    .\scripts\install-autostart.ps1 -Remove                      # 不再自动启动
#>
param(
    [string]$DataDir = '',
    [switch]$Remove
)
$ErrorActionPreference = 'Stop'
$link = Join-Path ([Environment]::GetFolderPath('Startup')) 'Nookling 小窝.lnk'
if ($Remove) {
    if (Test-Path $link) { Remove-Item $link -Force; Write-Host '已取消开机自动启动。' }
    else { Write-Host '本来就没有设置开机自动启动。' }
    return
}
if (-not $DataDir) { throw '要说数据目录：-DataDir D:\nookling-data' }
$start = Join-Path $PSScriptRoot 'start.ps1'
$arguments = "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$start`" -DataDir `"$DataDir`" -WaitForOwner"
$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($link)
$shortcut.TargetPath = (Get-Command powershell.exe).Source
$shortcut.Arguments = $arguments
$shortcut.WorkingDirectory = Split-Path -Parent $PSScriptRoot
$shortcut.WindowStyle = 7  # minimized
$shortcut.Description = '后台启动小窝（Nookling）'
$shortcut.Save()
Write-Host '已设置：登录 Windows 时自动在后台启动小窝，等你打开网页才开始活动。'
Write-Host '取消：.\scripts\install-autostart.ps1 -Remove'
