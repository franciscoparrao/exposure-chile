# exposure-chile — Dataset de exposición residencial de Chile

El dataset de exposición COMPARTIDO que bloqueaba a `fragility` (riesgo
sísmico) y `firespread` (riesgo de incendio WUI), y que alimenta RiesgoView.
Punto único de verdad: los dos motores consumen el mismo CSV.

## Fuente

**Censo de Población y Vivienda 2024 (INE)** — cartografía oficial con
agregados por manzana censal, ya disponible localmente en
`~/proyectos/censo-2024/Cartografia_censo2024_Pais/` (GeoPackage, 216 341
manzanas, SIRGAS 2000 / EPSG:4674 ≈ WGS84). La clave: la capa
`Manzanas_CPV24` trae la **materialidad de paredes ya agregada por manzana**
(`n_mat_paredes_*`), así que no se necesitan los microdatos para el desglose
por tipología constructiva.

## Modelo

- **Activo** = stock de viviendas de una tipología en una manzana (o zona
  censal con `--aggregate zona`), en el centroide de su envelope.
- **Tipología** desde material de paredes (proxy estándar de sistema
  estructural cuando no hay catastro estructural):

| Material censal (paredes) | Slug | Valor reposición V1 (UF/viv) |
|---|---|---|
| Hormigón | `rc` | 2400 |
| Albañilería | `masonry` | 1800 |
| Tabique forrado | `timber` | 1200 |
| Tabique sin forro | `light` | 700 |
| Artesanal (adobe/barro/quincha) | `adobe` | 600 |
| Precarios | `precarious` | 250 |

- **Valor** = n_viviendas × valor de reposición nominal (UF). ⚠ Los valores
  son supuestos V1 gruesos y editables en `build_exposure.py` — no son avalúo
  fiscal ni comercial.

## Formato de salida

CSV con encabezado: `lon,lat,value_uf,typology,vs30,n_viv,cut,comuna`.

La columna `vs30` (m/s) se muestrea del **mosaico global Vs30 del USGS**
(proxy topográfico Wald & Allen 2007 + insets regionales; Heath et al. 2020,
doi:10.5066/P96HFVXM — subset de Chile en `data/chile_vs30.tif`, 30 arcsec,
180-900 m/s) al centroide de cada manzana con `--vs30 data/chile_vs30.tif`
(requiere GDAL python, p. ej. `~/venvs/openquake/bin/python`). Sin el flag la
columna va vacía y fragility usa su nominal (600 m/s). Mediana nacional
muestreada: 323 m/s — la cuenca de Santiago (~310) concentra el efecto de
amplificación (+40% de AAL vs nominal); los cerros de Valparaíso (~590) casi
no cambian.

Las primeras 3 columnas son exactamente lo que consume `fragility`
(escenario / `ep` / `report`) sin cambios; `typology` queda listo para la
fragilidad por tipología (ítem #2/#3 de fragility); `n_viv`/`cut`/`comuna`
son trazabilidad. `firespread` consume los mismos puntos para exposición WUI.

## Uso

```sh
python3 build_exposure.py --comuna 5101 -o exposure_valparaiso.csv          # nivel manzana
python3 build_exposure.py --comuna 5101 --aggregate zona -o valpo_zona.csv  # nivel zona (~12x menos activos)
python3 build_exposure.py --region 5 -o region5.csv
python3 build_exposure.py --all -o chile.csv

# directo a fragility:
cargo run --release -p fragility-cli -- report exposure_valparaiso.csv
```

`--aggregate zona` agrega por zona censal con centroide ponderado por
viviendas — conserva exactamente los totales (viviendas y UF) y baja el costo
del PSHA por activo ~12x. Para escenarios (campo de movimiento local) usar
nivel manzana; para AAL/EP de cartera, zona basta.

## Piloto: Valparaíso (CUT 5101)

- 3 876 manzanas → 10 832 activos (manzana×tipología), 102 735 viviendas,
  **172,2 millones UF** de valor expuesto residencial.
- A nivel zona: 932 activos, mismos totales (conservación verificada).

## Limitaciones V1 (documentadas, aceptadas)

1. Solo manzanas: el stock rural disperso (`Entidades_CPV24`) queda fuera.
2. Residencial: sin industria/comercio/infraestructura/equipamiento.
3. Vs30 del proxy topográfico USGS a 30 arcsec (~900 m): sin microzonificación
   local (una medición in-situ o una cuenca pequeña pueden diferir bastante).
4. Valores de reposición nominales por tipología, uniformes en el país (sin
   diferenciación regional de costos ni tamaños de vivienda).
5. Materialidad de paredes como proxy estructural: no distingue albañilería
   confinada de no reforzada, ni número de pisos (los `n_tipo_viv_depto`
   de la misma capa permitirían separar edificios en v2).

## Bitácora

- 2026-07-18: Columna `vs30` agregada (mosaico USGS Wald-Allen, subset Chile
  en data/, 22 MB). CSVs nacionales y de Valparaíso regenerados con Vs30.
- 2026-07-17: Creado. Builder stdlib-only (sqlite3 + envelope GeoPackage, sin
  geopandas). Piloto Valparaíso corriendo end-to-end contra `fragility report`
  (AAL + EP de cartera). Desbloquea los ítems #1 (dataset) y habilita #2
  (tipología por activo) de fragility, y la exposición WUI de firespread.

## Licencia

El código (`build_exposure.py`) se distribuye bajo MIT o Apache-2.0, a elección de quien lo use (`LICENSE-MIT`, `LICENSE-APACHE`).

### Datos

- Los CSV de exposición son un producto derivado de la cartografía del Censo de Población y Vivienda 2024 del Instituto Nacional de Estadísticas (INE, Chile). Citar como fuente: INE (2024), Censo de Población y Vivienda 2024.
- `data/chile_vs30.tif`: subconjunto del mosaico global Vs30 del U.S. Geological Survey (doi:10.5066/P96HFVXM), dominio público.
- Los valores de reposición en UF son supuestos nominales de este proyecto, no avalúos.

## Citación

Parra, F. (2026). exposure-chile: exposición residencial de Chile desde el Censo 2024. https://github.com/franciscoparrao/exposure-chile
