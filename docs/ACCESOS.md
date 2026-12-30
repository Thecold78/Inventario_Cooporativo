# Inventario Cooporativo – accesos y perfiles (modo servidor)

Cuando la aplicación está publicada en el servidor, cada persona entra con su usuario de Windows y la app le asigna
un perfil. En la PC (modo local) no hay usuarios: quien abre la app puede todo.

## Perfiles

| Perfil | Qué puede hacer |
|---|---|
| **Consulta** | Ver todas las pantallas y exportar CSV. |
| **Gestión** | Además: registrar acciones, bajas y estados declarados; importar. |
| **Administrador** | Además: modificar todo lo de **Configuración**: accesos, apariencia (logo y tema), soporte de SO, licencias contratadas, redes y sucursales. |

El control se aplica en **todas las rutas** de la app, no sólo en la pantalla: aunque alguien intente enviar un cambio
que su perfil no permite, se rechaza. El **responsable** de todo lo que se registra es siempre el usuario que entró.

## Quién tiene cada perfil

1. **Administradores de respaldo** – `config.json` → `servidor` → `administradores_respaldo`
   (inicial: grupo **`Seguridad_IT_GR`**). Siempre son Administrador, aunque se borre todo desde la pantalla. Sólo
   se cambian editando `config.json` en el servidor (lo hace quien administra el servidor) y reiniciando la app.
2. **Configuración → Accesos** (en la app, sólo Administrador): grupos de AD o usuarios con un perfil. Se guardan en
   la base (tabla `accesos`).
3. **Compatibilidad**: `grupo_gestion`, `grupo_consulta` y `usuarios_gestion` de `config.json`, si se completaron.

Si una persona entra por más de una vía, **vale el perfil más alto**. Si no entra por ninguna, **no tiene acceso**
(ve "Sin acceso" con su usuario y la indicación de pedirlo a Sistemas).

## Pantalla Accesos (Configuración)

- **Agregar**: tipo (grupo de AD o usuario), nombre tal como está en AD (sin dominio), perfil y una nota opcional.
  Al agregar, la app **verifica que exista en AD**; si no existe, no lo agrega. Si AD no se puede consultar (por
  ejemplo en la PC), lo guarda con un aviso.
- **Cambiar el perfil**: se elige en la lista y se aplica al instante.
- **Quitar**: con confirmación.
- **Probar un usuario**: muestra con qué perfil entraría una persona, por qué grupo o usuario, y sus grupos en AD.
- **Historial de cambios**: quién agregó, cambió o quitó cada acceso y cuándo. No se borra.

## Resguardos

- **Nadie puede quitarse a sí mismo** el perfil de Administrador (ni bajándose el perfil ni quitando la entrada que se
  lo da). Lo tiene que hacer otro administrador.
- Los administradores de respaldo no se pueden quitar desde la pantalla: siempre hay alguien que puede entrar.
- **Si AD no responde**, no cuentan los grupos (sólo los usuarios cargados por nombre): nunca se da más permiso por un error.

## Cómo se resuelven los grupos

La app pide a AD, en una sola consulta, todos los **grupos de seguridad** de la persona, incluidos los anidados
(si `Seguridad_IT_GR` está dentro de otro grupo con acceso, también cuenta). Se recuerdan 10 minutos
(`minutos_cache`): un cambio en la membresía de AD puede tardar hasta 10 minutos; un cambio en la pantalla Accesos
vale enseguida. Los grupos de **distribución** no cuentan (no son de seguridad).

## IIS

IIS sólo verifica que la persona sea un usuario autenticado del dominio y le pasa a la app quién es. La app decide el
perfil o rechaza. Opcionalmente se puede restringir también en IIS a uno o más grupos amplios
(`instalar_iis.ps1 -Grupos 'VITAL\Sistemas'`) como segunda barrera.

## Primer ingreso

1. Un miembro de `Seguridad_IT_GR` entra a `https://inventario.vital.com.ar` → perfil Administrador.
2. En **Configuración → Accesos** carga los grupos: por ejemplo el de Soporte como Gestión y el de Sistemas como Consulta.
3. Con **Probar un usuario** verifica a una persona de cada grupo.
