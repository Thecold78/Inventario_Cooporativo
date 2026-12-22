# Inventario Cooporativo – conexión automática con las fuentes

Cada aplicación tiene su **recolector** propio en `recolectores\`. Un recolector trae los datos y deja el archivo en
`raw\` **con las mismas columnas que la exportación manual**. La app no cambia: sigue leyendo `raw\` como hoy.
Si un recolector falla, los demás siguen, el archivo anterior queda y el Resumen marca la bajada como vieja
pasados 7 días. Siempre se puede volver a bajar a mano.

Principios (decisión 22/12/2026):
- **Nada atado a personas.** Ni la cuenta que corre la tarea ni las credenciales de cada consola pueden ser de un empleado.
- **Sólo lectura.** Ninguna cuenta puede cambiar nada en las consolas.
- **Credenciales cifradas en el servidor** que corre la tarea (`recolectores\secretos\`, DPAPI de la máquina, con
  permisos sólo para administradores y la cuenta de servicio). Nunca en GitHub, en `config.json` ni en `recolectores.json`.
- **Una aplicación por vez**: cada una se habilita en `recolectores.json` (`"habilitado": true`) cuando está lista y probada.

---

## Servidor: qué hace falta (para el pedido a infraestructura)

**No necesita IIS.** La app trae su propio servidor web (Uvicorn, Python) y hoy escucha sólo en `127.0.0.1:8001`
(nadie más que la propia máquina puede entrar). IIS sólo haría falta en la etapa 2, si otras personas van a entrar por
navegador: como proxy inverso con HTTPS y autenticación de Windows (la app no tiene login propio).

| Recurso | Pedido | Para qué |
|---|---|---|
| Sistema | Windows Server 2019 o 2022, **unido al dominio** | La gMSA sólo funciona en un servidor del dominio |
| CPU / RAM | 2 vCPU, 4 GB | Recolección e importación de unos pocos miles de equipos: carga baja, unos minutos por día |
| Disco | 60 GB (sistema) + carpeta de la app (~5 GB alcanza por años) | raw, base SQLite con historia de backup (120 días) y registro de bajas permanente |
| Software | Python 3.11+ instalado **para todos los usuarios**, Git, módulo AD (`RSAT-AD-PowerShell`), VMware PowerCLI | Python corre la app e importa; Git para `inventario.ps1 actualizar`; AD y PowerCLI para los recolectores |
| Cuenta | gMSA `svc-inventario$` instalada en el servidor | Corre la tarea programada sin depender de una persona |
| Respaldo | Incluir la carpeta de la app (sobre todo `DATABASE\` y `recolectores\secretos\`) en el backup de Veeam | El registro de bajas, las acciones y los estados declarados sólo existen ahí |

**Conexiones de red salientes desde el servidor** (sólo de salida; ninguna consola se conecta al servidor):

| Destino | Puerto | Para |
|---|---|---|
| Controladores de dominio | TCP 9389 (AD Web Services) | `Get-ADComputer` del recolector de AD |
| vCenter | TCP 443 | PowerCLI (lectura del inventario de VMs) |
| Consola de SentinelOne (`*.sentinelone.net`) | TCP 443 (Internet, por el proxy si lo hay) | API de agentes |
| Servidor de Patch Manager Plus | TCP 8383 (HTTPS; 8020 si usa HTTP) | API de equipos |
| Servidor Checkmk | TCP 443 (u 80) | Exportación CSV de la vista de hosts |
| Carpeta compartida de reportes de Veeam ONE | TCP 445 (SMB) | Copiar los reportes programados |
| GitHub y galería de PowerShell | TCP 443 | Sólo para instalar/actualizar (puede hacerse una vez y cerrarse) |

**Conexiones entrantes:** ninguna en la etapa 1. En la etapa 2 (otros usuarios por navegador): TCP 443 hacia IIS, sólo
desde la red interna, y la app sigue escuchando en 127.0.0.1 detrás de IIS.

**Etapas**
1. **Etapa 1 – recolección en el servidor.** El servidor trae los datos todos los días. La app puede seguir en la PC de
   siempre leyendo `raw` desde una carpeta compartida del servidor (variable `INVENTARIO_RAW`), o correr también en el servidor
   y usarse por escritorio remoto.
2. **Etapa 2 – app publicada.** IIS con los módulos URL Rewrite y Application Request Routing como proxy inverso hacia
   `127.0.0.1:8001`, certificado interno, autenticación de Windows restringida a un grupo de AD (ej. `GG-Inventario-Lectura`)
   y la app como servicio de Windows. Se pide recién si se decide que otros la usen.

## 0. Servidor y cuenta de servicio (una vez)

**Qué pedir a infraestructura**
1. Un **servidor Windows del dominio** (puede ser una VM existente) donde corra la tarea, con acceso de red a vCenter,
   la consola de SentinelOne (Internet, HTTPS 443), Patch Manager, Checkmk y la carpeta de reportes de Veeam ONE.
2. Una **cuenta de servicio administrada de grupo (gMSA)**: `svc-inventario$`. Nadie conoce su contraseña: AD la
   genera y la cambia sola. No vence ni depende de un empleado.
   ```powershell
   # En un controlador de dominio o servidor con RSAT (administrador del dominio).
   # Requiere una KDS root key (sólo si el dominio nunca usó gMSA: Add-KdsRootKey -EffectiveImmediately)
   New-ADServiceAccount -Name svc-inventario -DNSHostName svc-inventario.vital.com.ar `
       -PrincipalsAllowedToRetrieveManagedPassword "SERVIDOR-INVENTARIO$"
   # En el servidor que corre la tarea:
   Install-WindowsFeature RSAT-AD-PowerShell
   Install-ADServiceAccount svc-inventario
   Test-ADServiceAccount svc-inventario     # debe responder True
   ```
3. Python y la app instalados en ese servidor (mismo `inventario.ps1 actualizar`). Hoy los `.bat` buscan Python en el
   perfil de `dmedina`: en el servidor se usa `"python"` del sistema (campo `python` de `recolectores.json`).

**Después (administrador del servidor)**
```powershell
cd D:\Inventario_cooporativo
copy recolectores\recolectores.ejemplo.json recolectores\recolectores.json   # y completarlo
.\recolectores\instalar_tarea.ps1 -Cuenta 'VITAL\svc-inventario$' -Hora 06:30
```
La tarea corre todos los días con la gMSA (`LogonType Password`: Windows pide la contraseña a AD), trae las fuentes
habilitadas e importa. Registro de cada corrida: `recolectores\registro\recoleccion_AAAA-MM.log`.

**Comandos útiles**
| Comando | Qué hace |
|---|---|
| `.\inventario.ps1 recolectar prueba` | Se conecta a cada fuente habilitada y cuenta, **sin escribir** en raw |
| `.\inventario.ps1 recolectar` | Trae todas las habilitadas e importa |
| `.\inventario.ps1 recolectar ad,checkmk` | Sólo esas fuentes |
| `.\inventario.ps1 secreto vcenter` | Guarda cifrada una credencial (pide usuario y contraseña/token sin mostrarlos) |

---

## 1. Active Directory — `recolectores\ad.ps1` → `raw\Active_Directory.csv`

| | |
|---|---|
| Identidad | gMSA `svc-inventario$` (la de la tarea). **No necesita credencial guardada.** |
| Permisos | Ninguno especial: cualquier cuenta del dominio puede leer los objetos equipo. Sólo lectura. |
| Requisito | Módulo ActiveDirectory en el servidor (`Install-WindowsFeature RSAT-AD-PowerShell`). |
| Qué trae | Lo mismo que el script manual: Name, Description, OperatingSystem, OperatingSystemVersion, LastLogonDate, Enabled, OU. |
| Mejora | La fecha sale siempre como `dd/MM/aaaa HH:mm`, sin depender del idioma de Windows (evita el problema del "p. m."). |
| Opciones | `ad.servidor` (un DC puntual), `ad.base_busqueda` (limitar a una OU), `ad.minimo` (mínimo de equipos para aceptar la bajada). |
| Probar | `.\recolectores\ad.ps1 -Prueba` → "AD: N equipos". |
| Estado | Listo para usar. Es el primero a habilitar. |

---

## 2. vCenter — `recolectores\vcenter.ps1` → `raw\Vcenter.csv`

| | |
|---|---|
| Identidad | **Usuario de servicio de vCenter** (ej. `svc-inventario@vsphere.local`, o uno de AD dedicado), con el rol **Read-only** asignado en la raíz del vCenter y propagado. |
| Credencial | `.\inventario.ps1 secreto vcenter` (usuario y contraseña). Si la contraseña vence por política, pedir que no venza o anotar la fecha de cambio. |
| Requisito | VMware PowerCLI en el servidor: `Install-Module VMware.PowerCLI -Scope AllUsers` (una vez). |
| Qué trae | Las columnas de la pestaña vInfo de RVTools que usa la app: VM, Powerstate, Template, SRM Placeholder, DNS Name, Primary IP Address, PowerOn, Creation date, Heartbeat, SMBIOS UUID, sistema operativo (config y Tools), Annotation, Datacenter, Cluster, Host, Folder y los atributos Ambiente, Función y Job BKP. |
| Certificado | Si vCenter usa un certificado interno, instalar su CA en el servidor. `ignorar_certificado: true` sólo como último recurso. |
| Alternativa | Si hoy se usa RVTools, también tiene línea de comandos (`-c ExportvInfo2csv`). Se eligió PowerCLI porque maneja la credencial sin dejar contraseñas en la línea de comandos. |
| Probar | `.\recolectores\vcenter.ps1 -Prueba` → "vCenter: N VMs"; comparar con la cantidad de VMs de la exportación manual. |
| A confirmar | Que vCenter.csv hoy sale de RVTools (las columnas coinciden). |

---

## 3. SentinelOne — `recolectores\sentinelone.ps1` → `raw\SentinelOne.csv`

| | |
|---|---|
| Identidad | **Usuario de servicio** de la consola (Settings → Users → Service Users), alcance de la cuenta o del sitio, rol **Viewer**. No usar el token de una persona: si la persona se va, el token muere. |
| Credencial | `.\inventario.ps1 secreto sentinelone` → usuario: `token`; valor: el token de API. |
| Vencimiento | El token de un usuario de servicio vence en la fecha que se elige al crearlo. **Anotarla abajo** y renovarlo antes. |
| Qué trae | API `GET /web/api/v2.1/agents` (de a 1000, con cursor), convertida a las columnas de la exportación de la consola: Endpoint Name, Agent UUID, Last Active (en hora local), Serial Number, OS, Domain, Site, Group, Last Reported IP, Network Status, Is Uninstalled, Decommissioned, **Last Logged In User**, Agent Version, etc. |
| Opciones | `sentinelone.filtro` para agregar parámetros de la API (ej. un sitio). |
| Probar | `.\recolectores\sentinelone.ps1 -Prueba` y comparar la cantidad con la consola. |
| A verificar | Si la API devuelve también los agentes dados de baja (decommissioned) como la exportación manual. Si faltan, agregar el filtro correspondiente. |

---

## 4. Patch Manager Plus — `recolectores\patchmanager.ps1` → `raw\PatchManager.csv`

| | |
|---|---|
| Identidad | **Usuario técnico de sólo lectura** en la consola (rol de sólo lectura / Guest), no una persona. O una clave de API si la versión lo permite. |
| Credencial | `.\inventario.ps1 secreto patchmanager` → usuario y contraseña (si es de AD, completar `patchmanager.dominio`), o usuario `token` y la clave. |
| Qué trae | API `GET /api/1.4/som/computers` (de a 1000), convertida a las columnas del listado de agentes: Nombre del equipo, Estado del agente, Hora del último contacto, Nombre del dominio, Sistema operativo, Dirección IP, Versión del agente, Oficina remota. |
| **Antes de habilitar** | Los nombres de campos de la API **cambian según la versión**. Correr `.\recolectores\patchmanager.ps1 -Explorar`: muestra **sólo los nombres** de los campos (sin datos). Con esa lista se confirma el mapeo. |
| Alternativa sin API | Programar en la consola el reporte de agentes con envío a una carpeta o por correo, y copiarlo a raw. |
| Probar | `-Prueba` y comparar la cantidad con la consola. Si hay equipos sin nombre, el recolector se detiene y no pisa el archivo bueno. |

---

## 5. Nagios / Checkmk — `recolectores\checkmk.ps1` → `raw\nagios.csv`

| | |
|---|---|
| Identidad | **Usuario de automatización** de Checkmk (Setup → Users → nuevo usuario con "automation secret for machine accounts"), con un rol que sólo **vea** los hosts. |
| Credencial | `.\inventario.ps1 secreto checkmk` → usuario de automatización y su secreto. |
| Qué trae | La misma vista de hosts que hoy se exporta a mano, en CSV (`view.py?view_name=allhosts&output_format=csv_export&limit=none`). Columnas: host, host_state, sitealias, servicios. |
| Opciones | `checkmk.vista` si hoy se usa otra vista (ver su nombre en la URL al exportarla). `autenticacion: "url"` sólo para versiones viejas que no aceptan el secreto en la cabecera. |
| Probar | `.\recolectores\checkmk.ps1 -Prueba` → "Checkmk: N filas". Si devuelve una página en vez del CSV, el usuario o el secreto están mal. |

---

## 6. Veeam ONE — `recolectores\veeam.ps1` → `raw\Protected_VMs.xlsx` + reportes de historia

| | |
|---|---|
| Cómo | **Sin código ni credenciales de Veeam.** Veeam ONE genera los reportes solo: Saved Reports → el reporte → **Schedule** → **Save to a folder** (carpeta compartida), formato Excel, todos los días. |
| Reportes a programar | Protected VMs; Workload Protection History, Job History y Agent Backup Job and Policy History con período **Past 30 days**. No el de Microsoft 365. |
| Permisos | La cuenta del servicio de reportes de Veeam ONE escribe en la carpeta; `svc-inventario$` sólo la **lee**. |
| Qué hace el recolector | Busca el más nuevo de cada reporte (también en las subcarpetas que crea Veeam ONE), lo copia a raw con nombre fijo y avisa si tiene más de `horas_maximas` (36 h). |
| **Requisito previo** | Que infra resincronice Veeam ONE con el servidor de backup nuevo (cambio del 14/11/2026). Mientras tanto, los reportes salen vacíos. |
| Probar | `.\recolectores\veeam.ps1 -Prueba` → lista qué archivo tomaría para cada reporte. |

---

## Registro de credenciales (sin secretos: sólo para saber qué renovar y a quién pedir)

| Fuente | Cuenta | Tipo | Responsable en infra | Vence | Cargada el |
|---|---|---|---|---|---|
| Active Directory | `svc-inventario$` | gMSA | | no vence | — |
| vCenter | | usuario de servicio, Read-only | | | |
| SentinelOne | | usuario de servicio, Viewer (token) | | | |
| Patch Manager | | usuario técnico, sólo lectura | | | |
| Checkmk | | usuario de automatización | | | |
| Veeam ONE | (servicio de reportes) | reporte programado a carpeta | | — | — |

## Pruebas
`python tests/test_recolectores.py` (requiere PowerShell): genera con datos ficticios la salida de cada recolector y
verifica que la app la reconozca y la lea igual que la exportación manual. No se conecta a ninguna consola.
