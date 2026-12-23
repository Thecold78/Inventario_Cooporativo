# Inventario Cooporativo - instalación completa en el servidor, SIN Internet, desde el paquete completo
# (.\inventario.ps1 paquete). Se ejecuta con INSTALAR.cmd (como administrador) desde la carpeta del paquete descomprimido.
#
# Instala en orden: Python, roles de IIS y módulo de AD, URL Rewrite, ARR, PowerCLI, la aplicación, el servicio (gMSA),
# el sitio de IIS (HTTPS + Windows) y la tarea diaria de recolección. Lo que ya está instalado se saltea.
# Se puede volver a correr sin problema. Pregunta lo que falte; también acepta parámetros:
#   .\servidor\instalar.ps1 -Destino D:\Inventario_cooporativo -Cuenta 'VITAL\svc-inventario$' -Nombre inventario.vital.com.ar -Certificado <huella>
param([string] $Destino = "", [string] $Cuenta = "", [string] $Nombre = "", [string] $Certificado = "", [switch] $SinIIS)

$ErrorActionPreference = "Stop"
$Paq = Split-Path $PSScriptRoot -Parent          # carpeta del paquete descomprimido
$Inst = Join-Path $Paq "instaladores"
$LogF = Join-Path $env:TEMP ("inventario_instalacion_" + (Get-Date -Format "yyyyMMdd-HHmm") + ".log")
function Paso([string] $t) { Write-Host ""; Write-Host "== $t" -ForegroundColor Cyan; Add-Content $LogF "== $t" }
function Info([string] $t, [string] $c = "Gray") { Write-Host "   $t" -ForegroundColor $c; Add-Content $LogF "   $t" }
function Preguntar([string] $texto, [string] $defecto) {
    $r = Read-Host "$texto [$defecto]"
    if ([string]::IsNullOrWhiteSpace($r)) { return $defecto } else { return $r.Trim() }
}

# ---------- 0) controles previos ----------
$adm = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $adm.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw "Ejecutá INSTALAR.cmd con clic derecho -> Ejecutar como administrador." }
if (-not (Test-Path (Join-Path $Paq "APP\main.py")) -or -not (Test-Path $Inst)) {
    throw "Esta carpeta no es un paquete COMPLETO de Inventario Cooporativo (falta APP o instaladores). Armarlo con:  .\inventario.ps1 paquete"
}
$info = @{}; Get-Content (Join-Path $Paq "PAQUETE.txt") | ForEach-Object { if ($_ -match '^(\w+)=(.*)$') { $info[$matches[1]] = $matches[2] } }
Write-Host "Inventario Cooporativo $($info.version) - instalación del servidor" -ForegroundColor Green
if (-not (Get-Command Install-WindowsFeature -ErrorAction SilentlyContinue)) { throw "Este instalador es para Windows Server (no encuentra Install-WindowsFeature)." }
if (-not (Get-CimInstance Win32_ComputerSystem).PartOfDomain) { throw "El servidor no está unido al dominio: la cuenta de servicio (gMSA) y el acceso con Windows lo necesitan." }

if (-not $Destino) { $Destino = Preguntar "Carpeta de la aplicación" "D:\Inventario_cooporativo" }
if (-not $Cuenta) { $Cuenta = Preguntar "Cuenta de servicio (gMSA)" ("{0}\svc-inventario$" -f $env:USERDOMAIN) }
if (-not $Cuenta.EndsWith('$')) { throw "La cuenta de una gMSA termina en `$ (ej. VITAL\svc-inventario`$)" }
if (-not $SinIIS) {
    if (-not $Nombre) { $Nombre = Preguntar "Nombre del sitio (DNS)" "inventario.$((Get-CimInstance Win32_ComputerSystem).Domain)" }
    if (-not $Certificado) {
        $certs = @(Get-ChildItem Cert:\LocalMachine\My | Where-Object { $_.HasPrivateKey -and $_.NotAfter -gt (Get-Date) })
        Write-Host "Certificados del equipo:"; $i = 0
        foreach ($c in $certs) { $i++; Write-Host ("  {0}) {1}  (vence {2:dd/MM/yyyy})  {3}" -f $i, $c.Subject, $c.NotAfter, $c.Thumbprint) }
        if (-not $certs.Count) { Write-Host "  (ninguno) - se instala todo menos el sitio https; después correr servidor\instalar_iis.ps1" -ForegroundColor Yellow; $SinIIS = $true }
        else {
            $n = Preguntar "Número del certificado para $Nombre" "1"
            $Certificado = $certs[[int] $n - 1].Thumbprint
        }
    }
}
Add-Content $LogF "Destino=$Destino Cuenta=$Cuenta Nombre=$Nombre Certificado=$Certificado"

# ---------- 1) Python ----------
Paso "Python $($info.python_instalador)"
function Get-PyVer { try { (& python -c "import sys;print(f'{sys.version_info[0]}.{sys.version_info[1]}')" 2>$null) } catch { $null } }
if ((Get-PyVer) -eq $info.python) { Info "Ya instalado (Python $($info.python))." }
else {
    $exe = Get-ChildItem $Inst -Filter "python-*-amd64.exe" | Select-Object -First 1
    Info "Instalando $($exe.Name) para todos los usuarios..."
    $p = Start-Process $exe.FullName -ArgumentList "/quiet InstallAllUsers=1 PrependPath=1 Include_test=0 Include_launcher=1" -Wait -PassThru
    if ($p.ExitCode -ne 0) { throw "La instalación de Python terminó con código $($p.ExitCode)." }
    $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")
    if ((Get-PyVer) -ne $info.python) { throw "Python $($info.python) no quedó disponible en el PATH. Cerrar esta ventana y volver a ejecutar INSTALAR.cmd." }
    Info "Python instalado." "Green"
}

# ---------- 2) roles de Windows ----------
Paso "Roles de Windows: IIS (con autenticación de Windows) y módulo de AD para PowerShell"
$r = Install-WindowsFeature Web-Server, Web-Windows-Auth, Web-Url-Auth, Web-Mgmt-Console, RSAT-AD-PowerShell
Info ("Listo" + $(if ($r.RestartNeeded -eq "Yes") { " (Windows pide reiniciar al terminar)" } else { "" }) + ".") "Green"

# ---------- 3) URL Rewrite y ARR ----------
Import-Module WebAdministration
foreach ($m in @(@{ mod = "RewriteModule"; msi = "rewrite_amd64_en-US.msi"; nom = "URL Rewrite 2.1" },
                 @{ mod = "ApplicationRequestRouting"; msi = "requestRouter_amd64.msi"; nom = "Application Request Routing 3.0" })) {
    Paso $m.nom
    if (Get-WebGlobalModule -Name $m.mod -ErrorAction SilentlyContinue) { Info "Ya instalado."; continue }
    $p = Start-Process msiexec.exe -ArgumentList "/i `"$(Join-Path $Inst $m.msi)`" /qn /norestart /l*v `"$env:TEMP\$($m.msi).log`"" -Wait -PassThru
    if ($p.ExitCode -notin 0, 3010) { throw "$($m.nom) terminó con código $($p.ExitCode) (ver $env:TEMP\$($m.msi).log)." }
    Info "Instalado." "Green"
}

# ---------- 4) PowerCLI ----------
Paso "VMware PowerCLI (para el recolector de vCenter)"
$mods = Join-Path $Paq "modulos"
if (Test-Path $mods) {
    $dm = Join-Path $env:ProgramFiles "WindowsPowerShell\Modules"
    Get-ChildItem $mods -Directory | ForEach-Object { Copy-Item $_.FullName (Join-Path $dm $_.Name) -Recurse -Force }
    Info "Instalado en $dm." "Green"
} else { Info "No viene en el paquete (se puede agregar después)." "Yellow" }

# ---------- 5) la aplicación ----------
Paso "Aplicación en $Destino"
if (Test-Path (Join-Path $Destino "APP\main.py")) {
    Info "Ya hay una instalación en ${Destino}: se conserva (para cambiar de versión usar servidor\actualizar.ps1)." "Yellow"
} else {
    New-Item -ItemType Directory -Force -Path $Destino | Out-Null
    Get-ChildItem $Paq -Force | Where-Object { $_.Name -notin @("instaladores", "modulos", "INSTALAR.cmd") } |
        ForEach-Object { Copy-Item $_.FullName (Join-Path $Destino $_.Name) -Recurse -Force }
    Info "Copiada." "Green"
}
foreach ($par in @(@("config.ejemplo.json", "config.json"), @("recolectores\recolectores.ejemplo.json", "recolectores\recolectores.json"))) {
    $o = Join-Path $Destino $par[0]; $d = Join-Path $Destino $par[1]
    if ((Test-Path $o) -and -not (Test-Path $d)) {
        Copy-Item $o $d
        if ($par[1] -like "recolectores*") {   # la carpeta raw de este servidor
            $j = Get-Content $d -Raw -Encoding UTF8 | ConvertFrom-Json; $j.carpeta_raw = (Join-Path $Destino "raw")
            ($j | ConvertTo-Json -Depth 5) | Set-Content $d -Encoding UTF8
        }
        Info "$($par[1]) creado (revisarlo)." "Yellow"
    }
}

# ---------- 6) cuenta de servicio ----------
Paso "Cuenta de servicio $Cuenta"
$gmsa = ($Cuenta -split '\\')[-1].TrimEnd('$')
Import-Module ActiveDirectory
if (-not (Test-ADServiceAccount -Identity $gmsa -ErrorAction SilentlyContinue)) {
    try { Install-ADServiceAccount -Identity $gmsa } catch { }
}
if (-not (Test-ADServiceAccount -Identity $gmsa -ErrorAction SilentlyContinue)) {
    throw "La gMSA $gmsa no se puede usar en este servidor. Infraestructura debe crearla autorizando a este equipo ($env:COMPUTERNAME$) - ver docs\SERVIDOR.md. Después volver a ejecutar INSTALAR.cmd."
}
Info "Lista para usar." "Green"

# ---------- 7) servicio, IIS y recolección ----------
Paso "Aplicación como servicio"
& (Join-Path $Destino "servidor\instalar_servicio.ps1") -Cuenta $Cuenta
if (-not $SinIIS) {
    Paso "Sitio https://$Nombre en IIS"
    & (Join-Path $Destino "servidor\instalar_iis.ps1") -Nombre $Nombre -Certificado $Certificado
}
Paso "Tarea diaria de recolección (06:30)"
& (Join-Path $Destino "recolectores\instalar_tarea.ps1") -Cuenta $Cuenta -Hora "06:30"

Copy-Item $LogF (Join-Path $Destino "servidor\") -Force
Write-Host ""
Write-Host "Instalación terminada." -ForegroundColor Green
Write-Host "Próximos pasos (docs\SERVIDOR.md):"
Write-Host "  1. Revisar $Destino\config.json  (servidor -> administradores_respaldo; inicial: Seguridad_IT_GR)."
Write-Host "  2. Entrar a https://$Nombre con un usuario de Seguridad_IT_GR y cargar los accesos (Configuración -> Accesos)."
Write-Host "  3. Recolectores: completar $Destino\recolectores\recolectores.json, cargar credenciales (.\inventario.ps1 secreto <fuente>)"
Write-Host "     y probar de a una (.\inventario.ps1 recolectar prueba). Ver docs\CONECTORES.md."
Write-Host "Registro de esta instalación: $LogF"
