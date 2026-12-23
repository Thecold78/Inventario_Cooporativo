# Pruebas de los recolectores con datos FICTICIOS (no se conecta a nada).
# Genera los CSV en una carpeta temporal; tests/test_recolectores.py verifica que la app los reconozca.
#   pwsh -File tests/test_recolectores.ps1 <carpeta_salida>
param([Parameter(Mandatory)] [string] $Salida)
$ErrorActionPreference = "Stop"
$R = Join-Path (Split-Path $PSScriptRoot -Parent) "recolectores"
$ok = 0
function Check($cond, $msg) { if (-not $cond) { throw "FALLA: $msg" }; $script:ok++ }

# 1) todos los scripts parsean sin errores de sintaxis
foreach ($f in @(Get-ChildItem $R -Filter *.ps1) + @(Get-ChildItem (Join-Path (Split-Path $R -Parent) "servidor") -Filter *.ps1)) {
    $errs = $null
    [System.Management.Automation.Language.Parser]::ParseFile($f.FullName, [ref] $null, [ref] $errs) | Out-Null
    Check ($errs.Count -eq 0) "sintaxis de $($f.Name): $($errs | ForEach-Object Message)"
}
New-Item -ItemType Directory -Force -Path $Salida | Out-Null

# 2) AD
. (Join-Path $R "ad.ps1")
$ad = @(
    [pscustomobject]@{ Name = "PCDEMO01-U"; Description = "Caja 1"; OperatingSystem = "Windows 11 Pro"; OperatingSystemVersion = "10.0 (26100)"
                       LastLogonDate = [datetime] "2026-12-18 12:01:40"; Enabled = $true; DistinguishedName = "CN=PCDEMO01-U,OU=PC_Demo,DC=demo,DC=local" },
    [pscustomobject]@{ Name = "SRVDEMO\,X"; Description = ""; OperatingSystem = "Windows Server 2019 Standard"; OperatingSystemVersion = "10.0 (17763)"
                       LastLogonDate = $null; Enabled = $false; DistinguishedName = "CN=SRVDEMO\,X,OU=VMware,OU=Servers,DC=demo,DC=local" }
)
$fa = @(ConvertTo-FilasAD $ad)
Check ($fa[0].LastLogonDate -eq "18/12/2026 12:01") "AD: fecha con formato fijo dd/MM/yyyy HH:mm"
Check ($fa[1].OU -eq "OU=VMware,OU=Servers,DC=demo,DC=local") "AD: OU sin el CN (con coma escapada)"
Check ($fa[1].LastLogonDate -eq "") "AD: sin fecha queda vacía"
Write-CsvRaw -Filas $fa -Nombre "Active_Directory.csv" -CarpetaRaw $Salida | Out-Null

# 3) vCenter
. (Join-Path $R "vcenter.ps1")
$nombres = @{ "HostSystem-h1" = @{ nombre = "esx01.demo"; padre = "ClusterComputeResource-c1"; tipo = "HostSystem" }
              "ClusterComputeResource-c1" = @{ nombre = "CL-DEMO"; padre = "Folder-hf"; tipo = "ClusterComputeResource" }
              "Folder-vf" = @{ nombre = "Servidores"; padre = "Datacenter-d1"; tipo = "Folder" }
              "Datacenter-d1" = @{ nombre = "DC-DEMO"; padre = "Folder-root"; tipo = "Datacenter" } }
$vm = [pscustomobject]@{ Name = "SRVDEMO01"; Parent = "Folder-vf"
    Runtime = [pscustomobject]@{ PowerState = "poweredOn"; Host = "HostSystem-h1"; BootTime = [datetime] "2026-12-01 08:00:00" }
    Config = [pscustomobject]@{ Template = $false; Uuid = "4201ce6b-0000-1111-2222-333344445555"; GuestFullName = "Microsoft Windows Server 2019 (64-bit)"
                                Annotation = "demo"; CreateDate = [datetime] "2024-01-01"; ManagedBy = $null }
    Guest = [pscustomobject]@{ HostName = "srvdemo01.demo.local"; IpAddress = "10.10.0.5"; GuestFullName = "Microsoft Windows Server 2019 (64-bit)" }
    GuestHeartbeatStatus = "green"; CustomValue = @([pscustomobject]@{ Key = 101; Value = "Producción" }) }
$plantilla = [pscustomobject]@{ Name = "TPL-W2019"; Parent = "Folder-vf"; Runtime = [pscustomobject]@{ PowerState = "poweredOff"; Host = "HostSystem-h1" }
    Config = [pscustomobject]@{ Template = $true; Uuid = "4201aaaa-0000-1111-2222-333344445555"; GuestFullName = "x"; ManagedBy = $null }
    Guest = [pscustomobject]@{}; CustomValue = @() }
$fv = @(ConvertTo-FilasVCenter @($vm, $plantilla) $nombres @{ 101 = "Ambiente" })
Check ($fv[0].Cluster -eq "CL-DEMO" -and $fv[0].Host -eq "esx01.demo" -and $fv[0].Datacenter -eq "DC-DEMO" -and $fv[0].Folder -eq "Servidores") "vCenter: host, cluster, datacenter y carpeta"
Check ($fv[0].Ambiente -eq "Producción" -and $fv[0].Powerstate -eq "poweredOn" -and $fv[1].Template -eq "True") "vCenter: atributo, encendido y plantilla"
Write-CsvRaw -Filas $fv -Nombre "Vcenter.csv" -CarpetaRaw $Salida | Out-Null

# 4) SentinelOne
. (Join-Path $R "sentinelone.ps1")
$s1 = '{"data":[{"computerName":"PCDEMO01-U","uuid":"aa11","lastActiveDate":"2026-12-21T15:42:07.123456Z","serialNumber":"PCDEMO01","osName":"Windows 11 Pro","osType":"windows",
  "machineType":"laptop","domain":"DEMO","siteName":"Default","groupName":"Estaciones","modelName":"HP","lastIpToMgmt":"10.10.0.10","networkStatus":"connected",
  "isUninstalled":false,"isDecommissioned":false,"lastLoggedInUserName":"DEMO\\usuario","agentVersion":"24.1","isUpToDate":true,"isActive":true,"scanStatus":"finished","userActionsNeeded":[]},
 {"computerName":"PCDEMO02-F","uuid":"bb22","lastActiveDate":null,"serialNumber":"PCDEMO02","osName":"Windows 10 Pro","networkStatus":"disconnected","isUninstalled":true,
  "isDecommissioned":true,"networkInterfaces":[{"inet":["10.10.0.11"]}],"userActionsNeeded":["reboot_needed"]}],"pagination":{"nextCursor":null,"totalItems":2}}' | ConvertFrom-Json
$fs = @(ConvertTo-FilasS1 $s1.data)
Check ($fs[0]."Last Active" -match '^\d\d/\d\d/2026 \d\d:\d\d$' -and $fs[0]."Last Logged In User" -eq "DEMO\usuario") "S1: fecha local y último usuario"
Check ($fs[1]."Is Uninstalled" -eq "Yes" -and $fs[1]."Last Reported IP" -eq "10.10.0.11" -and $fs[1]."Decommissioned at" -ne "") "S1: desinstalado, IP de la interfaz y dado de baja"
Write-CsvRaw -Filas $fs -Nombre "SentinelOne.csv" -CarpetaRaw $Salida | Out-Null

# 5) Patch Manager
. (Join-Path $R "patchmanager.ps1")
$pm = '{"message_response":{"computers":[{"resource_name":"PCDEMO01-U","installation_status":22,"agent_last_contact_time":1797868000000,"domain_netbios_name":"DEMO",
  "os_name":"Windows 11 Professional Edition (x64)","ip_address":"10.10.0.10","agent_version":"11.3","branch_office_name":"Local Office"},
 {"name":"PCDEMO03-U","installation_status":29,"last_contact_time":"--","os_name":"Windows 10"}],"total":2}}' | ConvertFrom-Json
$fp = @(ConvertTo-FilasPatch $pm.message_response.computers)
Check ($fp[0]."Estado del agente" -eq "Instalado satisfactoriamente" -and $fp[0]."Hora del último contacto" -match '/2026 ') "Patch: estado instalado y fecha"
Check ($fp[1]."Nombre del equipo" -eq "PCDEMO03-U" -and $fp[1]."Estado del agente" -eq "Error de instalación" -and $fp[1]."Hora del último contacto" -eq "") "Patch: nombre alternativo, error y sin fecha"
Write-CsvRaw -Filas $fp -Nombre "PatchManager.csv" -CarpetaRaw $Salida | Out-Null

# 6) Checkmk
. (Join-Path $R "checkmk.ps1")
$ck = "`"host_state`";`"host`";`"sitealias`";`"num_services_ok`"`n`"UP`";`"srvdemo01.demo.local`";`"Central`";`"12`"`n`"DOWN`";`"swdemo01`";`"Central`";`"0`"`n"
Check ((Test-CsvCheckmk $ck) -eq 2) "Checkmk: cuenta filas con host y host_state"
$malo = $false; try { Test-CsvCheckmk "`"nombre`";`"estado`"`n`"x`";`"y`"" | Out-Null } catch { $malo = $true }
Check $malo "Checkmk: rechaza una vista sin host/host_state"
[System.IO.File]::WriteAllText((Join-Path $Salida "nagios.csv"), $ck, (New-Object System.Text.UTF8Encoding($true)))

# 7) Veeam: toma el más nuevo de cada reporte, ignora Microsoft 365
. (Join-Path $R "veeam.ps1")
$vd = Join-Path $Salida "_veeam"; New-Item -ItemType Directory -Force -Path (Join-Path $vd "reporting-task-for-ssrs-report-Protected VMs123") | Out-Null
$a1 = Join-Path $vd "reporting-task-for-ssrs-report-Protected VMs123\Protected VMs.xlsx"; "x" | Set-Content $a1
$a2 = Join-Path $vd "Protected VMs_viejo.xlsx"; "x" | Set-Content $a2; (Get-Item $a2).LastWriteTime = (Get-Date).AddDays(-3)
$a3 = Join-Path $vd "Job History.xlsx"; "x" | Set-Content $a3
$a4 = Join-Path $vd "Job History Microsoft 365.xlsx"; "x" | Set-Content $a4; (Get-Item $a4).LastWriteTime = (Get-Date).AddMinutes(5)
$h = @(Get-ReportesVeeam $vd)
Check (($h | Where-Object destino -eq "Protected_VMs.xlsx").archivo.FullName -eq $a1) "Veeam: el más nuevo de Protected VMs (en subcarpeta)"
Check (($h | Where-Object destino -eq "Job_History.xlsx").archivo.FullName -eq $a3) "Veeam: Job History sin el de Microsoft 365"
Remove-Item $vd -Recurse -Force

# 8) Write-CsvRaw no reemplaza con una bajada vacía
$prev = Get-Content (Join-Path $Salida "Active_Directory.csv") -Raw
$fallo = $false; try { Write-CsvRaw -Filas @([pscustomobject]@{ Name = "x" }) -Nombre "Active_Directory.csv" -CarpetaRaw $Salida -Minimo 5 | Out-Null } catch { $fallo = $true }
Check ($fallo -and (Get-Content (Join-Path $Salida "Active_Directory.csv") -Raw) -eq $prev) "una bajada con menos filas que el mínimo no pisa la anterior"

# 9) Actualizador del servidor: reemplaza el código y NUNCA toca los datos locales
$ast = [System.Management.Automation.Language.Parser]::ParseFile((Join-Path (Split-Path $R -Parent) "servidor\actualizar.ps1"), [ref] $null, [ref] $null)
foreach ($n in $ast.EndBlock.Statements) {
    $txt = $n.Extent.Text
    if ($txt -match '^\$(Codigo|S|Conservar)\s*=' -or $txt -match '^function Copy-Codigo') { Invoke-Expression $txt }
}
$base = Join-Path $Salida "_act"; $inst = Join-Path $base "inst"; $paq = Join-Path $base "paq"
function Escribir($ruta, $txt) { New-Item -ItemType Directory -Force -Path (Split-Path $ruta -Parent) | Out-Null; Set-Content -Path $ruta -Value $txt }
Escribir (Join-Path $inst "APP/main.py") "viejo"; Escribir (Join-Path $inst "APP/sobrante.py") "borrar"
Escribir (Join-Path $inst "recolectores/ad.ps1") "viejo"; Escribir (Join-Path $inst "recolectores/secretos/s1.json") "CREDENCIAL ACTUAL"
Escribir (Join-Path $inst "recolectores/recolectores.json") "CONFIG ACTUAL"; Escribir (Join-Path $inst "recolectores/registro/r.log") "REGISTRO"
Escribir (Join-Path $inst "DATABASE/inventario.db") "BASE"; Escribir (Join-Path $inst "raw/a.csv") "RAW"; Escribir (Join-Path $inst "config.json") "CONFIG SERVIDOR"
Escribir (Join-Path $inst "servidor/app.log") "LOG"
Escribir (Join-Path $paq "APP/main.py") "nuevo"; Escribir (Join-Path $paq "recolectores/ad.ps1") "nuevo"
Escribir (Join-Path $paq "recolectores/secretos/s1.json") "CREDENCIAL VIEJA"; Escribir (Join-Path $paq "servidor/app.log") "LOG VIEJO"
Escribir (Join-Path $paq "servidor/actualizar.ps1") "nuevo"; Escribir (Join-Path $paq "config.json") "NO DEBE COPIARSE"
Copy-Codigo $paq $inst
$lee = { param($r) (Get-Content (Join-Path $inst $r) -Raw).Trim() }
Check ((& $lee "APP/main.py") -eq "nuevo" -and -not (Test-Path (Join-Path $inst "APP/sobrante.py")) -and (& $lee "recolectores/ad.ps1") -eq "nuevo" -and (& $lee "servidor/actualizar.ps1") -eq "nuevo") "actualizador: reemplaza el código y borra lo que ya no existe"
Check ((& $lee "recolectores/secretos/s1.json") -eq "CREDENCIAL ACTUAL" -and (& $lee "recolectores/recolectores.json") -eq "CONFIG ACTUAL" -and (& $lee "recolectores/registro/r.log") -eq "REGISTRO" -and (& $lee "servidor/app.log") -eq "LOG") "actualizador: conserva credenciales, configuración de recolectores y registros"
Check ((& $lee "DATABASE/inventario.db") -eq "BASE" -and (& $lee "raw/a.csv") -eq "RAW" -and (& $lee "config.json") -eq "CONFIG SERVIDOR") "actualizador: no toca la base, raw ni config.json"
Remove-Item $base -Recurse -Force

Write-Host "OK: $ok pruebas de recolectores (PowerShell)"
