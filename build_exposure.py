#!/usr/bin/env python3
"""Dataset de exposición residencial de Chile desde el Censo 2024 (INE).

Fuente: `~/proyectos/censo-2024/Cartografia_censo2024_Pais/` (GeoPackage
oficial INE, 216 341 manzanas censales con la materialidad de paredes YA
agregada por manzana: n_mat_paredes_*). No requiere los microdatos: la
cartografía trae el desglose directo. Solo stdlib (sqlite3 + struct + csv).

Modelo:
- Un ACTIVO = el stock de viviendas de UNA tipología constructiva en UNA
  manzana (punto en el centroide del envelope de la manzana, suficiente a
  esa escala). Una manzana emite hasta 6 activos (uno por material presente).
- Tipología desde el material de paredes (proxy estándar de sistema
  estructural en riesgo sísmico cuando no hay catastro estructural):
  hormigón → RC, albañilería → mampostería, tabique forrado → madera/ligera,
  tabique sin forro → ligera pobre, artesanal → adobe, precarios → precaria.
- Valor = n_viviendas × valor de reposición nominal por tipología (UF),
  supuestos EDITABLES abajo (V1: valores gruesos de reposición, no avalúo
  fiscal ni comercial — documentar cualquier uso).

Alcance V1 (documentado):
- Solo manzanas (área urbana + entidades amanzanadas): el stock rural
  disperso (Entidades_CPV24) queda fuera — sesgo conocido, aceptable para el
  caso de uso municipios/seguros.
- Vs30 por activo con --vs30 (mosaico USGS); sin el flag, columna vacía y
  fragility usa su nominal (600 m/s).
- Residencial: no incluye industria/comercio/infraestructura.

Uso:
    python3 build_exposure.py --comuna 5101 -o exposure_valparaiso.csv
    python3 build_exposure.py --region 5 -o exposure_region5.csv
    python3 build_exposure.py --all -o exposure_chile.csv
    # agregado por zona censal (~20-40x menos activos, centroide ponderado por
    # viviendas): para EP/AAL de cartera donde el detalle de manzana no cambia
    # el peligro y el costo por activo sí importa
    python3 build_exposure.py --comuna 5101 --aggregate zona -o exposure_valpo_zona.csv

Salida CSV (encabezado incluido): lon,lat,value_uf,typology,vs30,n_viv,cut,comuna
(la columna vs30 va vacía sin --vs30; con --vs30 <raster> se muestrea el
mosaico Vs30 del USGS — proxy topográfico Wald & Allen 2007 + insets
regionales — al centroide de cada manzana; requiere GDAL python, p. ej.
~/venvs/openquake/bin/python)
Las PRIMERAS 3 columnas (lon,lat,value) son exactamente lo que consume
`fragility` (escenario/ep/report) — las demás son para tipología por activo
(ítem #2 de fragility) y trazabilidad. Mismo dataset sirve a `firespread`
(exposición WUI) — este repo es el punto compartido.
"""
import argparse
import csv
import sqlite3
import struct
import sys
from pathlib import Path

GPKG = Path.home() / "proyectos/censo-2024/Cartografia_censo2024_Pais/Cartografia_censo2024_Pais.gpkg"

# Tipologías: columna censal → (slug tipología, valor reposición UF/vivienda).
# Supuestos V1 gruesos y EDITABLES — el orden define el orden de emisión.
TYPOLOGIES = [
    ("n_mat_paredes_hormigon", "rc", 2400.0),
    ("n_mat_paredes_albanileria", "masonry", 1800.0),
    ("n_mat_paredes_tabique_forrado", "timber", 1200.0),
    ("n_mat_paredes_tabique_sin_forro", "light", 700.0),
    ("n_mat_paredes_artesanal", "adobe", 600.0),
    ("n_mat_paredes_precarios", "precarious", 250.0),
]


def centroid_of_gpkg_blob(blob):
    """Centro del envelope del blob GeoPackage (header GP + envelope tipo 1:
    [minx, maxx, miny, maxy] little-endian). Adecuado a escala de manzana."""
    if blob is None or blob[:2] != b"GP":
        return None
    env_type = (blob[3] >> 1) & 0x07
    if env_type != 1:
        return None
    minx, maxx, miny, maxy = struct.unpack_from("<4d", blob, 8)
    return (minx + maxx) / 2.0, (miny + maxy) / 2.0


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    scope = ap.add_mutually_exclusive_group(required=True)
    scope.add_argument("--comuna", type=int, help="CUT de comuna (p. ej. 5101 Valparaíso)")
    scope.add_argument("--region", type=int, help="código de región (1-16)")
    scope.add_argument("--all", action="store_true", help="Chile completo")
    ap.add_argument("-o", "--out", required=True, help="CSV de salida")
    ap.add_argument("--gpkg", default=str(GPKG), help="ruta al GeoPackage del censo")
    ap.add_argument("--aggregate", choices=["zona"], default=None,
                    help="agrega activos por zona censal (centroide ponderado por viviendas)")
    ap.add_argument("--vs30", default=None, metavar="RASTER",
                    help="ráster Vs30 (GeoTIFF/grd, lon/lat) a muestrear por centroide")
    args = ap.parse_args()

    vs30_sampler = None
    if args.vs30:
        try:
            from osgeo import gdal
        except ImportError:
            sys.exit("--vs30 requiere GDAL python (usa ~/venvs/openquake/bin/python)")
        gdal.UseExceptions()
        ds = gdal.Open(args.vs30)
        gt = ds.GetGeoTransform()
        band = ds.GetRasterBand(1)
        arr = band.ReadAsArray()
        nodata = band.GetNoDataValue()

        def vs30_sampler(lon, lat):
            col = int((lon - gt[0]) / gt[1])
            row = int((lat - gt[3]) / gt[5])
            if 0 <= row < arr.shape[0] and 0 <= col < arr.shape[1]:
                v = float(arr[row, col])
                if nodata is None or v != nodata:
                    # el mosaico usa 600 m/s como "agua/sin dato" en algunos
                    # bordes costeros; cualquier valor fisico 98-2200 es valido
                    if 90.0 <= v <= 2500.0:
                        return v
            return None

    cols = ", ".join(c for c, _t, _v in TYPOLOGIES)
    where, params = "1=1", ()
    if args.comuna is not None:
        where, params = "CUT = ?", (args.comuna,)
    elif args.region is not None:
        where, params = "COD_REGION = ?", (args.region,)

    db = sqlite3.connect(f"file:{args.gpkg}?mode=ro", uri=True)
    rows = db.execute(
        f"SELECT SHAPE, CUT, COMUNA, ID_ZONA, {cols} FROM Manzanas_CPV24 WHERE {where}", params
    )

    n_manz, skipped = 0, 0
    # --aggregate zona: acumula por (zona, tipología) el conteo y el centroide
    # ponderado por viviendas; sin agregación, emite por manzana directo.
    agg = {}
    out_rows = []
    for row in rows:
        shape, cut, comuna, id_zona = row[0], row[1], row[2], row[3]
        counts = row[4:]
        c = centroid_of_gpkg_blob(shape)
        if c is None:
            skipped += 1
            continue
        lon, lat = c
        n_manz += 1
        for (col, typ, uf), n in zip(TYPOLOGIES, counts):
            n = int(n or 0)
            if n <= 0:
                continue
            if args.aggregate == "zona":
                # ID_ZONA es NULL en manzanas de entidades rurales amanzanadas:
                # cae al CUT como grupo (un agregado por comuna y tipología).
                key = (id_zona if id_zona is not None else f"cut{cut}", typ)
                acc = agg.setdefault(key, [0, 0.0, 0.0, uf, cut, comuna])
                acc[0] += n
                acc[1] += n * lon
                acc[2] += n * lat
            else:
                out_rows.append((lon, lat, n * uf, typ, n, cut, comuna))

    if args.aggregate == "zona":
        for (zona, typ), (n, slon, slat, uf, cut, comuna) in sorted(
            agg.items(), key=lambda kv: (str(kv[0][0]), kv[0][1])
        ):
            out_rows.append((slon / n, slat / n, n * uf, typ, n, cut, comuna))

    n_assets, n_viv_total, uf_total = 0, 0, 0.0
    with open(args.out, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["lon", "lat", "value_uf", "typology", "vs30", "n_viv", "cut", "comuna"])
        for lon, lat, value, typ, n, cut, comuna in out_rows:
            vs30 = vs30_sampler(lon, lat) if vs30_sampler else None
            vs30_txt = f"{vs30:.0f}" if vs30 is not None else ""
            w.writerow([f"{lon:.6f}", f"{lat:.6f}", f"{value:.0f}", typ, vs30_txt, n, cut, comuna])
            n_assets += 1
            n_viv_total += n
            uf_total += value

    print(f"manzanas: {n_manz} (sin geometría: {skipped})")
    print(f"activos (manzana×tipología): {n_assets}")
    print(f"viviendas: {n_viv_total}")
    print(f"valor expuesto total: {uf_total:,.0f} UF")
    print(f"→ {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
