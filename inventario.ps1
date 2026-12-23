# Inventario Cooporativo - herramienta de trabajo (PowerShell). Mantiene sincronizados el codigo local y GitHub.
# Uso:  .\inventario.ps1 <comando> [argumento]
#   estado                 version, rama y diferencias con GitHub
#   actualizar             baja los cambios de GitHub (pull seguro)
#   probar                 corre las pruebas automaticas
#   iniciar                arranca la aplicacion (cierra la instancia anterior)
#   importar               importa los archivos de raw desde la consola
#   guardar "mensaje"      prueba, hace commit y sube a GitHub
#   version 0.6.1 "msg"    cambia la version, prueba, commit, etiqueta v0.6.1 y sube
#   restaurar v0.6.0       vuelve el codigo a una version etiquetada (no toca raw ni DATABASE)
#   recolectar [prueba]    trae los datos de las fuentes habilitadas (recolectores\) e importa; "prueba" no escribe
#   secreto <fuente>       guarda cifrada la credencial de una fuente (vcenter, sentinelone, patchmanager, checkmk)
#   paquete                arma el instalador COMPLETO del servidor (sin Internet): app + Python + IIS URL Rewrite/ARR + PowerCLI
#   paquete actualizacion  arma el paquete liviano para actualizar el servidor (app + paquetes de Python)
# Si PowerShell bloquea el script:  Set-ExecutionPolicy -Scope CurrentUser RemoteSigned

param(
    [Parameter(Position = 0)] [string] $Comando = "estado",
    [Parameter(Position = 1)] [string] $Arg1 = "",
    [Parameter(Position = 2)] [string] $Arg2 = ""
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$Py = "C:\Users\dmedina\AppData\Local\Python\bin\python.exe"
if (-not (Test-Path $Py)) { $Py = "python" }

function Get-Version {
    $m = Select-String -Path "APP\db.py" -Pattern 'VERSION = "([^"]+)"' | Select-Object -First 1
    if ($m) { return $m.Matches[0].Groups[1].Value } else { return "?" }
}

function Assert-Git {
    if (-not (Test-Path ".git")) {
        if (Test-Path "servidor\actualizar.ps1") {
            throw "Esta instalacion no usa git (servidor sin Internet). Para actualizar: .\servidor\actualizar.ps1 -Paquete <ruta del .zip>  (ver docs\SERVIDOR.md)."
        }
        throw "Esta carpeta no es un repositorio git. Ver docs\FLUJO_DE_TRABAJO.md (paso 1)."
    }
}

# Version de Python que se instala en el servidor (el instalador y los paquetes de Python van en el paquete)
$PythonServidor = "3.13.12"
$Descargas = @(
    @{ archivo = "python-$PythonServidor-amd64.exe"; url = "https://www.python.org/ftp/python/$PythonServidor/python-$PythonServidor-amd64.exe"
       pagina = "https://www.python.org/downloads/windows/" },
    @{ archivo = "rewrite_amd64_en-US.msi"; url = "https://download.microsoft.com/download/1/2/8/128E2E22-C1B9-44A4-BE2A-5859ED1D4592/rewrite_amd64_en-US.msi"
       pagina = "https://www.iis.net/downloads/microsoft/url-rewrite" },
    @{ archivo = "requestRouter_amd64.msi"; url = "https://download.microsoft.com/download/E/9/8/E9849D6A-020E-47E4-9FD0-A023E99B54EB/requestRouter_amd64.msi"
       pagina = "https://www.microsoft.com/download/details.aspx?id=47333" }
)

function New-Paquete([string] $Modo) {
    # completo (primera instalacion): codigo + paquetes de Python + Python + URL Rewrite + ARR + PowerCLI
    # actualizacion: codigo + paquetes de Python (liviano)
    Assert-Git
    $completo = ($Modo -ne "actualizacion")
    Invoke-Tests
    $ver = Get-Version
    $pyCorta = ($PythonServidor -split '\.')[0..1] -join '.'
    $commit = (& git rev-parse --short HEAD).Trim()
    $tmp = Join-Path $env:TEMP ("inv_paquete_" + [guid]::NewGuid().ToString("N"))
    $dest = Join-Path $tmp "Inventario"
    New-Item -ItemType Directory -Path $dest | Out-Null
    try {
        # Solo archivos versionados: nunca entran DATABASE, raw, secretos, registros ni configuracion local
        foreach ($f in (& git ls-files)) {
            $o = Join-Path $PSScriptRoot $f
            if (-not (Test-Path $o -PathType Leaf)) { continue }
            $d = Join-Path $dest $f
            New-Item -ItemType Directory -Force -Path (Split-Path $d -Parent) | Out-Null
            Copy-Item $o $d
        }
        # config.json viaja como ejemplo: la del servidor nunca se pisa
        Move-Item (Join-Path $dest "config.json") (Join-Path $dest "config.ejemplo.json") -Force
        Copy-Item (Join-Path $dest "servidor\INSTALAR.cmd") (Join-Path $dest "INSTALAR.cmd")
        Write-Host "Bajando paquetes de Python para Windows / Python $pyCorta..."
        & $Py -m pip download -r "APP\requirements-servidor.txt" -d (Join-Path $dest "wheels") --only-binary=:all: `
            --platform win_amd64 --python-version $pyCorta --implementation cp --quiet
        if ($LASTEXITCODE -ne 0) { throw "No se pudieron bajar los paquetes de Python para $pyCorta." }
        if ($completo) {
            # instaladores: se guardan en paquetes\instaladores para no bajarlos cada vez (se pueden dejar ahi a mano)
            $cache = Join-Path $PSScriptRoot "paquetes\instaladores"
            New-Item -ItemType Directory -Force -Path $cache | Out-Null
            New-Item -ItemType Directory -Force -Path (Join-Path $dest "instaladores") | Out-Null
            $faltan = @()
            foreach ($d in $Descargas) {
                $f = Join-Path $cache $d.archivo
                if (-not (Test-Path $f)) {
                    Write-Host "Bajando $($d.archivo)..."
                    try { Invoke-WebRequest -Uri $d.url -OutFile $f -UseBasicParsing } catch { Remove-Item $f -ErrorAction SilentlyContinue }
                }
                if (Test-Path $f) { Copy-Item $f (Join-Path $dest "instaladores") } else { $faltan += $d }
            }
            if ($faltan.Count) {
                foreach ($d in $faltan) { Write-Host "No se pudo bajar $($d.archivo). Bajalo de $($d.pagina) y dejalo en $cache" -ForegroundColor Yellow }
                throw "Faltan instaladores: volve a correr  .\inventario.ps1 paquete  cuando esten en $cache"
            }
            $pcli = Join-Path $cache "PowerCLI"
            if (-not (Test-Path $pcli)) {
                Write-Host "Bajando VMware PowerCLI (tarda unos minutos, una sola vez)..."
                New-Item -ItemType Directory -Path $pcli | Out-Null
                Save-Module -Name VMware.PowerCLI -Path $pcli -Repository PSGallery
            }
            Copy-Item $pcli (Join-Path $dest "modulos") -Recurse
        }
        $tipo = if ($completo) { "completo" } else { "actualizacion" }
        @("Inventario Cooporativo - paquete de instalacion", "tipo=$tipo", "version=$ver", "commit=$commit",
          "python=$pyCorta", "python_instalador=$PythonServidor", ("armado=" + (Get-Date -Format "yyyy-MM-dd HH:mm"))) |
            Set-Content (Join-Path $dest "PAQUETE.txt") -Encoding UTF8
        New-Item -ItemType Directory -Force -Path "paquetes" | Out-Null
        $zip = Join-Path $PSScriptRoot ("paquetes\Inventario_{0}_{1}.zip" -f $ver, $tipo)
        if (Test-Path $zip) { Remove-Item $zip -Force }
        Compress-Archive -Path (Join-Path $dest "*") -DestinationPath $zip
        $mb = [math]::Round((Get-Item $zip).Length / 1MB, 1)
        Write-Host "Paquete listo: $zip ($mb MB, version $ver, $tipo)" -ForegroundColor Green
        if ($completo) { Write-Host "En el servidor: descomprimirlo y ejecutar INSTALAR.cmd como administrador (ver docs\SERVIDOR.md)." }
        else { Write-Host "En el servidor:  .\servidor\actualizar.ps1 -Paquete <ruta del zip>" }
    } finally {
        Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue
    }
}

function Invoke-Git {
    & git @args
    if ($LASTEXITCODE -ne 0) { throw "git $($args -join ' ') fallo (codigo $LASTEXITCODE)" }
}

function Invoke-Tests {
    Write-Host "Corriendo pruebas..." -ForegroundColor Cyan
    & $Py "tests\test_inventario.py"
    if ($LASTEXITCODE -ne 0) { throw "Las pruebas fallaron. No se guarda nada." }
    & $Py "tests\test_recolectores.py"
    if ($LASTEXITCODE -ne 0) { throw "Las pruebas de los recolectores fallaron. No se guarda nada." }
}

switch ($Comando) {
    "estado" {
        Assert-Git
        Write-Host "Inventario Cooporativo version $(Get-Version)" -ForegroundColor Green
        & git fetch origin --quiet
        Invoke-Git status -sb
        $atras = (& git rev-list --count "HEAD..origin/main").Trim()
        $adelante = (& git rev-list --count "origin/main..HEAD").Trim()
        Write-Host "Commits por bajar de GitHub: $atras   Commits por subir: $adelante"
    }
    "actualizar" {
        Assert-Git
        if (& git status --porcelain --untracked-files=no) { throw "Hay cambios locales sin guardar. Usa: .\inventario.ps1 guardar `"mensaje`" antes de actualizar." }
        Invoke-Git pull --ff-only origin main
        Write-Host "Listo. Version local: $(Get-Version). Reinicia con .\inventario.ps1 iniciar" -ForegroundColor Green
    }
    "probar" { Invoke-Tests }
    "paquete" { New-Paquete $Arg1 }
    "iniciar" { & ".\iniciar_inventario.bat" }
    "importar" { & $Py "APP\importar.py" }
    "guardar" {
        Assert-Git
        if (-not $Arg1) { throw "Falta el mensaje:  .\inventario.ps1 guardar `"que cambiaste`"" }
        Invoke-Tests
        Invoke-Git add -A
        if (-not (& git status --porcelain)) { Write-Host "No hay cambios para guardar."; return }
        Invoke-Git commit -m $Arg1
        Invoke-Git pull --rebase origin main
        Invoke-Git push origin main
        Write-Host "Guardado local y en GitHub (version $(Get-Version))." -ForegroundColor Green
    }
    "version" {
        Assert-Git
        if ($Arg1 -notmatch '^\d+\.\d+\.\d+$') { throw "Uso:  .\inventario.ps1 version 0.6.1 `"mensaje`"" }
        $msg = if ($Arg2) { $Arg2 } else { "Inventario v$Arg1" }
        $txt = Get-Content "APP\db.py" -Raw -Encoding UTF8
        $nuevo = $txt -replace 'VERSION = "[^"]+"', "VERSION = `"$Arg1`""
        [System.IO.File]::WriteAllText((Join-Path $PSScriptRoot "APP\db.py"), $nuevo, (New-Object System.Text.UTF8Encoding($false)))
        Invoke-Tests
        Invoke-Git add -A
        Invoke-Git commit -m "v${Arg1}: $msg"
        Invoke-Git tag -a "v$Arg1" -m $msg
        Invoke-Git pull --rebase origin main
        Invoke-Git push origin main
        Invoke-Git push origin "v$Arg1"
        Write-Host "Version $Arg1 publicada con etiqueta v$Arg1." -ForegroundColor Green
    }
    "restaurar" {
        Assert-Git
        if (-not $Arg1) { throw "Uso:  .\inventario.ps1 restaurar v0.6.0   (etiquetas: git tag)" }
        Invoke-Git checkout $Arg1 -- APP tests config.json iniciar_inventario.bat importar_datos.bat diagnostico.bat instalar_requisitos.bat
        Write-Host "Codigo restaurado a $Arg1 (queda como cambio local; revisalo y guardalo si te sirve)." -ForegroundColor Yellow
    }
    "recolectar" {
        $rec = Join-Path $PSScriptRoot "recolectores\recolectar.ps1"
        if ($Arg1 -eq "prueba") { & $rec -Prueba } elseif ($Arg1) { & $rec -Solo ($Arg1 -split ",") -Importar } else { & $rec -Importar }
    }
    "secreto" {
        if (-not $Arg1) { throw "Uso:  .\inventario.ps1 secreto vcenter   (o sentinelone, patchmanager, checkmk)" }
        & (Join-Path $PSScriptRoot "recolectores\recolectar.ps1") -Secreto $Arg1
    }
    default { Get-Content $PSCommandPath -TotalCount 18 | Select-Object -Skip 1 }
}
