# Inventario Cooporativo - vuelve el servidor a una versión anterior guardada por actualizar.ps1 (sin Internet).
#   .\servidor\volver_version.ps1                         lista las versiones guardadas
#   .\servidor\volver_version.ps1 -Copia 0.29.0_20261223-1430            vuelve el código (los datos actuales se conservan)
#   .\servidor\volver_version.ps1 -Copia 0.29.0_20261223-1430 -ConBase   también vuelve la base a como estaba en esa copia
param([string] $Copia = "", [switch] $ConBase)

$ErrorActionPreference = "Stop"
$Raiz = Split-Path $PSScriptRoot -Parent
$dir = Join-Path $Raiz "versiones"
if (-not $Copia) {
    Write-Host "Versiones guardadas (la más nueva primero):"
    Get-ChildItem $dir -Directory -ErrorAction SilentlyContinue | Sort-Object CreationTime -Descending | ForEach-Object { Write-Host "  $($_.Name)" }
    exit 0
}
$origen = Join-Path $dir $Copia
if (-not (Test-Path (Join-Path $origen "APP\main.py"))) { throw "No existe la copia $Copia en versiones\" }
$adm = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $adm.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw "Abrí PowerShell como administrador." }

# Reutiliza el actualizador: arma un paquete temporal con esa copia y lo instala (guarda también la versión actual)
$tmp = Join-Path $env:TEMP ("inv_volver_" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $tmp | Out-Null
Get-ChildItem $origen -Force | Where-Object { $_.Name -notin @("DATABASE", "config.json") } | ForEach-Object { Copy-Item $_.FullName $tmp -Recurse -Force }
$zip = "$tmp.zip"
Compress-Archive -Path (Join-Path $tmp "*") -DestinationPath $zip
try {
    if ($ConBase -and (Test-Path (Join-Path $origen "DATABASE"))) {
        $t = "Inventario Cooporativo - aplicacion"
        if (Get-ScheduledTask -TaskName $t -ErrorAction SilentlyContinue) { Stop-ScheduledTask -TaskName $t; Start-Sleep 3 }
        $hoy = Join-Path $dir ("base_antes_de_volver_" + (Get-Date -Format "yyyyMMdd-HHmm"))
        Copy-Item (Join-Path $Raiz "DATABASE") $hoy -Recurse -Force
        Remove-Item (Join-Path $Raiz "DATABASE") -Recurse -Force
        Copy-Item (Join-Path $origen "DATABASE") (Join-Path $Raiz "DATABASE") -Recurse -Force
        Write-Host "Base restaurada desde $Copia (la actual quedó en $hoy)." -ForegroundColor Yellow
    }
    & (Join-Path $PSScriptRoot "actualizar.ps1") -Paquete $zip
} finally {
    Remove-Item $tmp, $zip -Recurse -Force -ErrorAction SilentlyContinue
}
