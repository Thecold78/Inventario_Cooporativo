# Recolector: ManageEngine Patch Manager Plus (on-premises) -> raw\PatchManager.csv
# Mismas columnas que el listado de agentes de la consola. Usa la API REST (som/computers).
# Credencial "patchmanager": usuario técnico de SÓLO LECTURA de la consola (no una persona), o directamente
# una clave de API (guardarla con usuario "token").
# IMPORTANTE: los nombres de campos de la API varían según la versión de Patch Manager. Antes de activarlo, correr
#   .\recolectores\patchmanager.ps1 -Explorar
# que muestra SOLO los nombres de los campos (sin datos) para confirmar el mapeo.
param([switch] $Prueba, [switch] $Explorar)

. (Join-Path $PSScriptRoot "comun.ps1")

# Estado de instalación del agente (agent_install_status / installation_status) -> texto de la consola
$script:EstadoAgente = @{ "21" = "Pendiente de instalación"; "22" = "Instalado satisfactoriamente"; "23" = "Desinstalado"
                          "24" = "Desinstalación pendiente"; "29" = "Error de instalación" }

function Get-Campo($o, [string[]] $nombres) {
    foreach ($n in $nombres) { $p = $o.PSObject.Properties[$n]; if ($p -and $null -ne $p.Value -and [string] $p.Value -ne "--") { return $p.Value } }
    return $null
}

function ConvertTo-FilasPatch($equipos) {
    foreach ($e in $equipos) {
        $est = Get-Campo $e @("installation_status", "agent_install_status", "managedcomputer.installation_status")
        $estado = $script:EstadoAgente[[string] $est]
        if (-not $estado) { $estado = [string] (Get-Campo $e @("installation_status_label", "status_label")) }
        if (-not $estado) { $estado = "Instalado satisfactoriamente" }
        [pscustomobject][ordered]@{
            "Nombre del equipo"        = (Get-Campo $e @("resource_name", "full_name", "name", "computer_name"))
            "Estado del agente"        = $estado
            "Hora del último contacto" = (Format-EpochMs (Get-Campo $e @("agent_last_contact_time", "last_contact_time")))
            "Nombre del dominio"       = (Get-Campo $e @("domain_netbios_name", "domain_name", "domain"))
            "Sistema operativo"        = (Get-Campo $e @("os_name", "osname"))
            "Paquete de servicio"      = (Get-Campo $e @("service_pack"))
            "Dirección IP"             = (Get-Campo $e @("ip_address", "ipaddress"))
            "Versión del agente"       = (Get-Campo $e @("agent_version"))
            "Oficina remota"           = (Get-Campo $e @("branch_office_name", "remote_office_name"))
        }
    }
}

function Get-TokenPatch($cfg, $base) {
    $s = Get-Secreto "patchmanager"
    if ($s.usuario -eq "token") { return $s.valor }
    $pw = [Convert]::ToBase64String([System.Text.Encoding]::UTF8.GetBytes($s.valor))
    $tipo = "local_authentication"; $dom = ""
    if ($cfg.patchmanager.dominio) { $tipo = "ad_authentication"; $dom = "&domainName=$([uri]::EscapeDataString($cfg.patchmanager.dominio))" }
    $url = "$base/api/1.4/desktop/authentication?username=$([uri]::EscapeDataString($s.usuario))&password=$([uri]::EscapeDataString($pw))&auth_type=$tipo$dom"
    $r = Invoke-ApiJson -Url $url -Headers @{ Accept = "application/json" }
    $t = $r.message_response.authentication.auth_data.auth_token
    if (-not $t) { throw "Patch Manager no devolvió un token (revisar usuario y tipo de autenticación)." }
    return $t
}

function Get-EquiposPatch($cfg) {
    if (-not $cfg.patchmanager -or -not $cfg.patchmanager.servidor) { throw "Falta patchmanager.servidor en recolectores.json (ej. https://patch.vital.com.ar:8383)" }
    $base = ([string] $cfg.patchmanager.servidor).TrimEnd("/")
    $headers = @{ Authorization = (Get-TokenPatch $cfg $base); Accept = "application/json" }
    $todos = New-Object System.Collections.Generic.List[object]
    $pagina = 1
    while ($true) {
        $r = Invoke-ApiJson -Url "$base/api/1.4/som/computers?page=$pagina&pagelimit=1000" -Headers $headers
        $lote = @($r.message_response.computers)
        foreach ($e in $lote) { if ($e) { $todos.Add($e) } }
        $total = [int] (0 + $r.message_response.total)
        if ($lote.Count -lt 1000 -or ($total -gt 0 -and $todos.Count -ge $total) -or $pagina -ge 100) { break }
        $pagina++
    }
    return $todos
}

if ($MyInvocation.InvocationName -ne ".") {
    try {
        $cfg = Get-ConfigRecolectores
        $equipos = Get-EquiposPatch $cfg
        if ($Explorar) {
            Write-Host "Patch Manager: $($equipos.Count) equipos. Campos que devuelve la API (sin datos):"
            if ($equipos.Count) { $equipos[0].PSObject.Properties.Name | Sort-Object | ForEach-Object { Write-Host "  $_" } }
            exit 0
        }
        $filas = @(ConvertTo-FilasPatch $equipos)
        $sinNombre = @($filas | Where-Object { -not $_."Nombre del equipo" }).Count
        if ($sinNombre -gt 0) { throw "$sinNombre equipos sin nombre: el mapeo de campos no coincide con esta versión. Correr -Explorar." }
        if ($Prueba) { Write-Host "Patch Manager: $($filas.Count) equipos (prueba, no se escribió nada)"; exit 0 }
        $min = 1; if ($cfg.patchmanager.minimo) { $min = [int] $cfg.patchmanager.minimo }
        $f = Write-CsvRaw -Filas $filas -Nombre "PatchManager.csv" -CarpetaRaw $cfg.carpeta_raw -Minimo $min
        Write-Registro "OK    Patch Manager: $($filas.Count) equipos -> $f"
    } catch {
        Write-Registro "ERROR Patch Manager: $($_.Exception.Message)"
        exit 1
    }
}
