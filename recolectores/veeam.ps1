# Recolector: Veeam ONE -> raw\Protected_VMs.xlsx y reportes de historia
# Veeam ONE genera los reportes SOLO, con su propia programación (Saved Reports -> Schedule -> "Save to a folder"),
# en una carpeta compartida. Este recolector sólo toma el más nuevo de cada reporte y lo copia a raw con nombre fijo.
# No necesita credenciales de Veeam: sólo permiso de lectura sobre la carpeta compartida.
# Uso manual:  .\recolectores\veeam.ps1 [-Prueba]
param([switch] $Prueba)

. (Join-Path $PSScriptRoot "comun.ps1")

$script:ReportesVeeam = @(
    @{ patron = "Protected*VM*";               destino = "Protected_VMs.xlsx" },
    @{ patron = "Workload*Protection*History*"; destino = "Workload_Protection_History.xlsx" },
    @{ patron = "Agent*Backup*Job*";            destino = "Agent_Backup_Job_and_Policy_History.xlsx" },
    @{ patron = "Job*History*";                 destino = "Job_History.xlsx" }
)

function Get-ReportesVeeam([string] $carpeta) {
    <# Más nuevo de cada reporte (busca también en las subcarpetas que crea Veeam ONE). #>
    $archivos = @(Get-ChildItem -Path $carpeta -Recurse -File -Include *.xlsx -ErrorAction Stop)
    $usados = @{}
    foreach ($r in $script:ReportesVeeam) {
        $cand = @($archivos | Where-Object { -not $usados.ContainsKey($_.FullName) -and $_.FullName -notlike "*365*" -and
                    ($_.Name -like "$($r.patron).xlsx" -or $_.Directory.Name -like "*$($r.patron)*") } |
                  Sort-Object LastWriteTime -Descending)
        if ($cand.Count) {
            $usados[$cand[0].FullName] = 1
            [pscustomobject]@{ archivo = $cand[0]; destino = $r.destino }
        }
    }
}

if ($MyInvocation.InvocationName -ne ".") {
    try {
        $cfg = Get-ConfigRecolectores
        if (-not $cfg.veeam -or -not $cfg.veeam.carpeta) { throw "Falta veeam.carpeta en recolectores.json (carpeta compartida donde Veeam ONE guarda los reportes)" }
        $horas = 36; if ($cfg.veeam.horas_maximas) { $horas = [int] $cfg.veeam.horas_maximas }
        $hallados = @(Get-ReportesVeeam $cfg.veeam.carpeta)
        if (-not $hallados.Count) { throw "No se encontraron reportes de Veeam ONE en $($cfg.veeam.carpeta)" }
        $viejos = @()
        foreach ($h in $hallados) {
            $edad = [int] ((Get-Date) - $h.archivo.LastWriteTime).TotalHours
            if ($edad -gt $horas) { $viejos += "$($h.destino) (hace $edad h)" }
            if ($Prueba) { Write-Host "Veeam: $($h.archivo.Name) -> $($h.destino) (hace $edad h)"; continue }
            $dest = Join-Path $cfg.carpeta_raw $h.destino
            if ((Test-Path $dest) -and (Get-Item $dest).LastWriteTime -ge $h.archivo.LastWriteTime) { continue }  # ya copiado
            Copy-Item $h.archivo.FullName "$dest.tmp" -Force
            Move-Item "$dest.tmp" $dest -Force
            (Get-Item $dest).LastWriteTime = $h.archivo.LastWriteTime
        }
        if ($Prueba) { exit 0 }
        $faltan = @($script:ReportesVeeam | Where-Object { $_.destino -notin @($hallados | ForEach-Object { $_.destino }) } | ForEach-Object { $_.destino })
        $txt = "Veeam ONE: $($hallados.Count) reportes"
        if ($faltan.Count) { $txt += "; no encontrados: $($faltan -join ', ')" }
        if ($viejos.Count) { Write-Registro "AVISO Veeam ONE: reportes con más de $horas h, revisar la programación en Veeam ONE: $($viejos -join ', ')" }
        Write-Registro "OK    $txt"
    } catch {
        Write-Registro "ERROR Veeam ONE: $($_.Exception.Message)"
        exit 1
    }
}
