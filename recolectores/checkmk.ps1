# Recolector: Nagios / Checkmk -> raw\nagios.csv
# Exporta en CSV la misma vista de hosts que hoy se baja a mano, con un USUARIO DE AUTOMATIZACIÓN de Checkmk
# (credencial "checkmk": usuario + "automation secret"). Sólo lectura: el usuario sólo necesita ver los hosts.
# Uso manual:  .\recolectores\checkmk.ps1 [-Prueba]
param([switch] $Prueba)

. (Join-Path $PSScriptRoot "comun.ps1")

function Test-CsvCheckmk([string] $texto) {
    <# Devuelve la cantidad de filas si el CSV tiene las columnas que la app necesita (host y host_state). #>
    $lineas = @($texto -split "`r?`n" | Where-Object { $_.Trim() })
    if ($lineas.Count -lt 2) { return 0 }
    $cab = $lineas[0].ToLower()
    if ($cab -notmatch '(^|[;,"])host([;,"]|$)' -or $cab -notmatch 'host_state') {
        throw "La vista exportada no tiene las columnas host y host_state. Revisar checkmk.vista en recolectores.json."
    }
    return $lineas.Count - 1
}

function Invoke-RecolectorCheckmk($cfg) {
    $c = $cfg.checkmk
    if (-not $c -or -not $c.servidor -or -not $c.sitio) { throw "Faltan checkmk.servidor y checkmk.sitio en recolectores.json" }
    $vista = "allhosts"; if ($c.vista) { $vista = $c.vista }
    $s = Get-Secreto "checkmk"
    $url = "{0}/{1}/check_mk/view.py?view_name={2}&output_format=csv_export&limit=none" -f ([string] $c.servidor).TrimEnd("/"), $c.sitio, $vista
    # El secreto va en la cabecera (no queda en los registros del servidor web). Versiones viejas: "autenticacion": "url"
    $headers = @{ Authorization = "Bearer $($s.usuario) $($s.valor)" }
    if ($c.autenticacion -eq "url") {
        $headers = @{}
        $url += "&_username=$([uri]::EscapeDataString($s.usuario))&_secret=$([uri]::EscapeDataString($s.valor))"
    }
    $r = Invoke-WebRequest -Uri $url -Headers $headers -UseBasicParsing -TimeoutSec 120
    $texto = [System.Text.Encoding]::UTF8.GetString($r.RawContentStream.ToArray())
    if ($texto -match '<html' ) { throw "Checkmk devolvió una página (¿usuario o secreto incorrectos?) en lugar del CSV." }
    return $texto
}

if ($MyInvocation.InvocationName -ne ".") {
    try {
        $cfg = Get-ConfigRecolectores
        $texto = Invoke-RecolectorCheckmk $cfg
        $n = Test-CsvCheckmk $texto
        if ($Prueba) { Write-Host "Checkmk: $n filas (prueba, no se escribió nada)"; exit 0 }
        $min = 1; if ($cfg.checkmk.minimo) { $min = [int] $cfg.checkmk.minimo }
        if ($n -lt $min) { throw "Se obtuvieron $n filas (mínimo esperado $min): no se reemplaza el archivo anterior." }
        $destino = Join-Path $cfg.carpeta_raw "nagios.csv"
        [System.IO.File]::WriteAllText("$destino.tmp", $texto, (New-Object System.Text.UTF8Encoding($true)))
        Move-Item "$destino.tmp" $destino -Force
        Write-Registro "OK    Checkmk: $n filas -> $destino"
    } catch {
        Write-Registro "ERROR Checkmk: $($_.Exception.Message)"
        exit 1
    }
}
