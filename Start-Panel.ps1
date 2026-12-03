param([int]$Port = 8765, [string]$Address = '', [switch]$NoBrowser)
$ErrorActionPreference = 'Stop'
$taskRoot = $PSScriptRoot
$taskPanelUrl = "http://127.0.0.1:$Port"
try {
    $taskExistingPanel = Invoke-RestMethod "$taskPanelUrl/api/session" -TimeoutSec 2
    if ($taskExistingPanel.application -eq 'ThermoReply') {
        Write-Host "ThermoReply is already running: $taskPanelUrl"
        if (-not $NoBrowser) { Start-Process $taskPanelUrl }
        return
    }
} catch { }
$taskPythonCandidates = @(
    (Join-Path $taskRoot '.venv-ble\Scripts\python.exe'),
    (Join-Path (Split-Path $taskRoot -Parent) 'ThermoReply-Private\environment\.device-venv\Scripts\python.exe')
)
$taskPython = $taskPythonCandidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
if (-not $taskPython) { $taskPython = (Get-Command python -ErrorAction Stop).Source }
& $taskPython -c 'import bleak' 2>$null
if ($LASTEXITCODE -ne 0) { throw 'Install requirements-ble.txt in your Python environment first. See docs/Web-Panel.md.' }
$taskPrivateState = Join-Path (Split-Path $taskRoot -Parent) 'ThermoReply-Private\devices\panel-state'
if (Test-Path -LiteralPath $taskPrivateState -PathType Container) {
    $taskSettingsFile = Join-Path $taskPrivateState 'panel-settings.json'
} else {
    $taskSettingsFile = Join-Path $taskRoot '.private\panel-settings.json'
}
$taskArguments = @((Join-Path $taskRoot 'web_server.py'), '--port', "$Port", '--settings-file', $taskSettingsFile)
if (-not $NoBrowser) { $taskArguments += '--open-browser' }
if ($Address) { $taskArguments += @('--address', $Address) }
& $taskPython @taskArguments
