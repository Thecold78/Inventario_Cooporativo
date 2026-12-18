# Inventario Cooporativo – de dónde sale cada bajada

Registro del origen de cada archivo de `raw\`, para poder repetirlo a mano y, más adelante, automatizarlo.
No contiene datos: solo la aplicación, el reporte, cómo se exporta y qué columnas usa la app.

Regla general: los archivos se dejan en `raw\` tal cual salen. La app los reconoce por sus columnas, no por el nombre.
Si hay dos de la misma aplicación, usa el más reciente.

## Resumen

| Archivo en raw (nombre habitual) | Aplicación | Reporte / origen | Formato | Qué aporta |
|---|---|---|---|---|
| Active_Directory.csv | Active Directory (dominio VITAL) | Listado de cuentas de equipo (a confirmar: script PowerShell o consola) | CSV | Equipos del dominio, OU, sistema, último inicio de sesión, habilitado |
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
- Columnas que usa la app: `Name`, `OperatingSystem`, `OperatingSystemVersion`, `LastLogonDate`, `Enabled`, `OU` (o DistinguishedName), `Description`.
- Firma para reconocerla: Name + OperatingSystem + Enabled.
- Formato de fecha: d/m/aaaa h:mm.
- Solo trae el dominio VITAL. Los equipos de FACTURACION (fuera de dominio) solo están en SentinelOne y Patch Manager.
- A confirmar: comando exacto. Ejemplo típico: `Get-ADComputer -Filter * -Properties OperatingSystem,OperatingSystemVersion,LastLogonDate,Enabled,Description,DistinguishedName | Export-Csv Active_Directory.csv -NoTypeInformation -Encoding UTF8`.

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

### Veeam ONE – Protected VMs
- Hojas con secciones Protected / Unprotected y filas `Status:`, `Location:`, `Unprotected Time:`; columnas `VM Name`, `Job Name`, `Protection Type`, `Latest Restore Point`, `Available Restore Points`.
- Acepta etiquetas en inglés o castellano.

## Ideas para automatizar (a evaluar con infraestructura)

| Fuente | Vía posible |
|---|---|
| Active Directory | Tarea programada de Windows con el comando PowerShell de arriba, guardando en `raw\` |
| vCenter | PowerCLI (`Get-VM`) o RVTools por línea de comandos, en tarea programada |
| SentinelOne | API REST de la consola (token de solo lectura) |
| Patch Manager Plus | API REST de ManageEngine o reporte programado por correo / carpeta |
| Nagios / Checkmk | API REST o exportación de la vista por URL |
| Veeam ONE | Reportes programados (Saved Reports → envío por correo o a carpeta) o la pestaña REST API de Veeam ONE |

En cualquier caso, el destino es el mismo: dejar el archivo en `raw\` y la app lo detecta sola.
