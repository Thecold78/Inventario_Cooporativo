# Recolector: Active Directory -> raw\Active_Directory.csv
# Corre con la cuenta de la tarea programada (gMSA svc-inventario$). Sólo LEE: cualquier cuenta del dominio
# puede leer los objetos equipo. Requiere el módulo ActiveDirectory (RSAT-AD-PowerShell).
# Uso manual:  .\recolectores\ad.ps1
param([switch] $Prueba)   # -Prueba: muestra cuántos equipos traería, sin escribir en raw

. (Join-Path $PSScriptRoot "comun.ps1")

function ConvertTo-FilasAD($equipos) {
    foreach ($e in $equipos) {
        # Fecha con formato fijo dd/MM/yyyy HH:mm: no depende del idioma de Windows (evita el "p. m.")
        $ult = ""
        if ($e.LastLogonDate) { $ult = ([datetime] $e.LastLogonDate).ToString("dd/MM/yyyy HH:mm", [Globalization.CultureInfo]::InvariantCulture) }
        [pscustomobject][ordered]@{
            Name                   = $e.Name
            Description            = $e.Description
            OperatingSystem        = $e.OperatingSystem
            OperatingSystemVersion = $e.OperatingSystemVersion
            LastLogonDate          = $ult
            Enabled                = [string] $e.Enabled
            # OU = DistinguishedName sin el primer tramo (CN=equipo); contempla comas escapadas "\,"
            OU                     = ($e.DistinguishedName -replace '^CN=.*?(?<!\\),', '')
        }
    }
}

function Invoke-RecolectorAD($cfg) {
    Import-Module ActiveDirectory -ErrorAction Stop
    $p = @{ Filter = "*"; Properties = "Description", "OperatingSystem", "OperatingSystemVersion", "LastLogonDate", "Enabled", "DistinguishedName" }
    if ($cfg.ad -and $cfg.ad.servidor) { $p.Server = $cfg.ad.servidor }
    if ($cfg.ad -and $cfg.ad.base_busqueda) { $p.SearchBase = $cfg.ad.base_busqueda }
    $filas = @(ConvertTo-FilasAD (Get-ADComputer @p))
    return $filas
}

if ($MyInvocation.InvocationName -ne ".") {
    try {
        $cfg = Get-ConfigRecolectores
        $filas = Invoke-RecolectorAD $cfg
        if ($Prueba) { Write-Host "AD: $($filas.Count) equipos (prueba, no se escribió nada)"; exit 0 }
        $min = 1; if ($cfg.ad -and $cfg.ad.minimo) { $min = [int] $cfg.ad.minimo }
        $f = Write-CsvRaw -Filas $filas -Nombre "Active_Directory.csv" -CarpetaRaw $cfg.carpeta_raw -Minimo $min
        Write-Registro "OK    AD: $($filas.Count) equipos -> $f"
    } catch {
        Write-Registro "ERROR AD: $($_.Exception.Message)"
        exit 1
    }
}
