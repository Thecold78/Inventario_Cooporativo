# Inventario Cooporativo - registra la tarea programada de recolección con la cuenta de servicio (gMSA).
# Correr UNA vez, como administrador, en el servidor donde va a funcionar (después de que infra cree la gMSA
# y la instale en este servidor con Install-ADServiceAccount). Ver docs\CONECTORES.md, paso "Servidor y cuenta".
#
#   .\recolectores\instalar_tarea.ps1 -Cuenta 'VITAL\svc-inventario$' -Hora 06:30
param([Parameter(Mandatory)] [string] $Cuenta, [string] $Hora = "06:30", [string] $Nombre = "Inventario Cooporativo - recoleccion")

$ErrorActionPreference = "Stop"
if (-not $Cuenta.EndsWith('$')) { throw "La cuenta de una gMSA termina en `$ (ej. VITAL\svc-inventario`$)" }
$principal0 = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $principal0.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw "Abrí PowerShell como administrador." }

$script = Join-Path $PSScriptRoot "recolectar.ps1"
$accion = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$script`" -Importar" -WorkingDirectory (Split-Path $PSScriptRoot -Parent)
$disparo = New-ScheduledTaskTrigger -Daily -At $Hora
# LogonType Password con una gMSA: Windows obtiene la contraseña de AD (nadie la escribe ni la conoce)
$principal = New-ScheduledTaskPrincipal -UserId $Cuenta -LogonType Password
$ajustes = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 2) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $Nombre -Action $accion -Trigger $disparo -Principal $principal -Settings $ajustes -Force | Out-Null
Write-Host "Tarea '$Nombre' registrada: todos los días a las $Hora con $Cuenta." -ForegroundColor Green

# Permisos: la cuenta de servicio escribe en raw\ y DATABASE\ y en el registro; sólo ella y los administradores leen secretos\
$raiz = Split-Path $PSScriptRoot -Parent
foreach ($d in (Join-Path $raiz "raw"), (Join-Path $raiz "DATABASE"), (Join-Path $PSScriptRoot "registro")) {
    if (-not (Test-Path $d)) { New-Item -ItemType Directory -Path $d | Out-Null }
    & icacls $d /grant "${Cuenta}:(OI)(CI)M" | Out-Null
}
$sec = Join-Path $PSScriptRoot "secretos"
if (-not (Test-Path $sec)) { New-Item -ItemType Directory -Path $sec | Out-Null }
& icacls $sec /inheritance:r /grant:r "*S-1-5-32-544:(OI)(CI)F" "*S-1-5-18:(OI)(CI)F" "${Cuenta}:(OI)(CI)R" | Out-Null
Write-Host "Permisos: $Cuenta puede escribir raw\, DATABASE\ y registro\; secretos\ sólo administradores, SYSTEM y $Cuenta (lectura)."
Write-Host "Probala ahora con:  Start-ScheduledTask -TaskName '$Nombre'   y mirá recolectores\registro\"
