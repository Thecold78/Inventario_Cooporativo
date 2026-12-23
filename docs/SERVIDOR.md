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

| # | Pedido | Detalle |
|---|---|---|
| 1 | **VM Windows Server 2019/2022** unida al dominio | 2 vCPU, 4 GB RAM, 60 GB. Nombre sugerido: `INVENTARIO` |
| 2 | **Nombre DNS** | ej. `inventario.vital.com.ar` apuntando a la VM |
| 3 | **Certificado** de la CA interna para ese nombre | Instalado en *Equipo local → Personal* de la VM |
| 4 | **Grupos de AD** | `GG-Inventario-Consulta` (ven y exportan) y `GG-Inventario-Gestion` (además registran y modifican) |
| 5 | **gMSA** `svc-inventario$` autorizada para la VM | Corre la app y la recolección (ver `docs/CONECTORES.md`, punto 0) |
| 6 | **Software en la VM** | Python 3.11+ *para todos los usuarios* (con "Add to PATH"), Git, URL Rewrite 2.1 y Application Request Routing 3.0 (descargas de Microsoft), módulo AD (`RSAT-AD-PowerShell`), PowerCLI |
| 7 | **Firewall** | Entrante: TCP 443 desde la red interna (y 80 si se quiere redirigir). Salientes: los de `docs/CONECTORES.md` |
| 8 | **Backup** | La carpeta de la app (sobre todo `DATABASE\`) en el backup de Veeam |
| 9 | **GPO (opcional)** | Agregar `https://inventario.vital.com.ar` a la zona *Intranet local* para que el navegador entre sin pedir usuario |

## 2. Instalación (administrador de la VM)

**Acceso de la VM a GitHub (sin depender de una persona):** el repositorio es privado. En la VM no se usa la cuenta
de GitHub de nadie: se crea una **clave de despliegue de sólo lectura** (*deploy key*) para este repositorio
(GitHub → repositorio → Settings → Deploy keys → Add, sin "Allow write access") con una clave SSH generada en la VM
(`ssh-keygen -t ed25519`). Así la VM sólo puede *leer* este repositorio. A futuro conviene que el repositorio pase a
una organización de GitHub de la empresa, para que tampoco dependa de una cuenta personal.

```powershell
# 1) La app (mismo repositorio que en la PC), con la clave de despliegue
git clone git@github.com:Thecold78/Inventario_Cooporativo.git D:\Inventario_cooporativo
cd D:\Inventario_cooporativo

# 2) La app como servicio con la gMSA (arranca con el servidor, se reinicia si se cae)
.\servidor\instalar_servicio.ps1 -Cuenta 'VITAL\svc-inventario$'

# 3) IIS: HTTPS, usuario de Windows y grupos autorizados
.\servidor\instalar_iis.ps1 -Nombre inventario.vital.com.ar -Certificado <huella del certificado> `
    -Grupos 'VITAL\GG-Inventario-Consulta','VITAL\GG-Inventario-Gestion'

# 4) Recolección diaria (docs/CONECTORES.md)
copy recolectores\recolectores.ejemplo.json recolectores\recolectores.json   # completar
.\recolectores\instalar_tarea.ps1 -Cuenta 'VITAL\svc-inventario$' -Hora 06:30
```

Los datos actuales (base con acciones, bajas, sucursales, soporte, estados declarados) se pasan copiando la carpeta
`DATABASE\` de la PC a la VM con la app detenida (`Stop-ScheduledTask "Inventario Cooporativo - aplicacion"`).

## 3. Cómo funciona la seguridad

- **IIS** pide el usuario de Windows (Kerberos/NTLM, sin contraseñas nuevas) y sólo deja pasar a los dos grupos.
- IIS le pasa a la app quién es en la cabecera `X-Inventario-Usuario`. La regla la **pisa siempre**: un navegador
  no puede hacerse pasar por otro usuario. La app escucha sólo en `127.0.0.1`: no se puede entrar salteando IIS.
- La app averigua el perfil consultando a AD si el usuario está en `GG-Inventario-Gestion` (incluye grupos anidados;
  se recuerda 10 minutos). Si AD no responde, entra como **Consulta**: nunca se da más permiso por un error.
- **Consulta**: ve todas las pantallas y exporta CSV. No ve botones de guardar/registrar y, aunque intente enviar
  algo, la app lo rechaza (control en todas las rutas, no sólo en pantalla).
- **Gestión**: además registra acciones, bajas y estados, edita sucursales, soporte y licencias, e importa.
- El **responsable** de todo lo que se registra es el usuario que entró (`VITAL\usuario`): no se puede escribir otro
  nombre. El Registro de bajas y los historiales quedan con autoría confiable.
- Sin botón "Cerrar aplicación": nadie puede apagarla desde el navegador.

## 4. Operación

| Tarea | Cómo |
|---|---|
| Dar acceso a un colega | Agregarlo a `GG-Inventario-Consulta` o `GG-Inventario-Gestion` (toma efecto en hasta 10 minutos) |
| Actualizar a una versión nueva | `.\inventario.ps1 actualizar` y reiniciar: `Stop-ScheduledTask "Inventario Cooporativo - aplicacion"; Start-ScheduledTask "Inventario Cooporativo - aplicacion"` |
| Volver a una versión anterior | `.\inventario.ps1 restaurar <commit>` y reiniciar |
| Ver errores de la app | `servidor\app.log` |
| Ver la recolección diaria | `recolectores\registro\recoleccion_AAAA-MM.log` y el Resumen (bajadas viejas) |
| Cambiar grupos o perfiles | `config.json` → `servidor` (`grupo_gestion`, `grupo_consulta`, `usuarios_gestion`) y reiniciar |

## 5. Varios usuarios a la vez

La base (SQLite) está en modo WAL: se puede consultar mientras otro importa. Sólo se importa de a una vez (si dos
personas tocan "Importar ahora", la segunda espera el resultado). Para el volumen de un equipo de Sistemas
(decenas de usuarios, miles de equipos) alcanza; si algún día fuera mucho más, se pasa la base a SQL Server.
