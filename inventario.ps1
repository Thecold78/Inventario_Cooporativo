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
    if (-not (Test-Path ".git")) { throw "Esta carpeta no es un repositorio git. Ver docs\FLUJO_DE_TRABAJO.md (paso 1)." }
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
    default { Get-Content $PSCommandPath -TotalCount 16 | Select-Object -Skip 1 }
}
