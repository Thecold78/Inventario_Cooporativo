# Inventario Cooporativo – instalación en el servidor (uso compartido)

Objetivo: que la herramienta la consulten los colegas de Sistemas desde el navegador, con su usuario de Windows,
sin depender de la PC de nadie.

```
 Colega (navegador)  ──https──►  IIS (VM INVENTARIO)  ──►  App (127.0.0.1:8001, servicio)  ──►  base SQLite
                                 • HTTPS                     • perfiles Consulta / Gestión
                                 • usuario de Windows        • responsable = usuario que entró
                                 • sólo grupos autorizados
                      Tarea diaria (gMSA) ──► recolectores ──► raw ──► importación
```

## 1. Qué pedir a infraestructura

La VM **no tiene salida a Internet**, salvo una única regla hacia la consola de SentinelOne. Todo el software que
necesita viaja en el **paquete de instalación** (no hay que pedir que instalen Python, Git, URL Rewrite, ARR ni PowerCLI).

| # | Pedido | Detalle |
|---|---|---|
| 1 | **VM Windows Server 2019/2022** unida al dominio | 2 vCPU, 4 GB RAM, 60 GB. Nombre sugerido: `INVENTARIO` |
| 2 | **Nombre DNS** | ej. `inventario.vital.com.ar` apuntando a la VM |
| 3 | **Certificado** de la CA interna para ese nombre | Instalado en *Equipo local → Personal* de la VM |
| 4 | **gMSA** `svc-inventario$` autorizada para la VM | Corre la app y la recolección (ver `docs/CONECTORES.md`, punto 0) |
| 5 | **Grupo administrador** | `Seguridad_IT_GR` (ya existe): administradores de respaldo. El resto de los accesos se cargan desde la app (`docs/ACCESOS.md`) |
| 6 | **Firewall** | Entrante: TCP 443 desde la red interna. Salientes: sólo hacia las consolas internas y **una única regla a Internet: la consola de SentinelOne (HTTPS 443)** (`docs/CONECTORES.md`) |
| 7 | **Backup** | La carpeta de la app (sobre todo `DATABASE\`) en el backup de Veeam |
| 8 | **Copiar el paquete a la VM** | Un `.zip` de unos 100–200 MB (por carpeta compartida o como lo permita infra) |
| 9 | **GPO (opcional)** | Agregar `https://inventario.vital.com.ar` a la zona *Intranet local* para que el navegador entre sin pedir usuario |

## 2. Instalación sin Internet (paquete)

### 2.1 Armar el paquete (en una PC con Internet, la de desarrollo)

```powershell
cd D:\Inventario_cooporativo
.\inventario.ps1 paquete               # completo: primera instalación
.\inventario.ps1 paquete actualizacion # liviano: para actualizar después
```

Queda en `paquetes\Inventario_<versión>_completo.zip` y contiene:

| Contenido | Para qué |
|---|---|
| La aplicación, los recolectores, los scripts y la documentación | El programa (sólo archivos versionados: nunca datos, credenciales ni configuración local) |
| `config.ejemplo.json` | La configuración del servidor se crea a partir de él y **nunca se pisa** al actualizar |
| `wheels\` | Los paquetes de Python en las **versiones exactas probadas** (`APP\requirements-servidor.txt`) |
| `instaladores\` (sólo completo) | Python 3.13 (64 bits), URL Rewrite 2.1 y Application Request Routing 3.0 de Microsoft |
| `modulos\` (sólo completo) | VMware PowerCLI para el recolector de vCenter |
| `INSTALAR.cmd` | El instalador |
| `PAQUETE.txt` | Versión, fecha y versión de Python del paquete |

Los instaladores se bajan una vez y quedan en `paquetes\instaladores\`. Si alguna descarga falla, el comando dice de
qué página oficial bajarla y dónde dejarla.

### 2.2 Instalar en la VM (administrador de la VM)

1. Copiar el `.zip` completo a la VM y descomprimirlo (por ejemplo en `C:\Temp\Inventario`).
2. Clic derecho en **`INSTALAR.cmd` → Ejecutar como administrador**. Pregunta la carpeta de la app
   (por defecto `D:\Inventario_cooporativo`), la gMSA, el nombre del sitio y el certificado (lo muestra para elegir).
3. El instalador hace, en orden y salteando lo que ya esté:
   Python → roles de IIS y módulo de AD → URL Rewrite → ARR → PowerCLI → la app → verifica la gMSA →
   la app como servicio → el sitio https en IIS → la tarea diaria de recolección.
4. Al terminar: revisar `config.json` (administradores de respaldo), entrar con un usuario de `Seguridad_IT_GR` y cargar
   los accesos; completar `recolectores\recolectores.json` y las credenciales (`docs/CONECTORES.md`).

Se puede volver a ejecutar sin problema (por ejemplo, si faltaba la gMSA). Registro: `servidor\inventario_instalacion_*.log`.

### 2.3 Actualizar a una versión nueva

```powershell
.\servidor\actualizar.ps1 -Paquete C:\Temp\Inventario_0.31.0_actualizacion.zip
```

Detiene la app, guarda una copia de la versión actual **y de la base** en `versiones\`, copia el código nuevo **sin
tocar** la base, `raw`, `config.json`, `recolectores.json`, las credenciales ni los registros, instala los paquetes de
Python incluidos, arranca la app y verifica que responda con la versión nueva. **Si no arranca, vuelve sola a la
anterior.** Guarda las últimas 5 copias. Registro: `servidor\actualizaciones.log`.

### 2.4 Volver a una versión anterior

```powershell
.\servidor\volver_version.ps1                                  # lista las copias guardadas
.\servidor\volver_version.ps1 -Copia 0.30.0_20261223-1430      # vuelve el código (datos actuales)
.\servidor\volver_version.ps1 -Copia 0.30.0_20261223-1430 -ConBase   # también la base de ese momento
```

### 2.5 Pasar los datos actuales

Para conservar acciones, registro de bajas, sucursales, soporte, estados y logo: con la app detenida
(`Stop-ScheduledTask "Inventario Cooporativo - aplicacion"`), copiar la carpeta `DATABASE\` de la PC a la VM y volver a
iniciarla (`Start-ScheduledTask ...`).

## 3. Cómo funciona la seguridad

- **IIS** pide el usuario de Windows (Kerberos/NTLM, sin contraseñas nuevas) y le pasa a la app quién es en la
  cabecera `X-Inventario-Usuario`. La regla la **pisa siempre**: un navegador no puede hacerse pasar por otro.
  La app escucha sólo en `127.0.0.1`: no se puede entrar salteando IIS.
- La **app decide el perfil**: Consulta, Gestión o Administrador, o "sin acceso". Detalle completo en
  **`docs/ACCESOS.md`**. Administradores de respaldo en `config.json` (inicial: `Seguridad_IT_GR`); el resto se carga en
  Configuración → Accesos.
- Control en **todas las rutas**; responsable = usuario que entró; sin botón "Cerrar aplicación".

## 4. Operación

| Tarea | Cómo |
|---|---|
| Dar acceso a un colega | Configuración → Accesos (un administrador), o agregarlo a un grupo de AD que ya tenga acceso (hasta 10 minutos) |
| Actualizar a una versión nueva | En la PC: `.\inventario.ps1 paquete actualizacion`; en la VM: `.\servidor\actualizar.ps1 -Paquete <zip>` |
| Volver a una versión anterior | `.\servidor\volver_version.ps1` (lista) y `-Copia <nombre>` |
| Ver errores de la app | `servidor\app.log` |
| Ver la recolección diaria | `recolectores\registro\recoleccion_AAAA-MM.log` y el Resumen (bajadas viejas) |
| Cambiar administradores de respaldo | `config.json` → `servidor` → `administradores_respaldo` y reiniciar la app |

## 5. Varios usuarios a la vez

La base (SQLite) está en modo WAL: se puede consultar mientras otro importa. Sólo se importa de a una vez (si dos
personas tocan "Importar ahora", la segunda espera el resultado). Para el volumen de un equipo de Sistemas
(decenas de usuarios, miles de equipos) alcanza; si algún día fuera mucho más, se pasa la base a SQL Server.
