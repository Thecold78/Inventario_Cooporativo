# Inventario Cooporativo – de dónde sale cada bajada

Registro del origen de cada archivo de `raw\`, para poder repetirlo a mano y, más adelante, automatizarlo.
No contiene datos: solo la aplicación, el reporte, cómo se exporta y qué columnas usa la app.

Regla general: los archivos se dejan en `raw\` tal cual salen. La app los reconoce por sus columnas, no por el nombre.
Si hay dos de la misma aplicación, usa el más reciente.

## Resumen

| Archivo en raw (nombre habitual) | Aplicación | Reporte / origen | Formato | Qué aporta |
|---|---|---|---|---|
| Active_Directory.csv | Active Directory (dominio VITAL) | Script PowerShell `Get-ADComputer` (ver detalle) | CSV UTF-8 | Equipos del dominio, OU, sistema, último inicio de sesión, habilitado |
| Vcenter.csv | VMware vCenter | Exportación de VMs (a confirmar: RVTools o exportación de la consola) | CSV | VMs, estado de encendido, nombre DNS, UUID, último encendido |
| SentinelOne.csv | SentinelOne (consola web) | Sentinels / Endpoints → exportar | CSV | Agentes EDR, último contacto, último usuario, serie, estado |
| PatchManager.csv | ManageEngine Patch Manager Plus | Listado de agentes o reporte de estado de parches (acepta los dos) | CSV (también separado por tabulaciones) | Agentes de parches, último contacto, parches faltantes |
| nagios.csv | Nagios / Checkmk | Vista de hosts exportada | CSV | Equipos monitoreados y su estado (repite el host por alerta) |
| Protected_VMs.xlsx | Veeam ONE | Reports → Veeam Backup Monitoring → **Protected VMs** | Excel | Foto actual del backup de cada VM |
| Workload_Protection_History.xlsx | Veeam ONE | Reports → Veeam Backup Overview → **Workload Protection History** (período: últimos 30 días) | Excel | Historia de backup VM por VM (pendiente de incorporar, v0.17) |
| Job_History.xlsx | Veeam ONE | Reports → Veeam Backup Monitoring → **Job History** (últimos 30 días) | Excel | Historia por job: sesiones, duración, datos transferidos (pendiente) |
| Agent_Backup_Job_and_Policy_History.xlsx | Veeam ONE | Reports → Veeam Backup Agents → **Agent Backup Job and Policy History** (últimos 30 días) | Excel | Backup con agente de los proxies MGCHBACKUPxx (unidad B:) (pendiente) |

En Veeam ONE: pestaña **Reports → Report Templates**, buscar por nombre (la búsqueda "history" muestra los tres de historia),
abrir el reporte, elegir **Period** y exportar a Excel. No hace falta el de Microsoft 365 (es backup de correo y OneDrive, no de equipos).

## Detalle por fuente

### Active Directory
- **Cómo se obtiene (confirmado):** script PowerShell en el servidor con módulo de AD:
  ```powershell
  Get-ADComputer -Filter * -Properties Description,OperatingSystem,OperatingSystemVersion,LastLogonDate,Enabled,DistinguishedName |
  Select-Object `
  Name,
  Description,
  OperatingSystem,
  OperatingSystemVersion,
  LastLogonDate,
  Enabled,
  @{Name="OU";Expression={
  ($_.DistinguishedName -split ",",2)[1]
  }} | Export-Csv "D:\Inventario_ Coporatativo\Entrada\Active_Directory.csv" -NoTypeInformation -Encoding UTF8
  ```
- La columna `OU` es el DistinguishedName sin el primer tramo (sin `CN=equipo`), por ejemplo `OU=VMware,OU=Server_Sucursales,DC=...`: **incluye todas las sub-OU**. La app la muestra como ruta legible de arriba hacia abajo (`Server_Sucursales / VMware`) y sus reglas (sin asignar, Linux por OU) miran cada nivel.
- **Versión recomendada del script** (mismo resultado, contempla nombres con coma escapada `\,` y guarda directo en raw):
  ```powershell
  Get-ADComputer -Filter * -Properties Description,OperatingSystem,OperatingSystemVersion,LastLogonDate,Enabled,DistinguishedName |
  Select-Object Name, Description, OperatingSystem, OperatingSystemVersion, LastLogonDate, Enabled,
    @{Name="OU";Expression={ $_.DistinguishedName -replace '^CN=.*?(?<!\\),','' }} |
  Export-Csv "D:\Inventario_cooporativo\raw\Active_Directory.csv" -NoTypeInformation -Encoding UTF8
  ```
- Ojo con la carpeta de salida: el script escribe en `...\Entrada\`; la app lee de `raw\`. Para automatizar, apuntar el Export-Csv a la carpeta `raw` de la app (o copiar el archivo ahí).
- Columnas que usa la app: `Name`, `OperatingSystem`, `OperatingSystemVersion`, `LastLogonDate`, `Enabled`, `OU`, `Description`.
- Firma para reconocerla: Name + OperatingSystem + Enabled. Formato de fecha: d/m/aaaa h:mm.
- Solo trae el dominio VITAL. Los equipos de FACTURACION (fuera de dominio) solo están en SentinelOne y Patch Manager.
- Automatizable tal cual con una tarea programada de Windows.

### vCenter
- Columnas: `VM`, `Powerstate`, `DNS Name`, `SMBIOS UUID`, `Datacenter`, `OS according to the VMware Tools`, `Annotation`, `PowerOn` (fecha aaaa/mm/dd), `Template`, `SRM Placeholder`.
- Firma: VM + Powerstate + DNS Name.
- Cruce con SentinelOne por UUID de BIOS y con Veeam por nombre de VM.

### SentinelOne
- Columnas: `Endpoint Name`, `Agent UUID`, `Last Active` (Dec 15, 2026 04:44:56 PM), `Serial Number`, `OS Version`, `Device Type`, `Domain`, `Last Reported IP`, `Network Status`, `Is Uninstalled`, `Decommissioned at`, **`Last Logged In User`** (último usuario; desde v0.15.0), `Agent Version`, `Management Connectivity`.
- Firma: Endpoint Name + Agent UUID.
- Si al exportar se eligen columnas, incluir siempre Last Logged In User.

### Patch Manager Plus
- Columnas: `Nombre del equipo`, `Estado del agente`, `Hora del último contacto`, `Nombre del dominio`, `Sistema operativo`, `Dirección IP`, `Versión del agente`, `Oficina remota`; o, en el reporte de parches: `Parches que faltan`, `Parches fallidos`, `Parches instalados`.
- Firma: Nombre del equipo + (Estado del agente o columnas de parches).
- Puede venir con acentos rotos (Ãº): la app los corrige.

### Nagios / Checkmk
- Columnas: `host`, `host_state`, `sitealias`, `num_services_ok/warn/crit/unknown/pending`.
- Firma: host + host_state. Una fila por alerta: la app agrupa por host.
- Alcance (desde 0.32.0): se monitorean **servidores**; las estaciones no (si aparecen, se listan aparte en Monitoreo para revisar). Los hosts que sólo están en Nagios (access points, switches, impresoras…) **no son equipos**: no entran en Equipos/Resumen/Parque/Cruce, sólo se informa cuántos son. Opción `nagios_solo_como_equipo` en config.json para volver al comportamiento anterior.

### Veeam ONE – Protected VMs
- Hojas con secciones Protected / Unprotected y filas `Status:`, `Location:`, `Unprotected Time:`; columnas `VM Name`, `Job Name`, `Protection Type`, `Latest Restore Point`, `Available Restore Points`.
- Acepta etiquetas en inglés o castellano.

### Veeam ONE – reportes de historia (estructura, 18/12/2026)
- Los tres se exportan a Excel con el mismo esquema: hoja 1 con título, descripción, **Report Parameters** y **Summary**; hoja 2 con **Details** (una fila por sesión).
- **Workload Protection History**: en Columns se pueden elegir campos. Los que usa la app: Object Name, Platform, Job Name, Job Type, Backup Server, Start Time, Finish Time, Duration, Backup Proxy, Target Name, Data Read GB, Data Transferred GB, Actual Total Backup Size GB, # of Restore Points, **Backup Status**, **Failure Reason**. Summary trae una tabla por día (Date, sesiones, exitosas, con advertencia, fallidas).
- **Job History**: Summary + Details por sesión de job.
- **Agent Backup Job and Policy History**: Summary + Details por sesión del agente (proxies MGCHBACKUPxx, unidad B:).
- **Cómo los usa la app (v0.17.0):** se reconocen por el título (no por el nombre del archivo) y sus sesiones se **acumulan** en la base local sin duplicar; un reporte vacío no borra lo anterior. El Job History de Microsoft 365 se ignora.
- **Agent Backup Job and Policy History:** el formato de su detalle se armó según la documentación de Veeam, porque la primera exportación vino vacía. Con la primera exportación con datos, verificar que tome el nombre del equipo (columna Computer / Object Name) y el estado.
- **Período:** elegir *Past 30 days* o un rango de 30 días (no "Current week" / "Past week").
- **Aviso visto en la primera exportación:** "The report data might be outdated for the following backup servers: <servidor de backup>" y los tres reportes salieron **sin datos** (0 sesiones). Significa que Veeam ONE no está recolectando datos de ese servidor de Backup & Replication: revisar las alarmas de Veeam ONE y la conexión con el servidor antes de volver a exportar. Causa (18/12/2026): el 14/11/2026 se cambió el servidor de backup y Veeam ONE quedó sin sincronizar con el nuevo. Efecto: Protected VMs trae todas las VMs como no protegidas (último backup de hace más de un mes o sin backup) y los reportes de historia salen vacíos.
- **Si se cambia el servidor de Veeam Backup & Replication:** agregar el nuevo en Veeam ONE (Data Collection), quitar el viejo, usar la misma dirección del vCenter (FQDN o IP) en los dos productos, forzar una recolección y recién después exportar los reportes.

## Automatización (desde v0.26.0)

Cada fuente tiene su recolector en `recolectores\` que deja el archivo en `raw\` con las mismas columnas que la
exportación manual. Qué pedir a infraestructura, cuentas de servicio (gMSA para AD, usuarios de servicio de sólo
lectura para el resto), cómo cargar las credenciales y cómo probar cada una: **`docs/CONECTORES.md`**.

| Fuente | Vía |
|---|---|
| Active Directory | `recolectores\ad.ps1` con la gMSA de la tarea (sin credencial) |
| vCenter | `recolectores\vcenter.ps1` con PowerCLI y usuario Read-only |
| SentinelOne | `recolectores\sentinelone.ps1` con la API v2.1 y token de usuario de servicio Viewer |
| Patch Manager Plus | `recolectores\patchmanager.ps1` con la API (som/computers); mapeo a confirmar con `-Explorar` |
| Nagios / Checkmk | `recolectores\checkmk.ps1`: exportación CSV de la vista con usuario de automatización |
| Veeam ONE | Reportes programados a una carpeta compartida; `recolectores\veeam.ps1` copia el más nuevo |
