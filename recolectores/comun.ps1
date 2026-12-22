# Inventario Cooporativo - funciones comunes de los recolectores.
# Compatible con Windows PowerShell 5.1 y PowerShell 7.
# Nada de este archivo guarda datos ni credenciales: las credenciales viven cifradas en recolectores\secretos\
# (fuera de GitHub) y los datos van a la carpeta raw de la app.

$ErrorActionPreference = "Stop"
# Windows PowerShell 5.1 no usa TLS 1.2 por defecto: sin esto las API modernas rechazan la conexión.
# No se desactiva la validación de certificados: si un servidor usa un certificado interno, instalar la CA en el servidor.
try { [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12 } catch { }
$script:Base = $PSScriptRoot
$script:Raiz = Split-Path $PSScriptRoot -Parent

function Get-ConfigRecolectores {
    $ruta = Join-Path $script:Base "recolectores.json"
    if (-not (Test-Path $ruta)) {
        throw "Falta recolectores\recolectores.json. Copiá recolectores.ejemplo.json con ese nombre y completalo (ver docs\CONECTORES.md)."
    }
    $cfg = Get-Content $ruta -Raw -Encoding UTF8 | ConvertFrom-Json
    if (-not $cfg.carpeta_raw) { $cfg | Add-Member -NotePropertyName carpeta_raw -NotePropertyValue (Join-Path $script:Raiz "raw") -Force }
    return $cfg
}

# ---------- credenciales ----------
# Se cifran con DPAPI de la máquina (sólo descifrables en ESTA PC/servidor) y la carpeta secretos\ queda
# con permisos sólo para administradores y la cuenta de servicio. No viajan a GitHub (.gitignore).

function Get-CarpetaSecretos {
    $d = Join-Path $script:Base "secretos"
    if (-not (Test-Path $d)) { New-Item -ItemType Directory -Path $d | Out-Null }
    return $d
}

function Protect-Texto([string] $texto) {
    Add-Type -AssemblyName System.Security
    $bytes = [System.Text.Encoding]::UTF8.GetBytes($texto)
    $ent = [System.Text.Encoding]::UTF8.GetBytes("InventarioCooporativo")
    $c = [System.Security.Cryptography.ProtectedData]::Protect($bytes, $ent, [System.Security.Cryptography.DataProtectionScope]::LocalMachine)
    return [Convert]::ToBase64String($c)
}

function Unprotect-Texto([string] $b64) {
    Add-Type -AssemblyName System.Security
    $ent = [System.Text.Encoding]::UTF8.GetBytes("InventarioCooporativo")
    $c = [System.Security.Cryptography.ProtectedData]::Unprotect([Convert]::FromBase64String($b64), $ent, [System.Security.Cryptography.DataProtectionScope]::LocalMachine)
    return [System.Text.Encoding]::UTF8.GetString($c)
}

function Save-Secreto([string] $nombre, [string] $usuario, [string] $valor) {
    $archivo = Join-Path (Get-CarpetaSecretos) "$nombre.json"
    $obj = [ordered]@{ usuario = $usuario; valor = (Protect-Texto $valor); guardado = (Get-Date -Format "yyyy-MM-dd HH:mm") }
    ($obj | ConvertTo-Json) | Set-Content -Path $archivo -Encoding UTF8
}

function Get-Secreto([string] $nombre) {
    $archivo = Join-Path (Get-CarpetaSecretos) "$nombre.json"
    if (-not (Test-Path $archivo)) {
        throw "No hay credencial guardada para '$nombre'. Cargala con:  .\recolectores\recolectar.ps1 -Secreto $nombre"
    }
    $o = Get-Content $archivo -Raw -Encoding UTF8 | ConvertFrom-Json
    return [pscustomobject]@{ usuario = $o.usuario; valor = (Unprotect-Texto $o.valor); guardado = $o.guardado }
}

# ---------- salida ----------

function Write-CsvRaw {
    <# Escribe filas (objetos) en raw\<nombre> de forma segura: primero a un temporal y, si salió bien y no
       está vacío, reemplaza el archivo anterior. Así un error nunca deja un archivo a medias ni borra el bueno. #>
    param([Parameter(Mandatory)] [object[]] $Filas, [Parameter(Mandatory)] [string] $Nombre,
          [Parameter(Mandatory)] [string] $CarpetaRaw, [int] $Minimo = 1)
    if ($Filas.Count -lt $Minimo) { throw "Se obtuvieron $($Filas.Count) filas (mínimo esperado $Minimo): no se reemplaza el archivo anterior." }
    if (-not (Test-Path $CarpetaRaw)) { New-Item -ItemType Directory -Path $CarpetaRaw | Out-Null }
    $destino = Join-Path $CarpetaRaw $Nombre
    $tmp = "$destino.tmp"
    # PowerShell 5.1 necesita -NoTypeInformation; en 7 ya es el comportamiento normal (y el parámetro da advertencia)
    if ($PSVersionTable.PSVersion.Major -lt 6) { $csv = $Filas | ConvertTo-Csv -NoTypeInformation } else { $csv = $Filas | ConvertTo-Csv }
    [System.IO.File]::WriteAllLines($tmp, [string[]] $csv, (New-Object System.Text.UTF8Encoding($true)))
    Move-Item -Path $tmp -Destination $destino -Force
    return $destino
}

function Format-FechaLocal($valor) {
    <# Fecha ISO (UTC, como las devuelven las API) -> "dd/MM/yyyy HH:mm" en hora local, formato que la app lee. #>
    if (-not $valor) { return "" }
    try {
        $d = [DateTimeOffset]::Parse([string] $valor, [Globalization.CultureInfo]::InvariantCulture)
        return $d.ToLocalTime().ToString("dd/MM/yyyy HH:mm", [Globalization.CultureInfo]::InvariantCulture)
    } catch { return "" }
}

function Format-EpochMs($ms) {
    <# Milisegundos desde 1970 (ManageEngine) -> "dd/MM/yyyy HH:mm" local. #>
    if (-not $ms -or [string] $ms -notmatch '^\d{10,}$' -or [int64] $ms -le 0) { return "" }
    return [DateTimeOffset]::FromUnixTimeMilliseconds([int64] $ms).ToLocalTime().ToString("dd/MM/yyyy HH:mm", [Globalization.CultureInfo]::InvariantCulture)
}

# ---------- registro ----------

function Write-Registro([string] $texto) {
    $d = Join-Path $script:Base "registro"
    if (-not (Test-Path $d)) { New-Item -ItemType Directory -Path $d | Out-Null }
    $linea = "{0}  {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $texto
    Add-Content -Path (Join-Path $d ("recoleccion_{0}.log" -f (Get-Date -Format "yyyy-MM"))) -Value $linea -Encoding UTF8
    Write-Host $linea
}

function Invoke-ApiJson {
    <# GET con reintentos (3) para errores de red o 5xx/429. #>
    param([string] $Url, [hashtable] $Headers, [int] $Reintentos = 3)
    for ($i = 1; $i -le $Reintentos; $i++) {
        try {
            return Invoke-RestMethod -Uri $Url -Headers $Headers -Method Get -TimeoutSec 120
        } catch {
            $cod = $null
            if ($_.Exception.Response) { $cod = [int] $_.Exception.Response.StatusCode }
            if ($i -eq $Reintentos -or ($cod -and $cod -lt 500 -and $cod -ne 429)) { throw }
            Start-Sleep -Seconds (5 * $i)
        }
    }
}
