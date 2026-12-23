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

# Requisitos de Python (una vez, para todos los usuarios)
& python -m pip install --upgrade -r (Join-Path $raiz "APP\requirements.txt") | Out-Null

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
    $r = Invoke-WebRequest "http://127.0.0.1:8001/ping" -UseBasicParsing -TimeoutSec 10 -Headers @{ "X-Inventario-Usuario" = "prueba-local" }
    Write-Host "Aplicación corriendo: $($r.Content)" -ForegroundColor Green
} catch {
    Write-Host "La aplicación no respondió todavía. Ver servidor\app.log" -ForegroundColor Yellow
}
Write-Host "Tarea '$Nombre': arranca con el servidor y se reinicia si se cae (cuenta $Cuenta)."
Write-Host "Para actualizar:  .\inventario.ps1 actualizar   y luego   Stop-ScheduledTask '$Nombre'; Start-ScheduledTask '$Nombre'"
