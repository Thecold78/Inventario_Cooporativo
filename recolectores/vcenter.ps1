# Recolector: vCenter -> raw\Vcenter.csv  (mismas columnas que la pestaña vInfo de RVTools)
# Usa VMware PowerCLI con un usuario de servicio con rol "Read-only" en vCenter (credencial "vcenter").
# Requiere:  Install-Module VMware.PowerCLI -Scope AllUsers   (una vez, en el servidor que corre la tarea)
# Uso manual:  .\recolectores\vcenter.ps1 [-Prueba]
param([switch] $Prueba)

. (Join-Path $PSScriptRoot "comun.ps1")

function ConvertTo-FilasVCenter($vms, $nombres, $campos) {
    <# $vms: objetos VirtualMachine (Get-View). $nombres: moref -> @{nombre; padre; tipo}. $campos: key -> nombre del atributo. #>
    foreach ($v in $vms) {
        $cfgv = $v.Config
        $host_ = $null; $cluster = $null; $dc = $null; $carpeta = $null
        if ($v.Runtime -and $v.Runtime.Host) {
            $h = $nombres[[string] $v.Runtime.Host]
            if ($h) { $host_ = $h.nombre; $p = $nombres[[string] $h.padre]; if ($p -and $p.tipo -eq "ClusterComputeResource") { $cluster = $p.nombre } }
        }
        if ($v.Parent) { $f = $nombres[[string] $v.Parent]; if ($f) { $carpeta = $f.nombre } }
        $x = [string] $v.Parent
        for ($i = 0; $i -lt 30 -and $x; $i++) {
            $n = $nombres[$x]; if (-not $n) { break }
            if ($n.tipo -eq "Datacenter") { $dc = $n.nombre; break }
            $x = [string] $n.padre
        }
        $attr = @{}
        foreach ($cv in @($v.CustomValue)) { if ($cv -and $campos.ContainsKey([int] $cv.Key)) { $attr[$campos[[int] $cv.Key]] = $cv.Value } }
        $boot = ""; if ($v.Runtime -and $v.Runtime.BootTime) { $boot = ([datetime] $v.Runtime.BootTime).ToLocalTime().ToString("yyyy/MM/dd HH:mm:ss", [Globalization.CultureInfo]::InvariantCulture) }
        $creada = ""; if ($cfgv -and $cfgv.CreateDate) { $creada = ([datetime] $cfgv.CreateDate).ToLocalTime().ToString("yyyy/MM/dd HH:mm:ss", [Globalization.CultureInfo]::InvariantCulture) }
        $srm = $false; if ($cfgv -and $cfgv.ManagedBy -and $cfgv.ManagedBy.Type -eq "placeholderVm") { $srm = $true }
        [pscustomobject][ordered]@{
            "VM"                                     = $v.Name
            "Powerstate"                             = [string] $v.Runtime.PowerState
            "Template"                               = [string] ([bool] ($cfgv -and $cfgv.Template))
            "SRM Placeholder"                        = [string] $srm
            "DNS Name"                               = $v.Guest.HostName
            "Primary IP Address"                     = $v.Guest.IpAddress
            "PowerOn"                                = $boot
            "Creation date"                          = $creada
            "Heartbeat"                              = [string] $v.GuestHeartbeatStatus
            "SMBIOS UUID"                            = $(if ($cfgv) { $cfgv.Uuid } else { "" })
            "OS according to the configuration file" = $(if ($cfgv) { $cfgv.GuestFullName } else { "" })
            "OS according to the VMware Tools"       = $v.Guest.GuestFullName
            "Annotation"                             = $(if ($cfgv) { $cfgv.Annotation } else { "" })
            "Datacenter"                             = $dc
            "Cluster"                                = $cluster
            "Host"                                   = $host_
            "Folder"                                 = $carpeta
            "Ambiente"                               = $attr["Ambiente"]
            "Función"                                = $attr["Función"]
            "Job BKP"                                = $attr["Job BKP"]
        }
    }
}

function Invoke-RecolectorVCenter($cfg) {
    if (-not $cfg.vcenter -or -not $cfg.vcenter.servidor) { throw "Falta vcenter.servidor en recolectores.json" }
    Import-Module VMware.VimAutomation.Core -ErrorAction Stop
    Set-PowerCLIConfiguration -Scope Session -InvalidCertificateAction $(if ($cfg.vcenter.ignorar_certificado) { "Ignore" } else { "Fail" }) -ParticipateInCEIP $false -Confirm:$false | Out-Null
    $s = Get-Secreto "vcenter"
    $cred = New-Object System.Management.Automation.PSCredential($s.usuario, (ConvertTo-SecureString $s.valor -AsPlainText -Force))
    $con = Connect-VIServer -Server $cfg.vcenter.servidor -Credential $cred -ErrorAction Stop
    try {
        $nombres = @{}
        foreach ($t in "HostSystem", "ClusterComputeResource", "ComputeResource", "Folder", "Datacenter") {
            foreach ($o in (Get-View -Server $con -ViewType $t -Property Name, Parent)) {
                $nombres[[string] $o.MoRef] = @{ nombre = $o.Name; padre = $o.Parent; tipo = $o.MoRef.Type }
            }
        }
        $campos = @{}
        $cfm = Get-View -Server $con ($con.ExtensionData.Content.CustomFieldsManager)
        foreach ($f in @($cfm.Field)) { $campos[[int] $f.Key] = $f.Name }
        $vms = Get-View -Server $con -ViewType VirtualMachine -Property Name, Parent, Runtime.PowerState, Runtime.Host, Runtime.BootTime, `
            Config.Template, Config.Uuid, Config.GuestFullName, Config.Annotation, Config.CreateDate, Config.ManagedBy, `
            Guest.HostName, Guest.IpAddress, Guest.GuestFullName, GuestHeartbeatStatus, CustomValue
        return @(ConvertTo-FilasVCenter $vms $nombres $campos)
    } finally {
        Disconnect-VIServer -Server $con -Confirm:$false -ErrorAction SilentlyContinue
    }
}

if ($MyInvocation.InvocationName -ne ".") {
    try {
        $cfg = Get-ConfigRecolectores
        $filas = Invoke-RecolectorVCenter $cfg
        if ($Prueba) { Write-Host "vCenter: $($filas.Count) VMs (prueba, no se escribió nada)"; exit 0 }
        $min = 1; if ($cfg.vcenter.minimo) { $min = [int] $cfg.vcenter.minimo }
        $f = Write-CsvRaw -Filas $filas -Nombre "Vcenter.csv" -CarpetaRaw $cfg.carpeta_raw -Minimo $min
        Write-Registro "OK    vCenter: $($filas.Count) VMs -> $f"
    } catch {
        Write-Registro "ERROR vCenter: $($_.Exception.Message)"
        exit 1
    }
}
