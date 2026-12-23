# Inventario Cooporativo - actualiza la aplicación en el servidor a partir de un paquete .zip (sin Internet ni git).
# El paquete se arma en una PC con Internet:  .\inventario.ps1 paquete 3.12   (3.12 = versión de Python del servidor)
#
#   .\servidor\actualizar.ps1 -Paquete C:\temp\Inventario_0.30.0.zip
#
# Qué hace: detiene la app, guarda una copia de la versión actual (código + base) en versiones\, copia el código nuevo
# SIN tocar los datos (DATABASE, raw, config.json, recolectores.json, credenciales, registros), instala los paquetes de
# Python incluidos, arranca la app y verifica que responda. Si la versión nueva no arranca, vuelve sola a la anterior.
param([Parameter(Mandatory)] [string] $Paquete, [int] $CopiasAGuardar = 5)

$ErrorActionPreference = "Stop"
$adm = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $adm.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw "Abrí PowerShell como administrador." }
$Raiz = Split-Path $PSScriptRoot -Parent
$Tarea = "Inventario Cooporativo - aplicacion"
$Log = Join-Path $PSScriptRoot "actualizaciones.log"
function Log([string] $t, [string] $color = "Gray") {
    $l = "{0}  {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $t
    Add-Content -Path $Log -Value $l -Encoding UTF8; Write-Host $l -ForegroundColor $color
}
function Get-VersionDe([string] $carpeta) {
    $f = Join-Path $carpeta "APP\db.py"
    if (-not (Test-Path $f)) { return "?" }
    $m = Select-String -Path $f -Pattern 'VERSION = "([^"]+)"' | Select-Object -First 1
    if ($m) { return $m.Matches[0].Groups[1].Value } else { return "?" }
}
# Lo que es CÓDIGO (se reemplaza). Todo lo demás es dato y no se toca.
$Codigo = @("APP", "servidor", "recolectores", "docs", "tests", "inventario.ps1", "README.md",
            "iniciar_inventario.bat", "importar_datos.bat", "instalar_requisitos.bat", "diagnostico.bat")
# Dentro de carpetas de código, lo que es dato local:
$S = [IO.Path]::DirectorySeparatorChar
$Conservar = @("recolectores${S}secretos", "recolectores${S}registro", "recolectores${S}recolectores.json",
               "servidor${S}app.log", "servidor${S}actualizaciones.log")

function Copy-Codigo([string] $desde, [string] $hacia) {
    foreach ($it in $Codigo) {
        $o = Join-Path $desde $it
        if (-not (Test-Path $o)) { continue }
        $d = Join-Path $hacia $it
        if (Test-Path $o -PathType Leaf) { Copy-Item $o $d -Force; continue }
        # carpeta: se borra lo viejo menos lo que es dato local, y se copia lo nuevo
        if (Test-Path $d) {
            Get-ChildItem $d -Force | Where-Object {
                $rel = Join-Path $it $_.Name
                -not ($Conservar | Where-Object { $rel -eq $_ -or $rel.StartsWith($_ + $S) })
            } | Remove-Item -Recurse -Force
        } else { New-Item -ItemType Directory -Path $d | Out-Null }
        Get-ChildItem $o -Force | Where-Object {
            $rel = Join-Path $it $_.Name
            -not ($Conservar | Where-Object { $rel -eq $_ -or $rel.StartsWith($_ + $S) })   # nunca se copian datos locales
        } | ForEach-Object { Copy-Item $_.FullName (Join-Path $d $_.Name) -Recurse -Force }
    }
}
function Stop-App {
    if (Get-ScheduledTask -TaskName $Tarea -ErrorAction SilentlyContinue) { Stop-ScheduledTask -TaskName $Tarea }
    # cerrar el proceso de la app si quedó escuchando
    $c = Get-NetTCPConnection -LocalPort 8001 -State Listen -ErrorAction SilentlyContinue
    foreach ($x in @($c)) { if ($x) { Stop-Process -Id $x.OwningProcess -Force -ErrorAction SilentlyContinue } }
    Start-Sleep 2
}
function Start-AppYVerificar([string] $versionEsperada) {
    if (-not (Get-ScheduledTask -TaskName $Tarea -ErrorAction SilentlyContinue)) {
        Log "La tarea '$Tarea' no existe todavía: correr servidor\instalar_servicio.ps1" "Yellow"; return $true
    }
    Start-ScheduledTask -TaskName $Tarea
    for ($i = 0; $i -lt 20; $i++) {
        Start-Sleep 3
        try {
            $r = Invoke-RestMethod "http://127.0.0.1:8001/ping" -TimeoutSec 5
            if ($r.ok -and ($r.version -eq $versionEsperada)) { return $true }
        } catch { }
    }
    return $false
}
function Install-Dependencias([string] $carpeta) {
    $wh = Join-Path $carpeta "wheels"
    if (Test-Path $wh) {
        & python -m pip install --no-index --find-links $wh -r (Join-Path $Raiz "APP\requirements-servidor.txt") --quiet
        if ($LASTEXITCODE -ne 0) { throw "No se pudieron instalar los paquetes de Python del paquete (¿la versión de Python del servidor coincide con la del paquete?)." }
    }
    $mo = Join-Path $carpeta "modulos"
    if (Test-Path $mo) {
        $destMod = Join-Path $env:ProgramFiles "WindowsPowerShell\Modules"
        Get-ChildItem $mo -Directory | ForEach-Object { Copy-Item $_.FullName (Join-Path $destMod $_.Name) -Recurse -Force }
        Log "Módulos de PowerShell instalados (PowerCLI)."
    }
}

# ---------- 1) abrir y revisar el paquete ----------
if (-not (Test-Path $Paquete)) { throw "No existe el paquete $Paquete" }
$tmp = Join-Path $env:TEMP ("inv_act_" + [guid]::NewGuid().ToString("N"))
Expand-Archive -Path $Paquete -DestinationPath $tmp
try {
    if (-not (Test-Path (Join-Path $tmp "APP\main.py"))) { throw "El archivo no es un paquete de Inventario Cooporativo (falta APP\main.py)." }
    $nueva = Get-VersionDe $tmp
    $actual = Get-VersionDe $Raiz
    $pyPaq = (Get-Content (Join-Path $tmp "PAQUETE.txt") -ErrorAction SilentlyContinue | Where-Object { $_ -like "python=*" }) -replace "python=", ""
    $pyServ = (& python -c "import sys;print(f'{sys.version_info[0]}.{sys.version_info[1]}')").Trim()
    if ($pyPaq -and $pyServ -and $pyPaq -ne $pyServ) {
        throw "El paquete se armó para Python $pyPaq y el servidor tiene Python $pyServ. Armarlo de nuevo con:  .\inventario.ps1 paquete $pyServ"
    }
    Log "Actualización: $actual -> $nueva (paquete $(Split-Path $Paquete -Leaf))" "Cyan"

    # ---------- 2) copia de seguridad de la versión actual ----------
    Stop-App
    $copia = Join-Path $Raiz ("versiones\" + $actual + "_" + (Get-Date -Format "yyyyMMdd-HHmm"))
    New-Item -ItemType Directory -Force -Path $copia | Out-Null
    Copy-Codigo $Raiz $copia
    if (Test-Path (Join-Path $Raiz "DATABASE")) { Copy-Item (Join-Path $Raiz "DATABASE") (Join-Path $copia "DATABASE") -Recurse -Force }
    if (Test-Path (Join-Path $Raiz "config.json")) { Copy-Item (Join-Path $Raiz "config.json") $copia -Force }
    Log "Copia de la versión $actual en $copia"

    # ---------- 3) código nuevo (los datos no se tocan) ----------
    Copy-Codigo $tmp $Raiz
    Copy-Item (Join-Path $tmp "config.ejemplo.json") (Join-Path $Raiz "config.ejemplo.json") -Force -ErrorAction SilentlyContinue
    if (-not (Test-Path (Join-Path $Raiz "config.json"))) {
        Copy-Item (Join-Path $tmp "config.ejemplo.json") (Join-Path $Raiz "config.json"); Log "config.json creado desde el ejemplo (revisar la sección servidor)." "Yellow"
    }
    Install-Dependencias $tmp

    # ---------- 4) arrancar y verificar; si falla, volver atrás ----------
    if (Start-AppYVerificar $nueva) {
        Log "Listo: la aplicación responde con la versión $nueva." "Green"
    } else {
        Log "La versión $nueva no respondió: se vuelve a $actual." "Red"
        Stop-App
        Copy-Codigo $copia $Raiz
        if (Start-AppYVerificar $actual) { Log "Se volvió a la versión $actual. Revisar servidor\app.log." "Yellow" }
        else { Log "Tampoco respondió la versión ${actual}: revisar servidor\app.log." "Red" }
        exit 1
    }

    # ---------- 5) conservar sólo las últimas copias ----------
    Get-ChildItem (Join-Path $Raiz "versiones") -Directory | Sort-Object CreationTime -Descending |
        Select-Object -Skip $CopiasAGuardar | Remove-Item -Recurse -Force
} finally {
    Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue
}
