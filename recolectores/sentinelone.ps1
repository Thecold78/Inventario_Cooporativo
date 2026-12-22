# Recolector: SentinelOne -> raw\SentinelOne.csv  (mismas columnas que la exportación de Sentinels de la consola)
# Usa la API v2.1 con el token de un USUARIO DE SERVICIO con rol Viewer (credencial "sentinelone").
# El token de usuario de servicio vence en la fecha que se elige al crearlo: anotarla en docs\CONECTORES.md.
# Uso manual:  .\recolectores\sentinelone.ps1 [-Prueba]
param([switch] $Prueba)

. (Join-Path $PSScriptRoot "comun.ps1")

function ConvertTo-FilasS1($agentes) {
    foreach ($a in $agentes) {
        $ip = $a.lastIpToMgmt
        if (-not $ip -and $a.networkInterfaces) {
            foreach ($ni in @($a.networkInterfaces)) { if ($ni.inet) { $ip = @($ni.inet)[0]; break } }
        }
        $decom = ""; if ($a.isDecommissioned -eq $true) { $decom = "Sí" }
        [pscustomobject][ordered]@{
            "Endpoint Name"           = $a.computerName
            "Agent UUID"              = $a.uuid
            "Last Active"             = (Format-FechaLocal $a.lastActiveDate)
            "Serial Number"           = $a.serialNumber
            "OS Version"              = $a.osName
            "OS"                      = $a.osType
            "Device Type"             = $a.machineType
            "Domain"                  = $a.domain
            "Site"                    = $a.siteName
            "Group"                   = $a.groupName
            "Model Name"              = $a.modelName
            "Last Reported IP"        = $ip
            "Network Status"          = $a.networkStatus
            "Is Uninstalled"          = $(if ($a.isUninstalled -eq $true) { "Yes" } else { "No" })
            "Decommissioned at"       = $decom
            "Last Logged In User"     = $a.lastLoggedInUserName
            "Agent Version"           = $a.agentVersion
            "Update Status"           = $(if ($a.isUpToDate -eq $true) { "Up to date" } elseif ($a.isUpToDate -eq $false) { "Out of date" } else { "" })
            "Management Connectivity" = $(if ($a.isActive -eq $true) { "Online" } elseif ($a.isActive -eq $false) { "Offline" } else { "" })
            "Scan Status"             = $a.scanStatus
            "User Action Required"    = (@($a.userActionsNeeded) -join ", ")
        }
    }
}

function Invoke-RecolectorS1($cfg) {
    if (-not $cfg.sentinelone -or -not $cfg.sentinelone.consola) { throw "Falta sentinelone.consola en recolectores.json (ej. https://empresa.sentinelone.net)" }
    $base = ([string] $cfg.sentinelone.consola).TrimEnd("/")
    $token = (Get-Secreto "sentinelone").valor
    $headers = @{ Authorization = "ApiToken $token"; Accept = "application/json" }
    $todos = New-Object System.Collections.Generic.List[object]
    $cursor = $null
    # Por defecto incluye los desinstalados y dados de baja (decommissioned), igual que la exportación de la consola
    $extra = ""; if ($cfg.sentinelone.filtro) { $extra = "&" + $cfg.sentinelone.filtro }
    do {
        $url = "$base/web/api/v2.1/agents?limit=1000$extra"
        if ($cursor) { $url += "&cursor=$([uri]::EscapeDataString($cursor))" }
        $r = Invoke-ApiJson -Url $url -Headers $headers
        foreach ($a in @($r.data)) { if ($a) { $todos.Add($a) } }
        $cursor = $r.pagination.nextCursor
    } while ($cursor)
    return @(ConvertTo-FilasS1 $todos)
}

if ($MyInvocation.InvocationName -ne ".") {
    try {
        $cfg = Get-ConfigRecolectores
        $filas = Invoke-RecolectorS1 $cfg
        if ($Prueba) { Write-Host "SentinelOne: $($filas.Count) agentes (prueba, no se escribió nada)"; exit 0 }
        $min = 1; if ($cfg.sentinelone.minimo) { $min = [int] $cfg.sentinelone.minimo }
        $f = Write-CsvRaw -Filas $filas -Nombre "SentinelOne.csv" -CarpetaRaw $cfg.carpeta_raw -Minimo $min
        Write-Registro "OK    SentinelOne: $($filas.Count) agentes -> $f"
    } catch {
        Write-Registro "ERROR SentinelOne: $($_.Exception.Message)"
        exit 1
    }
}
