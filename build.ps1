$ErrorActionPreference = 'Stop'
$vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
$vcvars = & $vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -find 'VC/Auxiliary/Build/vcvars64.bat'
if (-not $vcvars) {
    throw 'Visual Studio C++ Build Tools with x64 support are required.'
}

Push-Location $PSScriptRoot
try {
    New-Item -ItemType Directory -Path '.build' -Force | Out-Null
    $command = 'call "{0}" >nul && cl /nologo /std:c11 /O2 /W4 /WX /LD runtime.c /Fo:.build\runtime.obj /Fe:artifacts\thermoreply.dll /link /IMPLIB:.build\thermoreply.lib' -f $vcvars
    cmd.exe /d /c $command
    if ($LASTEXITCODE -ne 0) {
        throw "C build exited with code $LASTEXITCODE."
    }
} finally {
    Pop-Location
}
