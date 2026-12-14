# Supabase/PostGIS — configuración mínima

La versión online usa **una sola conexión** desde Streamlit a Supabase/PostgreSQL.

## 1. Crear el proyecto

Crear un proyecto en Supabase y guardar la contraseña de base de datos.

En **Connect**, copiar la URI del pooler PostgreSQL disponible para el proyecto.

## 2. Generar primero el dataset regional

```powershell
pip install -r requirements-etl.txt
python scripts/gee_export_viirs.py --project iluminacioninacap --authenticate
```

Debe aparecer:

```text
data/viirs_coquimbo.csv
```

## 3. Preparar y cargar la base

```powershell
$env:DATABASE_URL="postgresql://..."
python scripts/load_to_postgis.py --init-schema --csv data/viirs_coquimbo.csv
python scripts/check_database.py
```

La carga crea las observaciones territoriales una sola vez y genera features zona-sitio para el catálogo de observatorios. Si el CSV fue generado con los perfiles NASADEM, también carga la altura de barrera topográfica por trayectoria; la app no consulta Earth Engine en tiempo de uso.

Si Supabase rechazara la creación de extensiones/tablas desde la conexión, ejecutar `sql/schema.sql` una vez en **SQL Editor** y repetir el comando sin `--init-schema`.

## 4. Conectar Streamlit Cloud

En la app desplegada: **Settings → Secrets** y agregar:

```toml
DATABASE_URL = "postgresql://..."
```

Después reiniciar la app. En la barra lateral debe aparecer:

```text
Datos: PostgreSQL/PostGIS
```

El selector de sitio debería ofrecer Cerro Tololo, Gemini South/Cerro Pachón, La Silla, Mamalluca, Collowara y Cruz del Sur.

## Seguridad

- La URI solo se guarda en Streamlit Secrets y en una variable temporal local.
- No subir credenciales reales al repositorio.
- La app usa una sola credencial para mantener el proyecto manejable.
- El CSV queda como contingencia.


## Resolución territorial

La carga final espera por defecto una grilla regional de **5×5 km (25 km²)**. El ETL y el cargador aceptan `--cell-km` si se requiere otra resolución.
