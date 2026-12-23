# Inventario Cooporativo - deja la aplicación corriendo como servicio en el servidor, con la cuenta de servicio (gMSA).
# Arranca sola al prender el servidor y se reinicia si se cae. Correr UNA vez como administrador:
#   .\servidor\instalar_servicio.ps1 -Cuenta 'VITAL\svc-inventario$'
param([Parameter(Mandatory)] [string] $Cuenta, [string] $Nombre = "Inventario Cooporativo - aplicacion")

$ErrorActionPreference = "Stop"
if (-not $Cuenta.EndsWith('$')) { throw "La cuenta de una gMSA termina en `$ (ej. VITAL\svc-inventario`$)" }
$adm = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $adm.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw "Abrí PowerShell como administrador." }
$raiz = Split-Path $PSScriptRoot -Parent
if (-not (Get-Command python -ErrorAction SilentlyContinue)) { throw "Python no está en el PATH del sistema: instalarlo 'para todos los usuarios'." }

# Primera instalación desde el paquete: config.json a partir del ejemplo (después se edita la sección servidor)
if (-not (Test-Path (Join-Path $raiz "config.json")) -and (Test-Path (Join-Path $raiz "config.ejemplo.json"))) {
    Copy-Item (Join-Path $raiz "config.ejemplo.json") (Join-Path $raiz "config.json")
    Write-Host "config.json creado desde el ejemplo." -ForegroundColor Yellow
}

# Paquetes de Python SIN Internet: vienen en la carpeta wheels del paquete (.\inventario.ps1 paquete <versión de Python>)
$wheels = Join-Path $raiz "wheels"
if (Test-Path $wheels) {
    & python -m pip install --no-index --find-links $wheels -r (Join-Path $raiz "APP\requirements-servidor.txt") | Out-Null
} else {
    & python -m pip install --upgrade -r (Join-Path $raiz "APP\requirements.txt") | Out-Null
}
if ($LASTEXITCODE -ne 0) { throw "No se pudieron instalar los paquetes de Python (¿la versión de Python coincide con la del paquete?)." }
# PowerCLI sin Internet, si vino en el paquete
$mod = Join-Path $raiz "modulos"
if (Test-Path $mod) {
    Get-ChildItem $mod -Directory | ForEach-Object { Copy-Item $_.FullName (Join-Path $env:ProgramFiles "WindowsPowerShell\Modules\$($_.Name)") -Recurse -Force }
    Write-Host "PowerCLI instalado desde el paquete."
}

# Permisos: la cuenta de servicio modifica la carpeta de la app (base, raw, registro) y nada más
& icacls $raiz /grant "${Cuenta}:(OI)(CI)M" | Out-Null

$accion = New-ScheduledTaskAction -Execute "cmd.exe" -Argument "/c `"$PSScriptRoot\iniciar_servidor.cmd`"" -WorkingDirectory $raiz
$disparo = New-ScheduledTaskTrigger -AtStartup
$principal = New-ScheduledTaskPrincipal -UserId $Cuenta -LogonType Password
$ajustes = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew -AllowStartIfOnBatteries
Register-ScheduledTask -TaskName $Nombre -Action $accion -Trigger $disparo -Principal $principal -Settings $ajustes -Force | Out-Null
Start-ScheduledTask -TaskName $Nombre
Start-Sleep 6
try {
    $r = Invoke-WebRequest "http://127.0.0.1:8001/ping" -UseBasicParsing -TimeoutSec 10
    Write-Host "Aplicación corriendo: $($r.Content)" -ForegroundColor Green
} catch {
    Write-Host "La aplicación no respondió todavía. Ver servidor\app.log" -ForegroundColor Yellow
}
Write-Host "Tarea '$Nombre': arranca con el servidor y se reinicia si se cae (cuenta $Cuenta)."
Write-Host "Para actualizar: copiar el paquete nuevo y correr  .\servidor\actualizar.ps1 -Paquete <ruta del zip>"
