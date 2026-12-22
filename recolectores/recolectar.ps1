# Inventario Cooporativo - corre los recolectores habilitados y (opcional) importa en la app.
# Cada fuente corre en un proceso aparte: si una falla, las demás siguen y la app conserva el último archivo bueno.
#
# Uso:
#   .\recolectores\recolectar.ps1                     corre todas las fuentes habilitadas en recolectores.json
#   .\recolectores\recolectar.ps1 -Solo ad,checkmk    sólo esas fuentes
#   .\recolectores\recolectar.ps1 -Prueba             se conecta y cuenta, sin escribir en raw
#   .\recolectores\recolectar.ps1 -Importar           al terminar, importa raw en la app
#   .\recolectores\recolectar.ps1 -Secreto vcenter    guarda (cifrada en esta máquina) la credencial de una fuente
#
# Fuentes: ad, vcenter, sentinelone, patchmanager, checkmk, veeam
param([string[]] $Solo = @(), [switch] $Prueba, [switch] $Importar, [string] $Secreto = "")

. (Join-Path $PSScriptRoot "comun.ps1")

$Fuentes = [ordered]@{ ad = "ad.ps1"; vcenter = "vcenter.ps1"; sentinelone = "sentinelone.ps1"
                       patchmanager = "patchmanager.ps1"; checkmk = "checkmk.ps1"; veeam = "veeam.ps1" }

if ($Secreto) {
    $ayuda = @{ vcenter = "usuario de servicio de vCenter (ej. svc-inventario@vsphere.local) y su contraseña"
                sentinelone = "en usuario escribí 'token' y pegá el token de API del usuario de servicio"
                patchmanager = "usuario técnico de sólo lectura y su contraseña, o 'token' y la clave de API"
                checkmk = "usuario de automatización y su 'automation secret'" }
    if (-not $ayuda.ContainsKey($Secreto)) { throw "Credenciales posibles: $($ayuda.Keys -join ', ') (AD y Veeam no necesitan)" }
    Write-Host "Credencial '$Secreto': $($ayuda[$Secreto])" -ForegroundColor Cyan
    $u = Read-Host "Usuario"
    $v = Read-Host "Contraseña / token / secreto (no se muestra)" -AsSecureString
    $plano = [Runtime.InteropServices.Marshal]::PtrToStringBSTR([Runtime.InteropServices.Marshal]::SecureStringToBSTR($v))
    Save-Secreto $Secreto $u $plano
    Write-Host "Guardada cifrada en recolectores\secretos\$Secreto.json (sólo se puede leer en esta máquina)." -ForegroundColor Green
    exit 0
}

$cfg = Get-ConfigRecolectores
$habilitadas = @($Fuentes.Keys | Where-Object { $cfg.$_ -and $cfg.$_.habilitado -eq $true })
if ($Solo.Count) { $habilitadas = @($Solo | ForEach-Object { $_.ToLower() } | Where-Object { $Fuentes.Contains($_) }) }
if (-not $habilitadas.Count) { throw "No hay fuentes habilitadas (habilitado = true en recolectores.json) o -Solo no coincide con: $($Fuentes.Keys -join ', ')" }

$exe = (Get-Process -Id $PID).Path   # mismo PowerShell que está corriendo (5.1 o 7)
Write-Registro "----- Recolección: $($habilitadas -join ', ')$(if ($Prueba) { ' (prueba)' })"
$fallas = @()
foreach ($f in $habilitadas) {
    $argumentos = @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", (Join-Path $PSScriptRoot $Fuentes[$f]))
    if ($Prueba) { $argumentos += "-Prueba" }
    & $exe @argumentos
    if ($LASTEXITCODE -ne 0) { $fallas += $f }
}

if ($Importar -and -not $Prueba) {
    $py = "python"; if ($cfg.python) { $py = $cfg.python }
    Write-Registro "Importando en la app..."
    Push-Location (Join-Path $script:Raiz "APP")
    try { & $py "importar.py" | Select-Object -Last 3 | ForEach-Object { Write-Registro "      $_" } } finally { Pop-Location }
}

if ($fallas.Count) {
    Write-Registro "----- Terminó con errores en: $($fallas -join ', ') (esas fuentes conservan el archivo anterior)"
    exit 1
}
Write-Registro "----- Terminó bien"
