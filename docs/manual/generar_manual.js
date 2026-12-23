const fs = require("fs");
const {
  Document, Packer, Paragraph, TextRun, Table, TableRow, TableCell, WidthType, ShadingType, BorderStyle,
  AlignmentType, HeadingLevel, LevelFormat, Header, Footer, PageNumber, PageBreak, TabStopType,
} = require("docx");

const FUENTE = "Arial";
const ANCHO = 9638; // A4 con márgenes de 2 cm
const AZUL = "1F4E79";
const GRIS = "F2F4F7";

// ---------- ayudantes ----------
function runs(texto, extra = {}) {
  // **negrita** y `código` dentro del texto
  const partes = [];
  const re = /(\*\*[^*]+\*\*|`[^`]+`)/g;
  let i = 0, m;
  while ((m = re.exec(texto))) {
    if (m.index > i) partes.push(new TextRun({ text: texto.slice(i, m.index), ...extra }));
    const t = m[0];
    if (t.startsWith("**")) partes.push(new TextRun({ text: t.slice(2, -2), bold: true, ...extra }));
    else partes.push(new TextRun({ text: t.slice(1, -1), font: "Consolas", size: 19, ...extra }));
    i = m.index + t.length;
  }
  if (i < texto.length) partes.push(new TextRun({ text: texto.slice(i), ...extra }));
  return partes;
}
const P = (t, o = {}) => new Paragraph({ children: runs(t), spacing: { after: 120 }, ...o });
const H1 = (t) => new Paragraph({ heading: HeadingLevel.HEADING_1, children: [new TextRun(t)] });
const H2 = (t) => new Paragraph({ heading: HeadingLevel.HEADING_2, children: [new TextRun(t)] });
const H3 = (t) => new Paragraph({ heading: HeadingLevel.HEADING_3, children: [new TextRun(t)] });
const B = (t, nivel = 0) => new Paragraph({ numbering: { reference: "vinetas", level: nivel }, children: runs(t), spacing: { after: 60 } });
let listaN = 0;
function N(items) { const ref = "pasos" + (++listaN); numeraciones.push(ref); return items.map((t) => new Paragraph({ numbering: { reference: ref, level: 0 }, children: runs(t), spacing: { after: 60 } })); }
const numeraciones = [];
function CODIGO(lineas) {
  return lineas.map((l, k) => new Paragraph({
    children: [new TextRun({ text: l === "" ? " " : l, font: "Consolas", size: 18 })],
    shading: { type: ShadingType.CLEAR, fill: GRIS, color: "auto" },
    spacing: { before: k === 0 ? 60 : 0, after: k === lineas.length - 1 ? 140 : 0 },
    indent: { left: 120, right: 120 },
    keepLines: true, keepNext: k < lineas.length - 1,
  }));
}
function NOTA(t) {
  return new Paragraph({
    children: runs(t), spacing: { before: 60, after: 160 }, indent: { left: 200 },
    border: { left: { style: BorderStyle.SINGLE, size: 18, color: "2E75B6", space: 8 } },
  });
}
const borde = { style: BorderStyle.SINGLE, size: 4, color: "BFC7D1" };
const bordes = { top: borde, bottom: borde, left: borde, right: borde };
function TABLA(cab, filas, anchos) {
  const total = anchos.reduce((a, b) => a + b, 0);
  const celda = (txt, i, esCab) => new TableCell({
    borders: bordes, width: { size: anchos[i], type: WidthType.DXA },
    shading: esCab ? { fill: "DCE6F2", type: ShadingType.CLEAR, color: "auto" } : undefined,
    margins: { top: 60, bottom: 60, left: 100, right: 100 },
    children: String(txt).split("\n").map((linea) => new Paragraph({ children: runs(linea, esCab ? { bold: true } : {}), spacing: { after: 0 } })),
  });
  return new Table({
    width: { size: total, type: WidthType.DXA }, columnWidths: anchos,
    rows: [new TableRow({ tableHeader: true, children: cab.map((c, i) => celda(c, i, true)) }),
           ...filas.map((f) => new TableRow({ cantSplit: true, children: f.map((c, i) => celda(c, i, false)) }))],
  });
}
const ESP = () => new Paragraph({ children: [], spacing: { after: 60 } });
const SALTO = () => new Paragraph({ children: [new PageBreak()] });

// ---------- contenido ----------
const c = [];

// Portada
c.push(new Paragraph({ children: [], spacing: { before: 2400 } }));
c.push(new Paragraph({ alignment: AlignmentType.LEFT, children: [new TextRun({ text: "Inventario Cooporativo", font: FUENTE, size: 56, bold: true, color: AZUL })] }));
c.push(new Paragraph({ children: [new TextRun({ text: "Manual de instalación del servidor y de los recolectores", font: FUENTE, size: 32, color: "404040" })], spacing: { after: 400 } }));
c.push(new Paragraph({ border: { bottom: { style: BorderStyle.SINGLE, size: 12, color: AZUL, space: 4 } }, children: [] }));
c.push(P("Herramienta interna de Sistemas para consultar la cobertura de equipos (AD, vCenter, SentinelOne, Patch Manager, Checkmk/Nagios y Veeam ONE)."));
c.push(TABLA(["Dato", "Valor"], [
  ["Versión de la aplicación", "0.30.0"],
  ["Fecha", "23/12/2026"],
  ["Repositorio", "GitHub privado Thecold78/Inventario_Cooporativo"],
  ["Documentos relacionados (en el repositorio)", "docs/SERVIDOR.md, docs/CONECTORES.md, docs/ACCESOS.md"],
  ["Clasificación", "Uso interno – Sistemas. No contiene datos de equipos ni credenciales."],
], [3600, 6038]));
c.push(SALTO());

// 1
c.push(H1("1. Qué se va a instalar y cómo funciona"));
c.push(P("La aplicación se publica en una máquina virtual (VM) Windows del dominio para que los colegas de Sistemas la consulten desde el navegador con su usuario de Windows. Todos los días, una tarea programada trae los datos de cada consola y la aplicación los importa. La VM **no tiene salida a Internet** (salvo una regla hacia la consola de SentinelOne): todo el software se instala desde un **paquete de instalación** armado en la PC de desarrollo."));
c.push(TABLA(["Componente", "Qué hace"], [
  ["Navegador del colega", "Entra a https://inventario.vital.com.ar con su sesión de Windows (no hay contraseñas nuevas)."],
  ["IIS (en la VM)", "Portero: pone HTTPS, reconoce al usuario de Windows y le pasa la petición a la aplicación. No ejecuta la aplicación."],
  ["Aplicación Inventario (en la VM)", "Corre como servicio en 127.0.0.1:8001 (sólo accesible a través de IIS). Decide el perfil de cada persona y muestra los datos."],
  ["Base de datos (en la VM)", "Archivo SQLite en la carpeta DATABASE. Guarda inventario, acciones, registro de bajas, accesos, logo."],
  ["Recolectores (en la VM)", "Un script por aplicación. Leen cada consola con cuentas de sólo lectura y dejan los archivos en la carpeta raw."],
  ["Tarea diaria (cuenta gMSA)", "Corre los recolectores (06:30) e importa. No depende de ninguna persona."],
], [3000, 6638]));
c.push(ESP());
c.push(P("Principios del diseño:"));
c.push(B("**Nada atado a personas:** la tarea corre con una cuenta de servicio administrada (gMSA) y cada consola se lee con un usuario de servicio, no con el de un empleado."));
c.push(B("**Sólo lectura:** ninguna cuenta puede modificar nada en las consolas."));
c.push(B("**Credenciales cifradas en la VM:** nunca en GitHub ni en archivos de configuración."));
c.push(B("**Independencia:** si una consola falla, las demás se actualizan igual y la aplicación conserva el último dato bueno."));

// 2
c.push(SALTO());
c.push(H1("2. Requerimientos técnicos (pedido a Infraestructura)"));
c.push(H2("2.1 Máquina virtual"));
c.push(TABLA(["Recurso", "Pedido", "Para qué"], [
  ["Sistema operativo", "Windows Server 2019 o 2022 (Standard), unido al dominio VITAL", "La cuenta gMSA sólo funciona en un servidor del dominio"],
  ["CPU", "2 vCPU", "Carga baja: importación y consultas de pocos usuarios"],
  ["Memoria", "4 GB", "Aplicación, IIS y recolección"],
  ["Disco", "60 GB (sistema y aplicación)", "La carpeta de la aplicación ocupa pocos GB por años"],
  ["Nombre de la VM", "Sugerido: INVENTARIO", "—"],
  ["Nombre DNS", "inventario.vital.com.ar → IP de la VM", "Dirección con la que entran los colegas"],
  ["Certificado", "Emitido por la CA interna para inventario.vital.com.ar, instalado en Equipo local → Personal", "HTTPS"],
  ["Backup", "Incluir la carpeta de la aplicación (en especial DATABASE y recolectores\\secretos) en Veeam", "Registro de bajas, acciones, estados y accesos sólo existen ahí"],
], [2100, 4000, 3538]));

c.push(H2("2.2 Software: viaja en el paquete de instalación"));
c.push(P("No hay que pedir que se instale nada a mano: el **paquete completo** trae todo y el instalador (`INSTALAR.cmd`) lo instala en orden, sin Internet."));
c.push(TABLA(["Software", "Versión", "Cómo llega", "Para qué"], [
  ["Python (64 bits)", "3.13", "Instalador oficial dentro del paquete; se instala para todos los usuarios", "Ejecuta la aplicación y la importación"],
  ["Paquetes de Python", "Versiones fijas probadas (APP\\requirements-servidor.txt)", "Carpeta wheels del paquete", "fastapi, uvicorn, jinja2, openpyxl y sus dependencias"],
  ["IIS (Web-Server, Web-Windows-Auth, Web-Url-Auth, Web-Mgmt-Console)", "Incluido en Windows Server", "Lo activa el instalador", "Publicar la aplicación con HTTPS y autenticación de Windows"],
  ["URL Rewrite", "2.1", "Instalador oficial de Microsoft dentro del paquete", "Reenviar las peticiones de IIS a la aplicación"],
  ["Application Request Routing (ARR)", "3.0", "Instalador oficial de Microsoft dentro del paquete", "IIS como proxy inverso"],
  ["Módulo de AD para PowerShell", "RSAT-AD-PowerShell", "Lo activa el instalador (viene con Windows Server)", "Recolector de AD y gMSA"],
  ["VMware PowerCLI", "Actual al armar el paquete", "Carpeta modulos del paquete", "Recolector de vCenter"],
  ["Windows PowerShell", "5.1", "Incluido en Windows", "Recolectores y scripts"],
], [2650, 1700, 2600, 2688]));
c.push(NOTA("No hace falta SQL Server ni Git: la base es un archivo SQLite que maneja la propia aplicación y el código llega en el paquete."));

c.push(H2("2.3 Cuentas y grupos"));
c.push(TABLA(["Qué", "Detalle", "Para qué"], [
  ["Cuenta de servicio administrada (gMSA)", "svc-inventario$, autorizada para la VM (PrincipalsAllowedToRetrieveManagedPassword)", "Corre la aplicación y la tarea diaria. Nadie conoce su contraseña: AD la genera y la cambia sola"],
  ["Grupo administrador", "Seguridad_IT_GR (ya existe)", "Administradores de respaldo de la aplicación"],
  ["Usuario de servicio de vCenter", "Rol Read-only en la raíz de vCenter", "Recolector de vCenter"],
  ["Usuario de servicio de SentinelOne", "Rol Viewer, con token de API (anotar vencimiento)", "Recolector de SentinelOne"],
  ["Usuario técnico de Patch Manager Plus", "Sólo lectura", "Recolector de Patch Manager"],
  ["Usuario de automatización de Checkmk", "Rol que sólo vea hosts, con su automation secret", "Recolector de Checkmk/Nagios"],
  ["Carpeta compartida de reportes de Veeam ONE", "Veeam ONE escribe; svc-inventario$ sólo lee", "Recolector de Veeam ONE"],
], [2700, 3700, 3238]));
c.push(P("Comandos de referencia para crear la gMSA (administrador del dominio):"));
c.push(...CODIGO([
  "# Sólo si el dominio nunca usó gMSA:",
  "Add-KdsRootKey -EffectiveImmediately",
  "",
  "New-ADServiceAccount -Name svc-inventario -DNSHostName svc-inventario.vital.com.ar `",
  "    -PrincipalsAllowedToRetrieveManagedPassword \"INVENTARIO$\"",
  "",
  "# En la VM:",
  "Install-WindowsFeature RSAT-AD-PowerShell",
  "Install-ADServiceAccount svc-inventario",
  "Test-ADServiceAccount svc-inventario     # debe responder True",
]));

c.push(H2("2.4 Red y firewall"));
c.push(P("**Conexiones entrantes a la VM:**"));
c.push(TABLA(["Origen", "Puerto", "Para"], [
  ["Red interna (PCs de los usuarios)", "TCP 443", "Acceso a la aplicación por HTTPS"],
  ["Red interna (opcional)", "TCP 80", "Redirigir http a https"],
], [3600, 1600, 4438]));
c.push(ESP());
c.push(P("**Conexiones salientes desde la VM** (ninguna consola se conecta a la VM: la VM va a buscar los datos):"));
c.push(TABLA(["Destino", "Puerto", "Para"], [
  ["Controladores de dominio", "TCP 9389 (AD Web Services)", "Recolector de AD (Get-ADComputer)"],
  ["Controladores de dominio", "Kerberos/LDAP habituales del dominio", "gMSA, autenticación de usuarios y consulta de grupos"],
  ["vCenter", "TCP 443", "Recolector de vCenter (PowerCLI)"],
  ["Consola de SentinelOne (la dirección exacta de la consola)", "TCP 443 — única salida a Internet (por el proxy si lo hay)", "API de agentes"],
  ["Servidor de Patch Manager Plus", "TCP 8383 (HTTPS) u 8020 (HTTP)", "API de equipos"],
  ["Servidor Checkmk", "TCP 443 u 80", "Exportación de la vista de hosts"],
  ["Carpeta compartida de reportes de Veeam ONE", "TCP 445 (SMB)", "Copiar los reportes programados"],
  ["Internet (cualquier otro destino)", "Bloqueado", "No hace falta: el software llega en el paquete"],
], [3500, 2700, 3438]));

c.push(H2("2.5 Cómo llega el software a la VM: el paquete"));
c.push(P("En la PC de desarrollo (que tiene Internet) se arma el paquete con un comando. Queda en `paquetes\\` como un `.zip` de unos 100 a 200 MB que se copia a la VM como lo permita Infraestructura (por ejemplo, una carpeta compartida)."));
c.push(...CODIGO([
  "cd D:\\Inventario_cooporativo",
  ".\\inventario.ps1 paquete                 # completo: primera instalación",
  ".\\inventario.ps1 paquete actualizacion   # liviano: para actualizar después",
]));
c.push(TABLA(["Contenido del paquete", "Para qué"], [
  ["Aplicación, recolectores, scripts y documentación", "El programa. Sólo archivos versionados: nunca datos, credenciales ni configuración local."],
  ["config.ejemplo.json", "La configuración del servidor se crea a partir de él y nunca se pisa al actualizar."],
  ["wheels", "Paquetes de Python en las versiones exactas probadas."],
  ["instaladores (sólo completo)", "Python 3.13, URL Rewrite 2.1 y ARR 3.0 (oficiales)."],
  ["modulos (sólo completo)", "VMware PowerCLI."],
  ["INSTALAR.cmd y PAQUETE.txt", "El instalador, y la versión y fecha del paquete."],
], [3600, 6038]));
c.push(NOTA("Los instaladores se bajan una sola vez y quedan guardados en `paquetes\\instaladores`. Si alguna descarga falla, el comando indica de qué página oficial bajarla y dónde dejarla."));
c.push(H2("2.6 Lista de verificación del pedido"));
c.push(TABLA(["#", "Pedido", "Responsable", "Listo"], [
  ["1", "VM Windows Server 2019/2022 en el dominio (2 vCPU, 4 GB, 60 GB)", "Infraestructura", "☐"],
  ["2", "Nombre DNS inventario.vital.com.ar", "Infraestructura", "☐"],
  ["3", "Certificado de la CA interna instalado en la VM", "Infraestructura", "☐"],
  ["4", "gMSA svc-inventario$ autorizada e instalada en la VM", "Infraestructura", "☐"],
  ["5", "Copiar el paquete de instalación a la VM (carpeta compartida u otro medio)", "Infraestructura", "☐"],
  ["6", "Firewall: entrante 443; salientes de la tabla 2.4 (única salida a Internet: consola de SentinelOne)", "Redes / Seguridad", "☐"],
  ["7", "Usuarios de servicio: vCenter, SentinelOne, Patch Manager, Checkmk", "Dueños de cada consola", "☐"],
  ["8", "Veeam ONE resincronizado y 4 reportes programados a carpeta compartida", "Backup", "☐"],
  ["9", "Backup de la carpeta de la aplicación", "Backup", "☐"],
  ["10", "Armar el paquete completo (.\\inventario.ps1 paquete)", "Sistemas", "☐"],
], [500, 5600, 2538, 1000]));

// 3
c.push(H1("3. Instalación de la aplicación en la VM"));
c.push(P("Se hace una sola vez, como administrador de la VM, sin Internet."));
c.push(H2("3.1 Ejecutar el instalador"));
c.push(...N([
  "Copiar el paquete completo (`Inventario_<versión>_completo.zip`) a la VM y descomprimirlo, por ejemplo en `C:\\Temp\\Inventario`.",
  "Clic derecho en **INSTALAR.cmd → Ejecutar como administrador**.",
  "Responder: carpeta de la aplicación (por defecto `D:\\Inventario_cooporativo`), cuenta gMSA, nombre del sitio y certificado (el instalador lista los del equipo para elegir).",
]));
c.push(H2("3.2 Qué hace el instalador"));
c.push(P("En este orden, salteando lo que ya esté instalado (se puede volver a ejecutar sin problema):"));
c.push(...N([
  "Instala **Python 3.13** para todos los usuarios.",
  "Activa los roles de **IIS** (con autenticación de Windows) y el **módulo de AD** para PowerShell.",
  "Instala **URL Rewrite 2.1** y **Application Request Routing 3.0**.",
  "Instala **VMware PowerCLI**.",
  "Copia la **aplicación** y crea `config.json` y `recolectores.json` a partir de los ejemplos.",
  "Verifica que la **gMSA** se pueda usar en el servidor (si no, se detiene y explica qué pedir).",
  "Deja la aplicación como **servicio** con la gMSA (arranca con el servidor y se reinicia si se cae).",
  "Publica el **sitio https** en IIS con autenticación de Windows.",
  "Registra la **tarea diaria de recolección** (06:30).",
]));
c.push(P("Registro de la instalación: `servidor\\inventario_instalacion_*.log` dentro de la carpeta de la aplicación."));
c.push(NOTA("Si el navegador pide usuario y contraseña, agregar el sitio a la zona \"Intranet local\" por GPO."));
c.push(H2("3.3 Actualizar y volver atrás"));
c.push(P("Para una versión nueva, en la PC: `.\\inventario.ps1 paquete actualizacion`; en la VM, con el zip copiado:"));
c.push(...CODIGO([".\\servidor\\actualizar.ps1 -Paquete C:\\Temp\\Inventario_<versión>_actualizacion.zip"]));
c.push(P("Detiene la aplicación, guarda una copia del código y de la base en `versiones`, copia el código nuevo **sin tocar** la base, raw, config.json, recolectores.json, las credenciales ni los registros, instala los paquetes de Python y verifica que la aplicación responda con la versión nueva. **Si no arranca, vuelve sola a la anterior.** Guarda las últimas 5 copias."));
c.push(...CODIGO([
  ".\\servidor\\volver_version.ps1                                 # lista las copias",
  ".\\servidor\\volver_version.ps1 -Copia <nombre>                 # vuelve el código",
  ".\\servidor\\volver_version.ps1 -Copia <nombre> -ConBase        # también la base",
]));
c.push(H2("3.4 Pasar los datos actuales (opcional)"));
c.push(P("Para conservar acciones, registro de bajas, sucursales, soporte, estados declarados y logo: detener la aplicación en la VM (`Stop-ScheduledTask \"Inventario Cooporativo - aplicacion\"`), copiar la carpeta `DATABASE` de la PC a la VM y volver a iniciarla (`Start-ScheduledTask ...`)."));
c.push(H2("3.5 Primer ingreso y accesos"));
c.push(...N([
  "Un miembro de **Seguridad_IT_GR** entra a https://inventario.vital.com.ar: entra como Administrador.",
  "En **Configuración → Accesos** carga los grupos de AD con su perfil (por ejemplo, Soporte como Gestión y Sistemas como Consulta).",
  "Con **Probar un usuario** verifica a una persona de cada grupo.",
]));

// 4
c.push(H1("4. Perfiles y accesos"));
c.push(TABLA(["Perfil", "Qué puede hacer"], [
  ["Consulta", "Ver todas las pantallas y exportar CSV."],
  ["Gestión", "Además: registrar acciones, bajas y estados declarados; editar sucursales, soporte y licencias; importar."],
  ["Administrador", "Además: manejar la Configuración (accesos y logo)."],
], [2000, 7638]));
c.push(ESP());
c.push(B("**Administradores de respaldo:** definidos en `config.json` (sección servidor → administradores_respaldo). Inicial: grupo **Seguridad_IT_GR**. Siempre son Administrador; sólo se cambian editando ese archivo en la VM y reiniciando la aplicación."));
c.push(B("**Resto de los accesos:** desde la aplicación, Configuración → Accesos (grupos de AD o usuarios, verificados en AD). Si una persona entra por varias vías vale el perfil más alto; si no entra por ninguna, no tiene acceso."));
c.push(B("**Resguardos:** nadie puede quitarse a sí mismo el perfil de Administrador; si AD no responde, los grupos no cuentan (nunca se da más permiso por un error); hay historial permanente de cambios de accesos."));
c.push(B("**Autoría:** el responsable de todo lo que se registra es el usuario que entró; no se puede escribir otro nombre."));
c.push(B("Los cambios de membresía en AD pueden tardar hasta 10 minutos en reflejarse; los cambios en la pantalla Accesos valen enseguida."));

// 5
c.push(H1("5. Recolectores: funcionamiento general"));
c.push(P("Cada aplicación tiene su propio recolector en la carpeta `recolectores`. Un recolector se conecta a la consola, trae los datos y deja el archivo en `raw` **con las mismas columnas que la exportación manual**: la aplicación los lee igual que hoy."));
c.push(TABLA(["Recolector", "Archivo en raw", "Identidad", "Credencial guardada"], [
  ["ad.ps1", "Active_Directory.csv", "gMSA de la tarea", "No necesita"],
  ["vcenter.ps1", "Vcenter.csv", "Usuario de servicio Read-only", "vcenter"],
  ["sentinelone.ps1", "SentinelOne.csv", "Usuario de servicio Viewer (token)", "sentinelone"],
  ["patchmanager.ps1", "PatchManager.csv", "Usuario técnico de sólo lectura", "patchmanager"],
  ["checkmk.ps1", "nagios.csv", "Usuario de automatización", "checkmk"],
  ["veeam.ps1", "Protected_VMs.xlsx y reportes de historia", "gMSA (lectura de carpeta)", "No necesita"],
], [2000, 2900, 2900, 1838]));

c.push(H2("5.1 Configuración: recolectores.json"));
c.push(P("Se copia `recolectores\\recolectores.ejemplo.json` como `recolectores\\recolectores.json` y se completan las direcciones. Este archivo no se sube a GitHub y **no lleva credenciales**. Cada fuente se activa con `\"habilitado\": true` cuando está probada. El valor `minimo` es la cantidad mínima de filas para aceptar una bajada: protege contra respuestas vacías o cortadas."));
c.push(...CODIGO([
  "{",
  "  \"carpeta_raw\": \"D:\\\\Inventario_cooporativo\\\\raw\",",
  "  \"python\": \"python\",",
  "  \"ad\": { \"habilitado\": true, \"minimo\": 200 },",
  "  \"vcenter\": { \"habilitado\": false,",
  "               \"servidor\": \"vcenter.vital.com.ar\", \"minimo\": 50 },",
  "  \"sentinelone\": { \"habilitado\": false,",
  "               \"consola\": \"https://EMPRESA.sentinelone.net\", \"minimo\": 200 },",
  "  \"patchmanager\": { \"habilitado\": false,",
  "               \"servidor\": \"https://SERVIDOR-PATCH:8383\", \"minimo\": 200 },",
  "  \"checkmk\": { \"habilitado\": false, \"servidor\": \"https://SERVIDOR-CHECKMK\",",
  "               \"sitio\": \"SITIO\", \"vista\": \"allhosts\" },",
  "  \"veeam\": { \"habilitado\": false,",
  "               \"carpeta\": \"\\\\\\\\SERVIDOR\\\\ReportesVeeam\", \"horas_maximas\": 36 }",
  "}",
]));

c.push(H2("5.2 Credenciales"));
c.push(P("Las carga un administrador en la VM. El valor no se muestra al escribirlo y queda cifrado con la clave de esa máquina (no sirve copiado a otra PC). La carpeta `recolectores\\secretos` queda con permisos sólo para administradores, SYSTEM y la gMSA."));
c.push(...CODIGO([
  ".\\inventario.ps1 secreto vcenter",
  ".\\inventario.ps1 secreto sentinelone     # usuario: token  /  valor: el token de API",
  ".\\inventario.ps1 secreto patchmanager",
  ".\\inventario.ps1 secreto checkmk",
]));

c.push(H2("5.3 Tarea diaria"));
c.push(P("La registra `INSTALAR.cmd`. Para volver a registrarla o cambiar la hora:"));
c.push(...CODIGO([".\\recolectores\\instalar_tarea.ps1 -Cuenta 'VITAL\\svc-inventario$' -Hora 06:30"]));
c.push(P("Todos los días corre los recolectores habilitados e importa. Cada fuente corre en un proceso aparte: si una falla, las demás siguen y la fallida conserva su archivo anterior."));

c.push(H2("5.4 Comandos útiles"));
c.push(TABLA(["Comando", "Qué hace"], [
  [".\\inventario.ps1 recolectar prueba", "Se conecta a cada fuente habilitada y cuenta, sin escribir en raw"],
  [".\\inventario.ps1 recolectar", "Trae todas las fuentes habilitadas e importa"],
  [".\\inventario.ps1 recolectar ad,checkmk", "Sólo esas fuentes"],
  [".\\recolectores\\<fuente>.ps1 -Prueba", "Prueba una sola fuente sin escribir"],
  [".\\inventario.ps1 secreto <fuente>", "Carga o reemplaza una credencial"],
], [3900, 5738]));
c.push(ESP());
c.push(P("Registro de cada corrida: `recolectores\\registro\\recoleccion_AAAA-MM.log` (líneas OK, AVISO y ERROR por fuente). En la aplicación, el Resumen marca las bajadas con más de 7 días."));

// 6 por aplicación
c.push(H1("6. Recolectores: una sección por aplicación"));
function ficha(titulo, filas, pasos, extra) {
  c.push(H2(titulo));
  c.push(TABLA(["Tema", "Detalle"], filas, [2300, 7338]));
  if (pasos) { c.push(P("**Pasos para activarlo:**", { spacing: { before: 160, after: 80 } })); c.push(...N(pasos)); }
  if (extra) c.push(NOTA(extra));
}
ficha("6.1 Active Directory", [
  ["Qué se pide", "Nada nuevo: usa la gMSA de la tarea. Cualquier cuenta del dominio puede leer los objetos equipo."],
  ["Requisito", "Módulo ActiveDirectory (lo activa el instalador)."],
  ["Qué trae", "Name, Description, OperatingSystem, OperatingSystemVersion, LastLogonDate, Enabled y OU (sin el CN), igual que el script manual."],
  ["Mejora", "La fecha sale siempre como dd/MM/aaaa HH:mm, sin depender del idioma de Windows."],
  ["Para qué la usa la app", "Pertenencia al dominio, OU, cuentas inactivas (más de 90 días) y versión exacta de Windows para el soporte."],
  ["Opciones", "servidor (un controlador de dominio puntual), base_busqueda (limitar a una OU), minimo."],
], ["Dejar `\"habilitado\": true` en la sección ad.", "Probar: `.\\recolectores\\ad.ps1 -Prueba` → \"AD: N equipos\".", "Comparar N con la cantidad del archivo manual."]);
ficha("6.2 vCenter", [
  ["Qué se pide", "Usuario de servicio (por ejemplo svc-inventario@vsphere.local o uno de AD dedicado) con rol Read-only en la raíz de vCenter, propagado. Contraseña que no venza o con fecha de cambio anotada."],
  ["Requisito", "VMware PowerCLI (lo instala el paquete). Si vCenter usa certificado interno, instalar su CA en la VM."],
  ["Qué trae", "Las columnas de la pestaña vInfo de RVTools que usa la app: VM, Powerstate, Template, SRM Placeholder, DNS Name, IP, PowerOn, Creation date, Heartbeat, SMBIOS UUID, sistema operativo, Annotation, Datacenter, Cluster, Host, Folder y los atributos Ambiente, Función y Job BKP."],
  ["Para qué la usa la app", "Qué es virtual, si está encendida (a las apagadas no se les exige controles), cruce con SentinelOne por UUID y con Veeam por nombre."],
], ["Completar servidor en la sección vcenter.", "Cargar la credencial: `.\\inventario.ps1 secreto vcenter`.", "Probar: `.\\recolectores\\vcenter.ps1 -Prueba` y comparar la cantidad de VMs.", "Habilitar."]);
ficha("6.3 SentinelOne", [
  ["Qué se pide", "Usuario de servicio de la consola (Settings → Users → Service Users), rol Viewer, con token de API. Anotar la fecha de vencimiento del token."],
  ["Qué trae", "API v2.1 de agentes, de a 1000, convertida a las columnas de la exportación: Endpoint Name, Agent UUID, Last Active (hora local), Serial Number, OS, Domain, Site, Group, IP, Network Status, Is Uninstalled, Decommissioned, Last Logged In User, Agent Version y otras."],
  ["Para qué la usa la app", "EDR instalado y reportando, último usuario, IP para la sucursal, serie para detectar reinstalados y licencias."],
  ["A verificar", "Que la cantidad coincida con la consola, incluidos los agentes dados de baja (decommissioned). Si faltan, agregar el filtro correspondiente en la opción filtro."],
], ["Completar consola en la sección sentinelone.", "Cargar la credencial: `.\\inventario.ps1 secreto sentinelone` (usuario: token).", "Probar: `.\\recolectores\\sentinelone.ps1 -Prueba`.", "Habilitar."], "El token vence en la fecha elegida al crearlo: renovarlo antes. Si vence, ese día la fuente queda en ERROR en el registro y la aplicación marca la bajada como vieja.");
ficha("6.4 Patch Manager Plus", [
  ["Qué se pide", "Usuario técnico de sólo lectura en la consola (no una persona), o una clave de API si la versión lo permite. Si es de AD, completar dominio."],
  ["Qué trae", "API som/computers, de a 1000, convertida a: Nombre del equipo, Estado del agente, Hora del último contacto, Nombre del dominio, Sistema operativo, Dirección IP, Versión del agente, Oficina remota."],
  ["Para qué la usa la app", "Agente de parches instalado y reportando, y licencias."],
  ["Importante", "Los nombres de los campos de la API cambian según la versión. Antes de habilitarlo hay que correr el modo -Explorar, que muestra sólo los nombres de los campos (sin datos), para confirmar el mapeo."],
], ["Completar servidor en la sección patchmanager.", "Cargar la credencial: `.\\inventario.ps1 secreto patchmanager`.", "Correr `.\\recolectores\\patchmanager.ps1 -Explorar` y enviar la lista de campos a Sistemas para confirmar el mapeo.", "Probar: `-Prueba` y comparar la cantidad con la consola.", "Habilitar."], "Si hay equipos sin nombre, el recolector se detiene y no reemplaza el archivo bueno.");
ficha("6.5 Checkmk / Nagios", [
  ["Qué se pide", "Usuario de automatización de Checkmk con \"automation secret\" y un rol que sólo vea hosts."],
  ["Qué trae", "La misma vista de hosts que hoy se exporta a mano, en CSV, sin límite de filas (host, host_state, sitealias, servicios). El secreto viaja en la cabecera, no en la dirección."],
  ["Para qué la usa la app", "Qué equipos están monitoreados (control de alerta)."],
  ["Opciones", "vista (si hoy se usa otra, ver su nombre en la URL al exportarla); autenticacion \"url\" sólo para versiones viejas."],
], ["Completar servidor y sitio en la sección checkmk.", "Cargar la credencial: `.\\inventario.ps1 secreto checkmk`.", "Probar: `.\\recolectores\\checkmk.ps1 -Prueba` → \"Checkmk: N filas\".", "Habilitar."], "Si devuelve una página en lugar del CSV, el usuario o el secreto están mal.");
ficha("6.6 Veeam ONE", [
  ["Qué se pide", "Que Backup resincronice Veeam ONE con el servidor de backup actual y programe 4 reportes con \"Save to a folder\" en una carpeta compartida, todos los días, formato Excel."],
  ["Reportes", "Protected VMs; Workload Protection History, Job History y Agent Backup Job and Policy History con período Past 30 days. No el de Microsoft 365."],
  ["Permisos", "El servicio de reportes de Veeam ONE escribe en la carpeta; svc-inventario$ sólo lee."],
  ["Qué hace el recolector", "Toma el más nuevo de cada reporte (también en subcarpetas), lo copia a raw con nombre fijo y avisa si tiene más de 36 horas."],
  ["Para qué la usa la app", "Módulo de Backup: estado, último punto de restauración e historia."],
], ["Completar carpeta en la sección veeam.", "Probar: `.\\recolectores\\veeam.ps1 -Prueba` → lista qué archivo tomaría.", "Habilitar."]);

// 7
c.push(SALTO());
c.push(H1("7. Operación y solución de problemas"));
c.push(TABLA(["Tarea / síntoma", "Qué hacer"], [
  ["Dar acceso a un colega", "Un Administrador: Configuración → Accesos, o agregar a la persona a un grupo de AD que ya tenga acceso (hasta 10 minutos)."],
  ["Actualizar la aplicación", "PC: `.\\inventario.ps1 paquete actualizacion`. VM: `.\\servidor\\actualizar.ps1 -Paquete <zip>` (vuelve sola si falla)."],
  ["Volver a una versión anterior", "`.\\servidor\\volver_version.ps1` (lista) y `-Copia <nombre>`."],
  ["La página no abre", "Revisar que corra la tarea \"Inventario Cooporativo - aplicacion\" y el archivo servidor\\app.log."],
  ["\"Sin acceso\" para una persona", "Configuración → Accesos → Probar un usuario: muestra por qué. Cargar el grupo o el usuario."],
  ["Una fuente no se actualiza", "Ver recolectores\\registro: línea ERROR de esa fuente (credencial vencida, consola caída, red). Probar con -Prueba."],
  ["Token de SentinelOne vencido", "Generar uno nuevo para el usuario de servicio y `.\\inventario.ps1 secreto sentinelone`."],
  ["Cambiar administradores de respaldo", "Editar config.json → servidor → administradores_respaldo y reiniciar la aplicación."],
], [3000, 6638]));

// Anexo
c.push(H1("Anexo A. Registro de credenciales (sin secretos)"));
c.push(P("Para saber qué renovar y a quién pedirlo. **No anotar contraseñas ni tokens.**"));
c.push(TABLA(["Fuente", "Cuenta", "Tipo", "Responsable", "Vence", "Cargada el"], [
  ["Active Directory", "svc-inventario$", "gMSA", "", "No vence", "—"],
  ["vCenter", "", "Usuario de servicio, Read-only", "", "", ""],
  ["SentinelOne", "", "Usuario de servicio, Viewer (token)", "", "", ""],
  ["Patch Manager", "", "Usuario técnico, sólo lectura", "", "", ""],
  ["Checkmk", "", "Usuario de automatización", "", "", ""],
  ["Veeam ONE", "(servicio de reportes)", "Reporte programado a carpeta", "", "—", "—"],
], [1500, 1600, 2300, 1600, 1200, 1438]));

// ---------- documento ----------
const doc = new Document({
  creator: "Sistemas", title: "Inventario Cooporativo - Manual de instalación",
  styles: {
    default: { document: { run: { font: FUENTE, size: 21 } } },
    paragraphStyles: [
      { id: "Heading1", name: "Heading 1", basedOn: "Normal", next: "Normal", quickFormat: true,
        run: { font: FUENTE, size: 32, bold: true, color: AZUL }, paragraph: { spacing: { before: 360, after: 160 }, keepNext: true, outlineLevel: 0 } },
      { id: "Heading2", name: "Heading 2", basedOn: "Normal", next: "Normal", quickFormat: true,
        run: { font: FUENTE, size: 26, bold: true, color: "2E75B6" }, paragraph: { spacing: { before: 280, after: 120 }, keepNext: true, outlineLevel: 1 } },
      { id: "Heading3", name: "Heading 3", basedOn: "Normal", next: "Normal", quickFormat: true,
        run: { font: FUENTE, size: 22, bold: true }, paragraph: { spacing: { before: 200, after: 80 }, keepNext: true, outlineLevel: 2 } },
    ],
  },
  numbering: {
    config: [
      { reference: "vinetas", levels: [{ level: 0, format: LevelFormat.BULLET, text: "•", alignment: AlignmentType.LEFT,
          style: { paragraph: { indent: { left: 540, hanging: 270 } } } },
        { level: 1, format: LevelFormat.BULLET, text: "–", alignment: AlignmentType.LEFT, style: { paragraph: { indent: { left: 1080, hanging: 270 } } } }] },
      ...numeraciones.map((ref) => ({ reference: ref, levels: [{ level: 0, format: LevelFormat.DECIMAL, text: "%1.", alignment: AlignmentType.LEFT,
          style: { paragraph: { indent: { left: 540, hanging: 360 } } } }] })),
    ],
  },
  sections: [{
    properties: { page: { size: { width: 11906, height: 16838 }, margin: { top: 1134, bottom: 1134, left: 1134, right: 1134 } } },
    headers: { default: new Header({ children: [new Paragraph({ alignment: AlignmentType.RIGHT,
      children: [new TextRun({ text: "Inventario Cooporativo – Manual de instalación", size: 16, color: "808080" })] })] }) },
    footers: { default: new Footer({ children: [new Paragraph({ alignment: AlignmentType.CENTER,
      children: [new TextRun({ text: "Uso interno – Sistemas · Página ", size: 16, color: "808080" }),
                 new TextRun({ children: [PageNumber.CURRENT], size: 16, color: "808080" })] })] }) },
    children: c,
  }],
});
Packer.toBuffer(doc).then((b) => { fs.writeFileSync(process.argv[2], b); console.log("ok", process.argv[2]); });
