"""Actualización completa de los datos numéricos (Tema 1): una orden, con comprobaciones entre pasos y sin nada a mano.

Orden: ``python -m ingesta.mercados_series pasada-definitiva`` (o este módulo directamente). Reutiliza ``refrescar.Paso`` y ``refrescar.ejecutar``: cada paso es un proceso
aparte con ``T1_CORTE`` en el entorno, un log en ``<corpus>/mercados_series/logs/refrescar/`` y una fila en
``logs/refrescar_estado.csv``; la cadena se para en el primer paso que falla y se reanuda con ``--desde <paso>``.
Las comprobaciones también son pasos (``--comprobar <nombre>``, este mismo módulo): una que no pasa para la cadena.

    python -m ingesta.mercados_series.pasada_definitiva --plan                 # enseña los pasos
    python -m ingesta.mercados_series.pasada_definitiva                        # todo, con el corte de config/corte.yaml
    python -m ingesta.mercados_series.pasada_definitiva --desde curar          # reanudar
    python -m ingesta.mercados_series.pasada_definitiva --corte 2026-12-18 --refrescar   # ACTUALIZACIÓN MENSUAL: todo
    python -m ingesta.mercados_series.pasada_definitiva --corte 2026-12-18 --refrescar --desde comprobar-verde --publicar
    python -m ingesta.mercados_series.pasada_definitiva --sin-examen --sin-pruebas
    python -m ingesta.mercados_series.fuentes.bce_rtd_verificacion     # opcional (usa la web pública de ALFRED)

Con ``--refrescar`` baja todo (también el Bund y la composición del S&P 500), rehace la base, los precios, las tablas del
S&P 500, el catálogo y el examen, cambia ``config/corte.yaml``, pasa las pruebas y simula la subida a S3. Al acabar, o al
pararse, escribe ``results/ingesta/mercados_series/pasadas/<corte>.md`` (``informe_pasada``).

Publicar en S3 pide ``--publicar`` y que todos los pasos de ESTA pasada hayan acabado bien (``comprobar-verde``). Como S3
apunta el commit de ``main`` que corresponde a los datos, antes hay que llevar a ``main`` lo que la pasada cambia en el repo:
el orden es pasada → PR → ``--desde comprobar-verde --publicar``.

Requisitos: ``INGESTA_CORPUS_DIR`` (p. ej. ``D:/tfm_corpus``), ``FRED_API_KEY`` en ``.env``, red, el entorno instalado
(``pip install -e ".[dev,ingesta-mercados]" -c constraints.txt``) y el arreglo de ``curada._comparar_simulacion``
(una regla de la simulación con 0 filas no puede fallar; lo comprueba ``--comprobar entorno``).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

import pandas as pd

from ingesta.comun.rutas import ROOT as RAIZ
from ingesta.comun.rutas import env
from ingesta.mercados_series import corte as corte_mod
from ingesta.mercados_series import refrescar
from ingesta.mercados_series.refrescar import Paso

ESTE = "ingesta.mercados_series.pasada_definitiva"
REVISION = RAIZ / "notebooks" / "fase2" / "revision_mercados"
NOTEBOOK = REVISION / "02_examen_completo.ipynb"
MIN_LIBRE_GB = 15                # la base nueva, las previas y los temporales de una pasada
MAX_FALLOS_YAHOO = 0.05          # más tickers mal que esto no es un caso suelto: Yahoo nos ha cortado
MAX_MIEMBROS_SIN_PRECIO = 3      # miembros del S&P 500 sin precio del último día (suspensiones, fusiones en curso)
PRUEBAS = ("tests/ingesta/mercados_series", "tests/herramientas", "tests/test_estructura.py", "tests/test_docs_enlaces.py")
GRUPO_PUBLICAR = "publicacion"
MIN_EDICIONES_FRENCH = 21        # ediciones anuales del archivo oficial (2005-2025) medidas el 2026-12-23
MIN_EDICIONES_WDI = 142          # ediciones del archivo del WDI (1989-04 a 2026-07) medidas el 2026-11-21
ANULACIONES_A11 = ("MRO.L", "002030.KS")
CORREGIDOS_A11 = ("SREN.SW", "MB.MI", "REC.MI", "SPM.MI", "UNI.MI")
RECORTES_A11 = ("IBTM.L", "ETHE", "BATS.L", "^SKEW", "^VIX3M", "^VVIX", "^VIX9D", "^VIX6M")


def _comprobar(nombre: str, grupo: str) -> Paso:
    return Paso(f"comprobar-{nombre}", grupo, ("--comprobar", nombre), modulo=ESTE)


def _accion(nombre: str, grupo: str, *extra: str) -> Paso:
    return Paso(nombre, grupo, ("--accion", nombre, *extra), modulo=ESTE)


def pasos(corte: pd.Timestamp, *, refrescar_todo: bool = False, examen: bool = True, descargar_referencias: bool = True,
          pruebas: bool = True, nube: bool = True, publicar: bool = False, revision: int = 1) -> list[Paso]:
    out = [Paso("comprobar-entorno", "previas", ("--comprobar", "entorno", *([] if nube else ["--sin-nube"])), modulo=ESTE),
           Paso("foto-previa", "previas", ("foto",), modulo="ingesta.mercados_series.informe_pasada")]
    # 1. Descargas (todas reanudables). Con --refrescar, además las de `refrescar` (FRED vivo, excepciones, académicas,
    #    todas las fuentes y los precios de Yahoo) y ALFRED entero con --refrescar.
    if refrescar_todo:
        out += [p for p in refrescar.pasos(corte, fichero_tickers=None) if p.grupo == "descargas"]
        out.append(_comprobar("descarga-precios", "descargas"))
    else:
        out.append(Paso("alfred", "descargas", ("descargar-alfred",), repetir_si=(2,), max_intentos=60))
        out += [Paso("descargar-bce-rtd", "descargas", ("descargar-bce-rtd",)),
                Paso("descargar-bancos", "descargas", ("descargar-bancos",))]
    out.append(_comprobar("alfred", "descargas"))
    if not refrescar_todo:   # con --refrescar ya van en refrescar.pasos (C1 y C3)
        out += [Paso("archivo-french", "descargas", ("--archivo-oficial",),
                     modulo="ingesta.mercados_series.fuentes.academicos"),
                Paso("archivo-wdi", "descargas", (), modulo="ingesta.mercados_series.fuentes.wdi_archivo")]
    out += [_comprobar("wdi", "descargas"), _comprobar("rtd", "descargas"), _comprobar("bancos", "descargas")]
    # 2. Base: --reemplazar porque A3, A4, C1 y C3 cambian valores y vintages de filas guardadas
    out += [Paso("construir-base", "base", ("construir-base", "--sin-red", "--reemplazar")),
            _comprobar("base", "base"),
            Paso("informe-alfred", "base", ("informe-alfred",)),
            # la verificación «simulacion» de curar compara con tablas/preprocesado_simulacion.csv: hay que rehacerla
            # con la base nueva (la del repo es del 2026-11-30, con GW, OFR y Shiller aún dentro)
            Paso("preprocesado", "base", ("preprocesado",))]
    # 3. Curado y derivados
    out += [Paso("curar", "curado", ("curar",)), _comprobar("curada", "curado"),
            Paso("curar-precios", "curado", ("curar-precios",)), _comprobar("precios", "curado"),
            # las tablas del S&P 500 llevan los precios curados de Yahoo desde sp500_master.FIN_ORIGEN: van detrás
            Paso("sp500-master", "curado", ("construir",), modulo="ingesta.mercados_series.sp500_master"),
            _comprobar("sp500", "curado")]
    out += refrescar.pasos_derivados()
    out.append(_comprobar("catalogo", "derivados"))   # opcional, a mano: python -m ...fuentes.bce_rtd_verificacion
    # 4. Examen y notebook
    if examen:
        out += [_accion("examen", "examen", *(["--descargar"] if descargar_referencias else [])),
                _accion("cuaderno", "examen"), _accion("notebook-publico", "examen"),
                _accion("notebook-completo", "examen")]
    # 5. Pruebas (ya con el corte nuevo en la configuración) y resumen de lo que hay que subir
    out.append(_accion("fijar-corte", "final"))
    if pruebas:
        out.append(_accion("pruebas", "final"))
    out.append(_accion("resumen-git", "final"))
    # 6. S3: simulacro salvo con ``publicar``
    if nube:
        de_verdad = ("--ejecutar",) if publicar else ()
        nube_, rev = "ingesta.mercados_series.nube", ("--revision", str(revision))
        out += [_comprobar("verde", GRUPO_PUBLICAR),
                Paso("publicar-limpios", GRUPO_PUBLICAR, ("limpios", *rev, *de_verdad), modulo=nube_),
                Paso("publicar-originales", GRUPO_PUBLICAR, ("originales", *rev, *de_verdad), modulo=nube_),
                Paso("publicar-sp500", GRUPO_PUBLICAR, ("subir", "--version", f"{corte:%Y-%m-%d}_r{revision}", *de_verdad),
                     modulo="ingesta.mercados_series.sp500_nube")]
    return out


# --- Comprobaciones (cada una sale con 0 si pasa y con 1 si no) -------------------------------------------------
def _falla(msg: str) -> int:
    print("NO PASA:", msg)
    return 1


def _lista():
    from ingesta.mercados_series import catalogo, curada, preprocesado as pp
    lista, cat = pp.cargar_lista(), catalogo.cargar_catalogo()
    queda = {s for s, e in lista.items() if e.get("decision") == "queda"}
    proy = {s for s, e in lista.items() if e.get("decision") == "proyecciones"}
    comp = set(curada._componentes(curada.ids_derivadas(lista, cat), cat))
    return lista, cat, queda, proy, comp


def _intentar(que: str, prueba) -> str | None:
    """Prueba un servicio de fuera; devuelve el problema en una frase, o None si responde."""
    try:
        print(f"  {que}: {prueba()}")
        return None
    except Exception as e:  # noqa: BLE001 - se junta con los demás problemas
        return f"{que}: {type(e).__name__}: {str(e)[:300]}"


def _probar_fred() -> str:
    from ingesta.comun.http import get
    r = get("https://api.stlouisfed.org/fred/series", params={"series_id": "DGS10", "file_type": "json",
                                                              "api_key": env("FRED_API_KEY")}, reintentos=3)
    return f"la clave vale (DGS10 llega al {r.json()['seriess'][0]['observation_end']})"


def _probar_bund() -> str:
    from ingesta.mercados_series.fuentes import bancos_centrales
    return f"la API responde (último dato, {bancos_centrales.comprobar_bundesbank():%Y-%m-%d})"


def _probar_aws() -> str:
    from ingesta.mercados_series import nube
    nube.aws("sts", "get-caller-identity")
    nube.listar(f"{nube.PREFIJO}/limpios/vigente.json")
    return "sesión viva y bucket accesible"


def comprobar_entorno(sin_nube: bool = False) -> int:
    from ingesta.mercados_series import almacen, curada
    malos = []
    c = os.environ.get("INGESTA_CORPUS_DIR")
    if not c or not Path(c).exists():
        malos.append(f"INGESTA_CORPUS_DIR no existe: {c!r}")
    elif not almacen.ruta_series().exists():
        malos.append(f"no hay base de trabajo en {almacen.ruta_series()}")
    if c and env("INGESTA_CORPUS_DIR") and Path(str(env("INGESTA_CORPUS_DIR"))) != Path(c):
        malos.append(f"el .env apunta a otro corpus ({env('INGESTA_CORPUS_DIR')}) y mandaría sobre {c}")
    if c and Path(c).exists():
        libre = shutil.disk_usage(c).free / 1e9
        print(f"  disco del corpus: {libre:.0f} GB libres")
        if libre < MIN_LIBRE_GB:
            malos.append(f"quedan {libre:.0f} GB en el disco del corpus y hacen falta {MIN_LIBRE_GB}")
    if not any(p.is_dir() for p in (RAIZ / "data" / "raw").glob("*")):      # los dos ficheros sueltos van en el repo
        malos.append(f"falta {RAIZ / 'data' / 'raw'} (datos de la Fase 1 que usa construir-base): están en S3, en "
                     f"originales/fase1_raw")
    if not (os.environ.get("FRED_API_KEY") or env("FRED_API_KEY")):
        malos.append("falta FRED_API_KEY (.env)")
    else:
        malos.append(_intentar("FRED", _probar_fred))
    malos.append(_intentar("Bund (Bundesbank)", _probar_bund))
    if not sin_nube:
        problema = _intentar("AWS", _probar_aws)
        malos.append(problema and f"{problema}. Entra con «aws login --profile tfm» o usa --sin-nube")
    malos = [m for m in malos if m]
    sim = pd.DataFrame([{"seccion": "reglas_conservadoras", "grupo": "g", "regla": "r", "filas_regla": 0,
                         "filas_cambian": 0, "pendiente_calendario": False}])
    if curada._comparar_simulacion(sim, {})[1]:
        malos.append("curada._comparar_simulacion cuenta como fallo una regla con 0 filas: con C3 el Banco Mundial "
                     "deja vacía WB_ANUAL y `curar` no publicaría (aplica el arreglo antes)")
    sucio = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=RAIZ, capture_output=True,
                           text=True).stdout.strip()
    if sucio:
        print("aviso: hay cambios sin commit (la pasada reescribe tablas versionadas):\n" + sucio)
    print(f"corte: {corte_mod.corte_vigente().date()}; corpus: {c}")
    return _falla("; ".join(malos)) if malos else 0


def comprobar_alfred() -> int:
    from ingesta.mercados_series import catalogo
    from ingesta.mercados_series.fuentes import alfred
    cat = catalogo.cargar_catalogo()
    cli = alfred.cliente_alfred()
    ids = alfred.ids_alfred(cat) + alfred.ids_revisiones(cat)
    sin = [s for s in ids if alfred.archivo_completo(cli, alfred._id_origen(s, cat[s])) is None]
    print(f"ALFRED: {len(ids) - len(sin)} de {len(ids)} series con descarga completa archivada")
    return _falla(f"sin archivo completo: {sin[:10]}") if sin else 0


def accion_archivo_french() -> int:
    from ingesta.mercados_series.fuentes import academicos as a
    metas = a.descargar_archivo_french()
    errores = [m for m in metas if m.get("error")]
    eds = a.ediciones_archivo_oficial()
    print(f"archivo oficial de French: {len(eds)} ediciones ({eds[0].ruta.name[:7] if eds else '-'} → "
          f"{eds[-1].ruta.name[:7] if eds else '-'}); errores: {len(errores)}")
    if errores:
        return _falla(f"descarga del archivo de French: {errores[:3]}")
    return _falla(f"solo {len(eds)} ediciones (< {MIN_EDICIONES_FRENCH})") if len(eds) < MIN_EDICIONES_FRENCH else 0


def comprobar_wdi() -> int:
    from ingesta.mercados_series.fuentes import wdi_archivo
    eds = wdi_archivo.ediciones_archivadas()
    print(f"archivo del WDI: {len(eds)} ediciones ({eds[0][0] if eds else '-'} → {eds[-1][0] if eds else '-'})")
    return _falla(f"solo {len(eds)} ediciones (< {MIN_EDICIONES_WDI})") if len(eds) < MIN_EDICIONES_WDI else 0


def comprobar_rtd() -> int:
    from ingesta.mercados_series.fuentes import bce_rtd
    try:
        crudos = bce_rtd.leer_descarga()
    except FileNotFoundError as e:
        return _falla(str(e))
    faltan = sorted(set(bce_rtd.SERIES_RTD) - set(crudos))
    print(f"RTD: {sorted(crudos)}")
    return _falla(f"faltan en la última descarga completa: {faltan}") if faltan else 0


def comprobar_bancos() -> int:
    from ingesta.mercados_series.fuentes import bancos_centrales as bc
    malos = []
    for sid in bc.SERIES:
        t = bc.tabla_serie(sid)
        hasta = None if t is None or t.empty else t["fecha_referencia"].max()
        print(f"  {sid}: {'sin crudo' if hasta is None else f'{len(t)} filas, hasta {hasta.date()}'}")
        if sid.startswith("bbk:") and (hasta is None or hasta < corte_mod.corte_vigente() - pd.Timedelta(days=10)):
            malos.append(f"{sid} (Bund, vuelve a ser canónico): {'sin crudo' if hasta is None else hasta.date()}")
    return _falla("; ".join(malos)) if malos else 0


def comprobar_base() -> int:
    import pyarrow.compute as pc
    import pyarrow.parquet as pq
    from ingesta.mercados_series import almacen
    from ingesta.mercados_series.fuentes import alfred
    lista, cat, queda, proy, comp = _lista()
    ruta = almacen.ruta_series()
    servidas = set(pc.unique(pq.read_table(ruta, columns=["serie"])["serie"]).to_pylist())
    malos = []
    faltan = sorted((queda | proy | comp) - servidas)
    if faltan:
        malos.append(f"{len(faltan)} series de la lista curada sin filas en la base: {faltan[:10]}")
    rev = sorted(set(alfred.ids_revisiones(cat)) & (queda | comp) - servidas)
    if rev:
        malos.append(f"revisiones_alfred quitadas (sin ALFRED): {rev[:10]}")
    wb = sorted(s for s in queda if s.startswith("wb:"))
    t = almacen.leer_series(wb + ["ff:F3M.Mkt-RF"], ruta=ruta)
    no_ed = sorted(set(t.loc[t["serie"].str.startswith("wb:") & (t["metodo_publicacion"] != "vintage_exacto"), "serie"]))
    if no_ed:
        malos.append(f"Banco Mundial sin las ediciones del WDI (C3): {no_ed[:5]}")
    n_ff = t.loc[t["serie"] == "ff:F3M.Mkt-RF", "vintage"].nunique()
    if n_ff < MIN_EDICIONES_FRENCH:
        malos.append(f"ff:F3M.Mkt-RF con {n_ff} ediciones (C1 pide el archivo oficial)")
    print(f"base: {len(servidas)} series; lista curada: {len(queda)} «queda», {len(proy)} proyecciones, "
          f"{len(comp)} componentes; Banco Mundial: {len(wb)} series, todas con ediciones del WDI; French F3M: {n_ff} ediciones")
    return _falla("; ".join(malos)) if malos else 0


def comprobar_curada() -> int:
    from ingesta.comun.rutas import resultados_dir
    from ingesta.mercados_series import almacen
    _, _, queda, _, _ = _lista()
    v = pd.read_csv(resultados_dir("mercados_series") / "tablas" / "curada_verificaciones.csv")
    print(v[["verificacion", "filas_fallan", "detalle"]].to_string(index=False, max_colwidth=90))
    malos = ["la tabla de verificaciones de la curada está vacía"] if v.empty else (
        [] if (v["filas_fallan"] == 0).all() else ["alguna verificación de la curada falla"])
    man = almacen.ruta_series().with_name("curada_manifiesto.json")
    if not man.exists():
        malos.append("no hay curada_manifiesto.json")
    r = pd.read_csv(resultados_dir("mercados_series") / "tablas" / "curada_resumen.csv")
    if r["serie"].nunique() != len(queda):
        malos.append(f"curada_resumen con {r['serie'].nunique()} series frente a {len(queda)} «queda»")
    return _falla("; ".join(malos)) if malos else 0


def comprobar_precios() -> int:
    from ingesta.comun.rutas import resultados_dir
    from ingesta.mercados_series import almacen
    t = resultados_dir("mercados_series") / "tablas"
    v = pd.read_csv(t / "precios_curados_verificaciones.csv")
    raras = v.loc[~v["estado"].isin(["ok", "no aplica"]), "verificacion"].astype(str)
    malos = ["la tabla de verificaciones de precios está vacía"] if v.empty else (
        ["verificaciones de precios: " + ", ".join(raras)] if len(raras) else [])
    av = pd.read_csv(t / "precios_curados_avisos.csv").set_index(["ticker", "tipo"])
    for tk in ANULACIONES_A11:
        if (tk, "dividendo_descuadre") in av.index:      # solo afecta a este ticker: se avisa y se sigue
            print(f"  AVISO {tk}: REVISAR la regla A11: {av.loc[[(tk, 'dividendo_descuadre')], 'nota'].iloc[0]}")
            continue
        k = (tk, "dividendo_anulado")
        print(f"  {tk}: {int(av.loc[k, 'n']) if k in av.index else 0} dividendos anulados")
        if k not in av.index:
            malos.append(f"{tk}: sin aviso de dividendos anulados (regla A11 sin aplicar)")
    for tk in CORREGIDOS_A11:
        k = (tk, "dividendo_corregido")
        print(f"  {tk}: {int(av.loc[k, 'n']) if k in av.index else 0} dividendos corregidos")
    for tk in RECORTES_A11:
        k = (tk, "historia_recortada")
        print(f"  {tk}: {int(av.loc[k, 'n']) if k in av.index else 0} sesiones recortadas")
    return _falla("; ".join(malos)) if malos else 0


def comprobar_descarga_precios() -> int:
    """Cuenta como mal lo que falló, lo que no enlaza con lo guardado y lo que se pidió y no se intentó."""
    from ingesta.mercados_series import almacen
    from ingesta.mercados_series.proveedores import yahoo
    corte = corte_mod.corte_vigente()
    lista = _ruta_tickers(almacen.corpus_dir(almacen.TEMA) / "logs" / refrescar.CARPETA_LOGS, corte)
    if not lista.is_file():
        return _falla(f"no está la lista de tickers pedidos ({lista.name})")
    pedidos = list(dict.fromkeys(pd.read_csv(lista, dtype=str, keep_default_na=False)["ticker"]))
    if not pedidos:
        return _falla("la lista de tickers pedidos está vacía")
    d = yahoo.leer_registro(f"refresco_{corte:%Y%m%d}")
    d = d.drop_duplicates("ticker", keep="last").set_index("ticker") if len(d) else pd.DataFrame(columns=["estado", "error"])
    d = d.reindex(columns=["estado", "error", "avisos"])
    mal: dict[str, str] = {}
    for tk in pedidos:
        if tk not in d.index:
            mal[tk] = "no se ha intentado"
        elif d.at[tk, "estado"] != "ok":
            mal[tk] = str(d.at[tk, "error"])[:160]
        elif yahoo.AVISO_SIN_ENLAZAR in str(d.at[tk, "avisos"]):
            mal[tk] = yahoo.AVISO_SIN_ENLAZAR
    print(f"precios de Yahoo: {len(pedidos) - len(mal)} de {len(pedidos)} tickers bien")
    for tk, motivo in mal.items():
        print(f"  {tk}: {motivo}")
    return _falla(f"{len(mal)} tickers mal, más del {MAX_FALLOS_YAHOO:.0%}: repite con --desde precios-yahoo (solo pide "
                  f"los que faltan)") if len(mal) > MAX_FALLOS_YAHOO * len(pedidos) else 0


def comprobar_sp500() -> int:
    """Las tablas del S&P 500 llegan a la última sesión del corte, con unos 500 miembros y precio de (casi) todos."""
    from ingesta.mercados_series import sp500_master, supervivencia
    from ingesta.mercados_series.fuentes import constituyentes
    corte = corte_mod.corte_vigente()
    ultima = supervivencia.sesiones_nyse(sp500_master.FIN_ORIGEN, corte)[-1]
    t = sp500_master.tramos_en(corte)
    dentro = t[t["hasta"].isna()].drop_duplicates("id")
    p = pd.read_parquet(sp500_master.ruta("precios"), columns=["ticker", "sesion", "fecha_publicacion"],
                        filters=[("sesion", ">=", ultima.to_datetime64())])
    # un salto junto al corte se publica unos días después (P11): esas velas aún no están y no es un fallo
    sin = sorted(dentro.loc[~dentro["id"].isin(p.loc[p["sesion"] == ultima, "ticker"]), "clave"])
    print(f"S&P 500: {len(dentro)} miembros el {corte.date()}; último cambio, {t['desde'].max().date()}; última sesión "
          f"{ultima.date()}; sin precio ese día: {sin or 'ninguno'}")
    malos = []
    if not constituyentes.MIEMBROS_RAZONABLES[0] <= len(dentro) <= constituyentes.MIEMBROS_RAZONABLES[1]:
        malos.append(f"{len(dentro)} miembros")
    if len(sin) > MAX_MIEMBROS_SIN_PRECIO:
        malos.append(f"{len(sin)} miembros sin precio el {ultima.date()}: {sin[:10]}")
    if len(p) and p["fecha_publicacion"].max() > corte:
        malos.append("hay precios publicados después del corte")
    return _falla("; ".join(malos)) if malos else 0


def _ruta_tickers(logs: Path, corte: pd.Timestamp) -> Path:
    return logs / f"tickers_yahoo_{corte:%Y%m%d}.csv"


def _corpus_tema(corpus: Path | None) -> Path:
    from ingesta.mercados_series import almacen
    return almacen.corpus_dir(almacen.TEMA) if corpus is None else corpus / almacen.TEMA


def _ruta_plan(corte: pd.Timestamp, corpus: Path | None = None) -> Path:
    return _corpus_tema(corpus) / "logs" / refrescar.CARPETA_LOGS / f"{corte:%Y%m%d}_plan.json"


def leer_plan(corte: pd.Timestamp, corpus: Path | None = None) -> list[str] | None:
    ruta = _ruta_plan(corte, corpus)
    return json.loads(ruta.read_text(encoding="utf-8")) if ruta.is_file() else None


def apuntar_plan(corte: pd.Timestamp, lista: Sequence[Paso], completa: bool, nuevo: bool = False) -> list[str]:
    """Guarda los pasos de la pasada para ``comprobar-verde``. Uno apuntado solo se cambia por otro igual o más largo.

    Devuelve los pasos ya apuntados que una pasada ``completa`` dejaría fuera (y entonces no cambia nada): recortar el
    plan borraría un paso fallido. ``nuevo`` (``--plan-nuevo``) lo cambia de todos modos."""
    ruta, nombres = _ruta_plan(corte), [p.nombre for p in lista if p.grupo != GRUPO_PUBLICAR]
    fuera = [p for p in leer_plan(corte) or [] if p not in nombres]
    if fuera and not nuevo:
        return fuera if completa else []
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(json.dumps(nombres), encoding="utf-8")
    return []


def problemas_verde(plan: Sequence[str], estado: pd.DataFrame, huella: str) -> list[str]:
    """Por qué no se puede publicar: pasos sin hacer, con fallo, o que se quedaron viejos porque uno anterior se repitió.

    ``estado``: filas de ``refrescar_estado.csv`` de este corte (``paso, inicio, codigo, huella``). ``huella``: la del
    código de ahora (``refrescar.version_codigo``); tiene que ser la que había al empezar las pruebas."""
    malos = [f"la pasada se hizo sin «{p}»" for p in ("examen", "pruebas") if p not in plan]
    ult = estado.drop_duplicates("paso", keep="last").set_index("paso")
    previo = None
    for p in plan:
        if p not in ult.index:
            malos.append(f"{p}: no se ha hecho")
            continue
        if int(ult.at[p, "codigo"]) != 0:
            malos.append(f"{p}: acabó con código {ult.at[p, 'codigo']}")
        t = pd.Timestamp(ult.at[p, "inicio"])
        if previo is not None and t < previo[1]:
            malos.append(f"{p}: es anterior a la última vez que se hizo {previo[0]}")
        else:
            previo = (p, t)
    if "pruebas" in ult.index:
        probada = ult["huella"].get("pruebas") if "huella" in ult else None
        if not huella or not isinstance(probada, str) or not probada:
            malos.append("pruebas: no se sabe con qué versión del código se hicieron")
        elif probada != huella:
            malos.append("pruebas: el código, la configuración, los tests o el examen han cambiado después; repite con "
                         "--desde pruebas")
    return malos


def comprobar_verde(corte: pd.Timestamp | None = None, corpus: Path | None = None) -> int:
    """``corpus``: el de la pasada, si no es el configurado (``INGESTA_CORPUS_DIR``)."""
    corte = corte or corte_mod.corte_vigente()
    plan = leer_plan(corte, corpus)
    if plan is None:
        return _falla(f"no hay ninguna pasada apuntada para el corte {corte.date()}")
    estado = _corpus_tema(corpus) / "logs" / refrescar.FICHERO_ESTADO
    if not estado.is_file():
        return _falla(f"no se ha hecho ningún paso ({estado.name} no está)")
    e = pd.read_csv(estado, dtype={"corte": str, "huella": str})
    malos = problemas_verde(plan, e[e["corte"] == f"{corte:%Y%m%d}"], refrescar.version_codigo()["huella"])
    print("todos los pasos de la pasada están en verde" if not malos else "\n".join(malos))
    return _falla(f"no se publica: {len(malos)} problemas, p. ej. {malos[0]}") if malos else 0


def comprobar_catalogo() -> int:
    from ingesta.comun.rutas import resultados_dir
    _, _, queda, proy, _ = _lista()
    c = pd.read_csv(resultados_dir("mercados_series") / "tablas" / "catalogo_agentes.csv", low_memory=False)
    print(f"catálogo de los agentes: {len(c)} filas; por tipo {c['tipo'].value_counts().to_dict() if 'tipo' in c else '-'}")
    falta = sorted(queda - set(c.get("id", c.iloc[:, 0])))
    return _falla(f"series de la curada fuera del catálogo: {falta[:10]}") if falta else 0


COMPROBACIONES = {"entorno": comprobar_entorno, "alfred": comprobar_alfred, "wdi": comprobar_wdi,
                  "rtd": comprobar_rtd, "bancos": comprobar_bancos, "base": comprobar_base,
                  "curada": comprobar_curada, "precios": comprobar_precios, "catalogo": comprobar_catalogo,
                  "descarga-precios": comprobar_descarga_precios, "sp500": comprobar_sp500, "verde": comprobar_verde}


# --- Acciones que no son órdenes de la CLI --------------------------------------------------------------------
def _correr(cmd: list[str], *, cwd: Path | None = None, extra_env: dict[str, str] | None = None) -> int:
    env = {**os.environ, **(extra_env or {})}
    env["PYTHONPATH"] = os.pathsep.join([str(REVISION), env.get("PYTHONPATH", "")]).rstrip(os.pathsep)
    print(">", " ".join(cmd))
    return subprocess.run(cmd, cwd=cwd, env=env).returncode


def _revision_cache() -> dict[str, str]:
    if os.environ.get("REVISION_CACHE"):
        return {}
    return {"REVISION_CACHE": str(Path(os.environ["INGESTA_CORPUS_DIR"]) / "revision_mercados")}


def fijar_corte(corte: pd.Timestamp, ruta: Path | None = None) -> int:
    """Pone ``corte`` en ``config/corte.yaml`` si es posterior al que hay. Se sube con el resto de la pasada."""
    ruta = ruta or corte_mod.RUTA_CONFIG
    actual = corte_mod.corte_config(ruta)
    if corte <= actual:
        print(f"config/corte.yaml ya dice {actual.date()}")
        return 0
    texto, n = re.subn(r'^corte: .*$', f'corte: "{corte:%Y-%m-%d}"', ruta.read_text(encoding="utf-8"), flags=re.MULTILINE)
    if n != 1:
        return _falla(f"{ruta}: no encuentro la línea «corte:»")
    ruta.write_text(texto, encoding="utf-8", newline="\n")
    print(f"config/corte.yaml: {actual.date()} -> {corte.date()}")
    return 0


def accion(nombre: str, extra: Sequence[str]) -> int:
    py = sys.executable
    if nombre == "archivo-french":
        return accion_archivo_french()
    if nombre == "examen":
        return _correr([py, "-m", "examen.ejecutar", "--corpus", *extra], cwd=REVISION, extra_env=_revision_cache())
    if nombre == "cuaderno":
        return _correr([py, "-m", "examen.cuaderno"], cwd=REVISION, extra_env=_revision_cache())
    if nombre == "notebook-publico":       # se sube: solo pinta valores con licencia publicable
        return _correr([py, "-m", "jupyter", "nbconvert", "--to", "notebook", "--execute", "--inplace", str(NOTEBOOK)],
                       cwd=REVISION, extra_env={**_revision_cache(), "REVISION_MODO": "publico"})
    if nombre == "notebook-completo":      # NO se sube: fuera del repo
        salida = Path(os.environ["INGESTA_CORPUS_DIR"]) / "revision_mercados" / "02_examen_completo_LOCAL.ipynb"
        salida.parent.mkdir(parents=True, exist_ok=True)
        return _correr([py, "-m", "jupyter", "nbconvert", "--to", "notebook", "--execute", "--output", str(salida),
                        str(NOTEBOOK)], cwd=REVISION, extra_env={**_revision_cache(), "REVISION_MODO": "completo"})
    if nombre == "pruebas":
        return _correr([py, "-m", "pytest", "-q", "-x", *PRUEBAS], cwd=RAIZ, extra_env={"T1_EXIGIR_CORPUS": "1"})   # sin saltarse los de datos
    if nombre == "fijar-corte":
        return fijar_corte(corte_mod.corte_vigente())
    if nombre == "resumen-git":
        r = subprocess.run(["git", "status", "--porcelain"], cwd=RAIZ, capture_output=True, text=True).stdout
        print("Ficheros cambiados por la pasada (revisar con git diff y subir en un commit):\n" + (r or "(ninguno)"))
        if "02_examen_completo_LOCAL" in r:
            return _falla("el notebook completo (sin licencia) está dentro del repo: no se sube")
        return 0
    raise SystemExit(f"acción desconocida {nombre!r}")


def _escribir_informe(corte: pd.Timestamp) -> None:
    """El informe se escribe siempre; si falla, no cambia el resultado de la pasada."""
    from ingesta.mercados_series import informe_pasada
    try:
        informe_pasada.escribir(corte)
    except Exception as e:  # noqa: BLE001
        print(f"AVISO: no se ha podido escribir el informe ({type(e).__name__}: {e}). Repítelo con: python -m "
              f"ingesta.mercados_series.informe_pasada escribir --corte {corte.date()}")


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog=f"python -m {ESTE}", description=__doc__.split("\n")[0])
    ap.add_argument("--corte", help="corte AAAA-MM-DD (por defecto, el de config/corte.yaml)")
    ap.add_argument("--refrescar", action="store_true", help="además, todas las descargas de `refrescar`")
    ap.add_argument("--sin-referencias-nuevas", action="store_true",
                    help="examen: no bajar las referencias que falten en REVISION_CACHE (por defecto se bajan: 1-2 h)")
    ap.add_argument("--sin-examen", action="store_true")
    ap.add_argument("--sin-pruebas", action="store_true")
    ap.add_argument("--publicar", action="store_true",
                    help="sube a S3 si todo está en verde (sin esta opción, solo un simulacro)")
    ap.add_argument("--revision", type=int, default=1, help="N de la versión de S3 <corte>_rN (por defecto, 1)")
    ap.add_argument("--sin-nube", action="store_true", help="sin comprobar AWS ni simular la subida")
    ap.add_argument("--plan-nuevo", action="store_true",
                    help="empieza otra pasada de este corte aunque tenga menos pasos que la ya apuntada")
    ap.add_argument("--plan", action="store_true")
    ap.add_argument("--desde", help="empieza en este paso")
    ap.add_argument("--solo", nargs="+", help="solo estos pasos")
    ap.add_argument("--comprobar", choices=sorted(COMPROBACIONES), help=argparse.SUPPRESS)
    ap.add_argument("--accion", help=argparse.SUPPRESS)
    ap.add_argument("resto", nargs="*", help=argparse.SUPPRESS)
    a, otros = ap.parse_known_args(argv)
    # Los pasos son procesos aparte: heredan el corpus de .env y UTF-8 (en Windows, cp1252 rompe «→» y los .py/.csv)
    os.environ.setdefault("PYTHONUTF8", "1")
    if not os.environ.get("INGESTA_CORPUS_DIR") and env("INGESTA_CORPUS_DIR"):
        os.environ["INGESTA_CORPUS_DIR"] = str(env("INGESTA_CORPUS_DIR"))
    if a.comprobar:
        return comprobar_entorno(a.sin_nube) if a.comprobar == "entorno" else COMPROBACIONES[a.comprobar]()
    if a.accion:
        return accion(a.accion, [*a.resto, *otros])
    if otros:
        ap.error(f"argumentos desconocidos: {otros}")
    if a.publicar and (a.sin_nube or a.sin_examen or a.sin_pruebas):
        ap.error("--publicar pide la pasada entera: quita --sin-nube, --sin-examen y --sin-pruebas")

    from ingesta.mercados_series import almacen
    corte = refrescar.validar_corte(a.corte) if a.corte else corte_mod.corte_vigente()
    lista = pasos(corte, refrescar_todo=a.refrescar, examen=not a.sin_examen,
                  descargar_referencias=not a.sin_referencias_nuevas, pruebas=not a.sin_pruebas,
                  nube=not a.sin_nube, publicar=a.publicar, revision=a.revision)
    completa = lista
    nombres = [p.nombre for p in lista]
    if a.desde:
        if a.desde not in nombres:
            ap.error(f"--desde {a.desde}: pasos posibles: {', '.join(nombres)}")
        lista = lista[nombres.index(a.desde):]
    if a.solo:
        if raros := sorted(set(a.solo) - set(nombres)):
            ap.error(f"--solo: pasos desconocidos {raros}; posibles: {', '.join(nombres)}")
        lista = [p for p in lista if p.nombre in a.solo]
    print(f"pasada definitiva: corte {corte.date()}; {len(lista)} pasos")
    for i, p in enumerate(lista, 1):
        print(f"  {i:2d}. [{p.grupo}] {p.nombre}: python -m {p.modulo} {' '.join(p.argv)}")
    if a.plan:
        return 0
    logs = almacen.corpus_dir(almacen.TEMA) / "logs" / refrescar.CARPETA_LOGS
    if a.refrescar:   # el CSV de tickers de Yahoo que pide el paso precios-yahoo de refrescar
        fichero = _ruta_tickers(logs, corte)
        logs.mkdir(parents=True, exist_ok=True)
        pd.DataFrame({"ticker": refrescar.tickers_yahoo()}).to_csv(fichero, index=False)
        lista = [Paso(p.nombre, p.grupo, tuple(str(fichero) if x.startswith("<logs/") else x for x in p.argv),
                      p.modulo, p.repetir_si, p.max_intentos, p.tolera) for p in lista]
    os.environ["PYTHONPATH"] = os.pathsep.join([str(REVISION), os.environ.get("PYTHONPATH", "")]).rstrip(os.pathsep)
    if fuera := apuntar_plan(corte, completa, completa=not (a.desde or a.solo), nuevo=a.plan_nuevo):
        print(f"PARADA: ya hay una pasada apuntada para este corte y esta dejaría fuera {len(fuera)} de sus pasos "
              f"({', '.join(fuera[:8])}). Reanúdala con --desde <paso> y sus mismas opciones, o añade --plan-nuevo para "
              f"empezar otra.")
        return 1
    subir = [p for p in lista if a.publicar and p.nombre.startswith("publicar-")]
    codigo = refrescar.ejecutar([p for p in lista if p not in subir], corte, logs)
    if subir and codigo == 0:      # aquí y no solo como paso: con --desde o --solo el paso se puede quedar fuera
        codigo = comprobar_verde(corte) or refrescar.ejecutar(subir, corte, logs)
    if any(p.grupo != GRUPO_PUBLICAR for p in lista):      # publicar no cambia los datos: el informe ya está hecho
        _escribir_informe(corte)
    print("TERMINADO SIN FALLOS" if codigo == 0 else f"PARADA con código {codigo}: mira el log del último paso y "
          f"repite con --desde <paso>")
    return codigo


if __name__ == "__main__":
    raise SystemExit(main())
