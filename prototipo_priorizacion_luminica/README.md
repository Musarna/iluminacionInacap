# Priorización territorial de mitigación lumínica

Aplicación Streamlit para priorizar zonas de la Región de Coquimbo según el beneficio relativo esperado de reducir su emisión nocturna respecto de un sitio astronómico seleccionado.

## Modelo final

El ranking principal combina:

1. **Radiancia VIIRS** agregada a celdas de 5 × 5 km.
2. **Distancia real** entre cada zona y el sitio receptor.
3. **Propagación Duriscoe** con exponente variable:

   `alpha(d) = 2.3 * (d / 350)^0.28`

La topografía NASADEM se analiza por separado mediante un **perfil fuente–receptor**. El ETL calcula:

- altura máxima del terreno sobre la línea de visión (`terrain_barrier_*_m`);
- ángulo máximo de screening sobre la línea directa (`terrain_screening_angle_*_deg`).

La topografía **no se transforma en un porcentaje arbitrario de atenuación**. La app presenta un escenario geométrico estricto únicamente como análisis de sensibilidad; el ranking principal no depende de ese escenario.

## Ejecutar con el CSV actual

```bash
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

El CSV incluido ya contiene VIIRS, elevación/relieve NASADEM y los perfiles de screening geométrico para los seis sitios. No es necesario volver a ejecutar Earth Engine para usar la versión final.

## Regenerar VIIRS + NASADEM + perfiles (solo si se desea actualizar los datos)

```bash
python -m pip install -r requirements-etl.txt
python scripts/gee_export_viirs.py --project iluminacioninacap --authenticate
```

Esto genera/reemplaza:

`data/viirs_coquimbo.csv`

El ETL usa Google Earth Engine para VIIRS y NASADEM y precalcula perfiles por sitio receptor, evitando consultas remotas durante el uso interactivo de Streamlit.

## Sitios incluidos

- Cerro Tololo
- Gemini South (Cerro Pachón)
- Observatorio La Silla
- Observatorio Cerro Mamalluca
- Observatorio Collowara
- Observatorio Cruz del Sur

## Base de datos

La aplicación funciona completamente con CSV. Si se configura `DATABASE_URL`, utiliza PostgreSQL/PostGIS mediante la capa de repositorio. La base puede incorporarse después sin cambiar el modelo ni la interfaz.

## Pruebas

```bash
python -m pip install -r requirements-dev.txt
pytest -q
python scripts/verify_acceptance.py
```

La versión entregada pasa 15 pruebas automatizadas y mantiene la simulación muy por debajo de la meta de 10 segundos para el dataset regional actual.

### Nota Earth Engine: perfiles NASADEM
El ETL divide los puntos de perfil en consultas de hasta 3.500 features para evitar el límite de acumulación de Earth Engine (>5.000 elementos). Puede ajustarse con `--profile-max-points`, aunque se recomienda mantenerlo por debajo de 5.000.
