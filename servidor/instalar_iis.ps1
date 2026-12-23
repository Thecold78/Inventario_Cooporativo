# Inventario Cooporativo - publica la aplicación en IIS con HTTPS y autenticación de Windows.
# Correr UNA vez como administrador, después de instalar_servicio.ps1:
#   .\servidor\instalar_iis.ps1 -Nombre inventario.vital.com.ar -Certificado <huella>
# IIS deja llegar a cualquier usuario autenticado del dominio; la app decide el perfil (Configuración → Accesos)
# o lo rechaza. Opcional, como segunda barrera: -Grupos 'VITAL\Sistemas' (sólo esos grupos llegan a la app).
#
# Antes (una vez, descargar de Microsoft e instalar):  URL Rewrite 2.1  y  Application Request Routing 3.0
param([Parameter(Mandatory)] [string] $Nombre,          # nombre DNS del sitio
      [Parameter(Mandatory)] [string] $Certificado,     # huella (thumbprint) del certificado en LocalMachine\My
      [string[]] $Grupos = @(),                         # opcional: restringir en IIS a estos grupos de AD
      [string] $Carpeta = "C:\inetpub\inventario", [string] $Sitio = "Inventario Cooporativo")

$ErrorActionPreference = "Stop"
$adm = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $adm.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw "Abrí PowerShell como administrador." }

# 1) Roles de IIS: servidor web, autenticación de Windows y autorización por URL
Install-WindowsFeature Web-Server, Web-Windows-Auth, Web-Url-Auth, Web-Mgmt-Console | Out-Null
Import-Module WebAdministration
if (-not (Get-WebGlobalModule -Name "RewriteModule" -ErrorAction SilentlyContinue)) { throw "Falta URL Rewrite 2.1: instalarlo y volver a correr." }
if (-not (Get-WebGlobalModule -Name "ApplicationRequestRouting" -ErrorAction SilentlyContinue)) { throw "Falta Application Request Routing 3.0: instalarlo y volver a correr." }
if (-not (Test-Path "Cert:\LocalMachine\My\$Certificado")) { throw "No está el certificado $Certificado en Equipo local > Personal." }

# 2) ARR como proxy (a nivel servidor) con tiempo de espera largo (la importación puede tardar)
Set-WebConfigurationProperty -PSPath "MACHINE/WEBROOT/APPHOST" -Filter "system.webServer/proxy" -Name "enabled" -Value $true
Set-WebConfigurationProperty -PSPath "MACHINE/WEBROOT/APPHOST" -Filter "system.webServer/proxy" -Name "timeout" -Value "00:10:00"
Set-WebConfigurationProperty -PSPath "MACHINE/WEBROOT/APPHOST" -Filter "system.webServer/proxy" -Name "preserveHostHeader" -Value $true

# 3) Variable que lleva el usuario a la app (hay que permitirla a nivel servidor)
$permitidas = Get-WebConfigurationProperty -PSPath "MACHINE/WEBROOT/APPHOST" -Filter "system.webServer/rewrite/allowedServerVariables" -Name "."
if (-not ($permitidas.Collection | Where-Object { $_.name -eq "HTTP_X_INVENTARIO_USUARIO" })) {
    Add-WebConfigurationProperty -PSPath "MACHINE/WEBROOT/APPHOST" -Filter "system.webServer/rewrite/allowedServerVariables" -Name "." -Value @{ name = "HTTP_X_INVENTARIO_USUARIO" }
}

# 4) Sitio: carpeta con el web.config (sin la app adentro: la app sigue en su carpeta) y enlace https
if (-not (Test-Path $Carpeta)) { New-Item -ItemType Directory -Path $Carpeta | Out-Null }
$quien = 'users="*"'   # con el acceso anónimo apagado, "*" = cualquier usuario autenticado de Windows
if ($Grupos.Count) { $quien = 'roles="' + ($Grupos -join ",") + '"' }
(Get-Content (Join-Path $PSScriptRoot "web.config") -Raw).Replace("__QUIEN__", $quien) |
    Set-Content (Join-Path $Carpeta "web.config") -Encoding UTF8
if (Get-Website -Name $Sitio -ErrorAction SilentlyContinue) { Remove-Website -Name $Sitio }
New-Website -Name $Sitio -PhysicalPath $Carpeta -Port 443 -Ssl -HostHeader $Nombre -Force | Out-Null
$enlace = Get-WebBinding -Name $Sitio -Protocol https
$enlace.AddSslCertificate($Certificado, "My")
# Opcional: http -> https
New-WebBinding -Name $Sitio -Protocol http -Port 80 -HostHeader $Nombre -ErrorAction SilentlyContinue

# 5) Autenticación: sólo Windows (sin acceso anónimo)
Set-WebConfigurationProperty -PSPath "MACHINE/WEBROOT/APPHOST" -Location $Sitio -Filter "system.webServer/security/authentication/anonymousAuthentication" -Name "enabled" -Value $false
Set-WebConfigurationProperty -PSPath "MACHINE/WEBROOT/APPHOST" -Location $Sitio -Filter "system.webServer/security/authentication/windowsAuthentication" -Name "enabled" -Value $true
Set-WebConfigurationProperty -PSPath "MACHINE/WEBROOT/APPHOST" -Location $Sitio -Filter "system.webServer/security/access" -Name "sslFlags" -Value "Ssl"

$txt = "cualquier usuario del dominio (la app decide el perfil)"; if ($Grupos.Count) { $txt = "grupos: $($Grupos -join ', ')" }
Write-Host "Listo: https://$Nombre  (sólo Windows; $txt)" -ForegroundColor Green
Write-Host "Primer ingreso: un miembro de los administradores de respaldo (config.json) carga los accesos en Configuración → Accesos."
Write-Host "Probar desde la PC de un miembro de cada grupo. Si pide usuario y contraseña, agregar el sitio a 'Intranet local' por GPO."
