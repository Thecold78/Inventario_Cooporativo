# Flujo de trabajo: local + GitHub

Igual que SARI. **GitHub (`origin/main`) es la versión de referencia**. `D:\Inventario_cooporativo` es el mismo repositorio, y los cambios se sincronizan con `.\inventario.ps1`.

## Qué se versiona y qué no

| Se sube a GitHub | Queda solo en tu PC (`.gitignore`) |
| --- | --- |
| `APP/`, `tests/`, `docs/`, `*.bat`, `inventario.ps1`, `config.json`, `README.md` | `raw/` (bajadas), `DATABASE/` (base y `.bak`), `diagnostico.txt`, `error_inicio.txt` |

## 1. Convertir `D:\Inventario_cooporativo` en el repositorio (una sola vez)

```powershell
cd D:\Inventario_cooporativo
git init
git remote add origin https://github.com/Thecold78/Inventario_Cooporativo.git
git fetch origin
git checkout -f -B main origin/main
```

`-f` reemplaza los archivos de código por los del repositorio. **No toca** `raw\` ni `DATABASE\`, porque no están versionados.

Comprobá: `.\inventario.ps1 estado` debe mostrar la versión y "Commits por bajar de GitHub: 0".

## 2. Uso diario

```powershell
cd D:\Inventario_cooporativo
.\inventario.ps1 estado                  # versión, rama y diferencias con GitHub
.\inventario.ps1 actualizar              # baja lo nuevo (si Claude subió cambios)
.\inventario.ps1 iniciar                 # arranca la aplicación
.\inventario.ps1 probar                  # pruebas automáticas (datos ficticios)
.\inventario.ps1 guardar "mensaje"       # prueba + commit + sube a GitHub
```

## 3. Versiones

```powershell
.\inventario.ps1 version 0.3.0 "mensaje"   # cambia VERSION, prueba, commit, etiqueta v0.3.0 y sube
.\inventario.ps1 restaurar v0.2.0          # vuelve el código a esa versión (no toca raw ni DATABASE)
```

Convención: `0.2.x` correcciones, `0.3.0` funciones nuevas. La versión está en `APP/db.py` y se ve abajo a la izquierda en la aplicación.

## 4. Cuando Claude hace cambios

**Directiva (18/12/2026): todo cambio se mide en el impacto global del proyecto**, no solo en el módulo que se toca.
Antes de subir, Claude revisa y prueba:
- Todas las pantallas abren (prueba automática por HTTP de cada página y de los CSV).
- Todos los lugares que usan lo que cambió: nombres de fuentes, columnas de la base, configuración, filtros, hallazgos, exportaciones, menús y botones.
- La importación completa con todas las bajadas en `raw`, incluidos archivos vacíos, ignorados o con formato distinto.
- Una base de una versión anterior (que se actualice sola, sin perder datos locales: estados declarados, acciones, licencias, historia).
- Si algo no se pudo verificar, se avisa explícitamente al entregar.

1. Claude prueba con datos ficticios y sube a GitHub.
2. Vos corrés `.\inventario.ps1 actualizar` y después `.\inventario.ps1 iniciar`.
3. Verificás la versión abajo a la izquierda y presionás **Importar ahora** si el cambio afecta los cálculos.

## 5. Problemas comunes

- **"No se puede ejecutar scripts"**: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.
- **Falta una librería** (`No module named ...`): `instalar_requisitos.bat`.
