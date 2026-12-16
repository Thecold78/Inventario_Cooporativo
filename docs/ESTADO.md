# Inventario Cooporativo - Estado del proyecto (15/12/2026)

App web local (FastAPI + SQLite, puerto 8001) que consolida las bajadas de `D:\Inventario_cooporativo\raw` y muestra la cobertura de cada equipo.

## Versión actual: 0.13.0 (16/12/2026)
- 0.13.0: columna **OU (AD)** en Equipos, detalle y CSV; la búsqueda encuentra por OU. Equipos en una **OU de "sin asignar"** (`ou_sin_uso` en config.json, sin distinguir mayúsculas, espacios ni guiones bajos) quedan fuera del parque: no piden licencia de SentinelOne ni de Patch Manager y no son brecha. Si tienen agente, la licencia cuenta como recuperable. Hallazgos "En OU sin asignar con agente instalado" y "Equipos en OU sin asignar", indicador en Parque y paso propio en "¿Cómo se llega a estos números?".
- 0.12.3: el recuadro de licencias separa los Linux **confirmados** (informados por un agente, vCenter o AD) de los **deducidos por la OU**, con link a la lista para verificarlos. En "Por sistema operativo" los deducidos tienen su propia fila.
- 0.12.2: el sistema operativo deducido por la OU se muestra como deducción, no como dato: "≈ Linux (deducido por la OU)" en cursiva con aclaración, y en el detalle "Sistema operativo no confirmado: AD no lo informa y se deduce por la OU (…)".
- 0.12.1: si ninguna bajada informa el sistema operativo, se deduce de la **OU de AD** (`ou_sistema` en config.json; por defecto una OU que contenga "Linux" → "Linux (según OU)"), así esos equipos se tratan como Linux (no contemplado) y no como brecha Windows. Los hallazgos "Equipos sin SentinelOne" y "sin agente de parches" cuentan sólo el parque activo (los inactivos ya están en su propio indicador).
- 0.12.0: columnas **Hostname** (nombre de equipo en el sistema operativo: DNS de vCenter, o AD / agentes) y **VM (vCenter)** en Equipos, en el detalle y en el CSV. El hostname se resalta cuando no coincide con el nombre del equipo (copias y clones sin renombrar). La búsqueda también encuentra por hostname y por nombre de VM.
- 0.11.2: entre las VMs que comparten nombre de equipo se distingue **copia / respaldo** (mismo UUID que la original o su nombre de VM contiene el de la original: `_Old`, `_replica`, `_restore`) de **otra VM con el mismo hostname** (nombre de VM y UUID distintos: un clon al que no se le cambió el nombre en el sistema operativo, ej. ACWEBPREPROD con hostname ACWEBTEST2). Etiquetas "copia: X" y "mismo hostname que X".
- 0.11.1: **copias de VM separadas**. Si varias VMs de vCenter comparten el nombre de equipo (DNS) — `_Old`, `_replica`, `_restore`, plantillas — cada una queda como un equipo propio con su estado y su backup. La principal (la que se llama igual que el equipo, o la encendida) conserva el nombre; las demás toman el nombre de su VM y se marcan "copia: X". Reemplaza la regla de 0.9 que mostraba encendido el equipo si cualquier copia lo estaba.
- 0.11.0: **licencias configurables desde la pantalla**: cada línea es un producto del contrato (herramienta, nombre del producto, alcance Estaciones / Servidores / Todos, contratadas, en uso según la consola), con Agregar, Guardar y Borrar. Ejemplo SentinelOne: "Control Cloud Workload Security (Per Server)" 160 → Servidores; "Control Protection Platform (Per Workstation)" 1.000 → Estaciones. Lo cargado en 0.10 se migra solo (tabla `licencias` de la base local). En Equipos, la etiqueta de duplicado dice dónde: "duplicado en vCenter ×2", "duplicado en SentinelOne ×2".
- 0.10.1: licencias **instaladas vs contratadas**. Agentes instalados = filas de la bajada sin desinstalados (consumen licencia, reporten o no), con cuántos reportan en los últimos `dias_sin_contacto` días y cuántos no. Diferencia = contratadas − en uso (la consola si se cargó; si no, la bajada); negativo = "Excedido". Aviso si la consola y la bajada difieren más del 5 %. El recuadro del Resumen muestra los agentes instalados de cada herramienta.
- 0.10.0: **licencias contratadas**. Se cargan a mano en Parque y licencias (Patch Manager: Estaciones y Servidores; SentinelOne: Total), con el "en uso" de la consola opcional. Muestra contratadas, en uso, ocupación, disponibles, lo que necesita el parque (Windows; Linux aparte) y recuperables. Alerta arriba del Resumen y de Parque cuando se agotan, cuando no alcanzan para el parque o cuando la ocupación llega al 90 %. Se guardan en la base local (tabla `contratos`), nunca en GitHub.
- 0.9.0: **"¿Cómo se llega a estos números?"** en Parque y licencias: para SentinelOne y Patch Manager, filas de la bajada → − repetidas → equipos únicos → − reinstalados / inactivos / desinstalados / bajas / appliances → licencias en uso (Windows + Linux); y faltan = necesarias − en uso, abierto en Windows y Linux. Íconos (i) con la regla de cada indicador. **Botón "Cerrar aplicación"**: detiene la app, avisa en todas las pestañas abiertas e intenta cerrarlas (el navegador puede no permitirlo en pestañas que no abrió la app) y cierra la ventana negra. Correcciones con la bajada real de vCenter: fechas `aaaa/mm/dd` (último encendido), fecha vacía 1969 ignorada, copias de VM (`_Old`, `_replica`, `_restore`) que comparten nombre ya no hacen ver apagada a la VM encendida. Veeam: estados y rótulos en inglés o español; "Warning/Advertencia" se muestra como "Advertencia" (con problema) y entra en el hallazgo de backup; `diagnostico.bat` lista los estados de Veeam tal como vienen.
- 0.8.1: historial de movimientos de los estados declarados (Declarado, Actualizado, Quitado con motivo y responsable, Vencido). Se conserva `dias_historial` días (90) y lo más viejo se borra solo. Se ve en el detalle de cada equipo y en Estados declarados, con búsqueda y exportación a CSV. Las excepciones vencidas se anotan como "Vencido" y se quitan solas.
- 0.8.0: **estados declarados por infraestructura**. Desde el detalle de un equipo se declara "No requiere monitoreo / backup / SentinelOne / Patch Manager" o "Dado de baja", con motivo, responsable y vencimiento opcional. El control queda "Excluido" (no es brecha, sale de los hallazgos y de la cobertura); un equipo dado de baja sale del parque y de todos los hallazgos salvo "Dados de baja que siguen en las bajadas". Pantalla "Estados declarados" con la lista y el botón Quitar. Se guardan en la base local (tabla `excepciones` de DATABASE\inventario.db, nunca en GitHub) y se respetan en cada importación; una excepción vencida deja de aplicar sola.
- 0.7.0: alcance de EDR y parches por sistema. Windows sin SentinelOne o Patch = brecha (rojo). Linux sin ellos = "No contemplado" (◌ gris azulado, hallazgo informativo, línea aparte en la cobertura, no baja el porcentaje). Appliances / equipos sin sistema = "No aplica". Alerta y backup se siguen exigiendo a todos los servidores. AD sólo se exige a Windows. Nagios: si la bajada repite un host (una fila por alerta) se agrupa en un registro (peor estado, máximo de servicios), no cuenta como duplicado.
- 0.6.0: recuadro "Licencias necesarias" arriba del Resumen y de Parque y licencias: total = Windows + Linux del parque activo, cuánto hay hoy y cuánto falta de SentinelOne y de Patch Manager. Sólo Windows y Linux llevan licencia; appliances / sin sistema se informan aparte. Corrige la tarjeta "Equipos únicos" del Resumen.
- 0.5.3: último encendido de cada VM (columna PowerOn de vCenter) en el detalle y en la etiqueta de VM apagada; el hallazgo "VMs apagadas" se ordena de la más antigua a la más reciente. Si vCenter no informa PowerOn en las apagadas, se muestra "sin dato".
- 0.5.2: repara encabezados mal codificados aunque los datos tengan acentos correctos (bajada de Patch Manager con tabuladores).
- 0.5.1: Patch Manager acepta también el reporte de estado de parches (Parches que faltan / fallidos / instalados, columna Dominio) y repara encabezados mal codificados ("Ãºltimo").
- 0.5.0: **equipos físicos reinstalados**. El nombre de un equipo físico es SERIE-sufijo (5CD0318KLQ-NV). Misma serie (la de SentinelOne o la del nombre) con varios nombres = mismo equipo: el que se conectó último en AD, SentinelOne o Patch Manager es el vigente; los demás quedan como obsoletos con los días sin conexión y las aplicaciones de donde hay que quitarlos. No cuentan en el parque, no se les exigen controles y sus agentes cuentan como licencias recuperables. Cuando el operador los quita, desaparecen en la próxima importación. Hallazgo "Equipos reinstalados que siguen cargados".
- 0.4.1: recalcula sola una base de una versión anterior al arrancar.
- 0.4.0: pantalla **Parque y licencias**. Parque activo = actividad en los últimos 90 días (AD, SentinelOne o Patch Manager) o VM encendida; los equipos que sólo están en Nagios (red) no cuentan. En dominio = VITAL; cualquier otro (FACTURACION, WORKGROUP, sin dato) = fuera de dominio. Conteo por sistema operativo. Licencias: sólo SentinelOne y Patch Manager, todo el parque debe tenerlas; Linux se muestra aparte como "hoy no contemplado, a cubrir". Columna "Recuperables": agentes en equipos fuera del parque.
- 0.3.0: pantalla **Cruce** (combinaciones de aplicaciones, equipos en una sola aplicación por dominio/DNS/OU, coincidencias por IP y por nombre parecido). `diagnostico.bat` agrega un resumen del cruce **sin nombres de equipos**, para compartir.
- 0.2.0: estado de las VMs (apagada/suspendida: sólo se exige backup), versionado en GitHub con `inventario.ps1`.

## Fuentes (se reconocen por columnas, no por nombre de archivo)
| Fuente | Rol | Columnas que la identifican | Nombre que se usa |
| --- | --- | --- | --- |
| Active Directory | Inventario de dominio | Name, OperatingSystem, Enabled | Name |
| vCenter (RVTools) | Virtualización | VM, Powerstate, DNS Name | DNS Name (si falta, VM) |
| SentinelOne | EDR | Endpoint Name, Agent UUID | Endpoint Name |
| Patch Manager | Parches | Nombre del equipo, Estado del agente | Nombre del equipo |
| Nagios | Alertas | host, host_state | host (FQDN) |
| Veeam ONE "Protected VMs" (xlsx, tal cual) | Backup | secciones Protected / Unprotected | VM Name |

## Reglas
- Clave del equipo: nombre en mayúsculas, sin dominio ni prefijo `DOMINIO\`.
- SentinelOne ↔ vCenter por UUID de BIOS (`VMware-42 01 ce …` = `SMBIOS UUID 4201ce…`). Veeam ↔ vCenter por nombre de VM.
- Se excluyen plantillas y placeholders SRM de vCenter. Se ignoran LEEME/README/diagnostico en raw.
- Exigido (`config.json`): Servidor → EDR, Parches, Alerta, Backup (backup sólo en VMs); Estación → EDR, Parches.
- VM apagada o suspendida: sólo se le exige backup (`controles_vm_apagada`).
- Agente sin contacto > 30 días; cuenta de AD inactiva > 90 días.
- Dominio: AD toma el DC= de la OU; si el equipo no está en AD, el dominio que informa SentinelOne o Patch Manager. `dominios_propios` y `dias_parque_activo` en config.json.
- Duplicado: más de un registro en la misma aplicación, o la misma serie física con dos nombres.
- Fuera de inventario: no está en AD ni en vCenter.

## Primera carga real (15/12/2026)
6 bajadas reconocidas; 2591 equipos consolidados.

## Pendiente
1. Revisar con la pantalla Cruce / `diagnostico.bat` "Fuera de inventario" y "Sin clasificar" (2591 equipos parece alto: confirmar si son dispositivos de red de Nagios o nombres que no cruzan).
2. Backup de servidores físicos: el reporte de Veeam cubre sólo VMs.
