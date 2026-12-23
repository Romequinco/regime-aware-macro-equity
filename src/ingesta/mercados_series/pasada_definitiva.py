"""Pasada definitiva del Tema 1 en el PC (revisión externa del 2026-12-23): una orden, con comprobaciones entre pasos.

Orden: ``python -m ingesta.mercados_series pasada-definitiva`` (o este módulo directamente). Reutiliza ``refrescar.Paso`` y ``refrescar.ejecutar``: cada paso es un proceso
aparte con ``T1_CORTE`` en el entorno, un log en ``<corpus>/mercados_series/logs/refrescar/`` y una fila en
``logs/refrescar_estado.csv``; la cadena se para en el primer paso que falla y se reanuda con ``--desde <paso>``.
Las comprobaciones también son pasos (``--comprobar <nombre>``, este mismo módulo): una que no pasa para la cadena.

    python -m ingesta.mercados_series.pasada_definitiva --plan                 # enseña los pasos
    python -m ingesta.mercados_series.pasada_definitiva                        # todo, con el corte de config/corte.yaml
    python -m ingesta.mercados_series.pasada_definitiva --desde curar          # reanudar
    python -m ingesta.mercados_series.pasada_definitiva --corte 2026-12-18 --refrescar   # además, refresco completo
    python -m ingesta.mercados_series.pasada_definitiva --sin-examen --sin-pruebas
    python -m ingesta.mercados_series.fuentes.bce_rtd_verificacion     # opcional (usa la web pública de ALFRED)

Requisitos: ``INGESTA_CORPUS_DIR`` (p. ej. ``D:/tfm_corpus``), ``FRED_API_KEY`` en ``.env``, red, el entorno instalado
(``pip install -e ".[dev,ingesta-mercados]" -c constraints.txt``) y el arreglo de ``curada._comparar_simulacion``
(una regla de la simulación con 0 filas no puede fallar; lo comprueba ``--comprobar entorno``).
"""
from __future__ import annotations

import argparse
import os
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
MIN_EDICIONES_FRENCH = 21        # ediciones anuales del archivo oficial (2005-2025) medidas el 2026-12-23
MIN_EDICIONES_WDI = 142          # ediciones del archivo del WDI (1989-04 a 2026-07) medidas el 2026-11-21
ANULACIONES_A11 = {"MRO.L": 8, "002030.KS": 5}
CORREGIDOS_A11 = ("SREN.SW", "MB.MI", "REC.MI", "SPM.MI", "UNI.MI")
RECORTES_A11 = ("IBTM.L", "ETHE", "BATS.L")


def _comprobar(nombre: str, grupo: str) -> Paso:
    return Paso(f"comprobar-{nombre}", grupo, ("--comprobar", nombre), modulo=ESTE)


def _accion(nombre: str, grupo: str, *extra: str) -> Paso:
    return Paso(nombre, grupo, ("--accion", nombre, *extra), modulo=ESTE)


def pasos(corte: pd.Timestamp, *, refrescar_todo: bool = False, examen: bool = True, descargar_referencias: bool = True,
          pruebas: bool = True) -> list[Paso]:
    out = [_comprobar("entorno", "previas")]
    # 1. Descargas (todas reanudables). Con --refrescar, además las de `refrescar` (FRED vivo, excepciones, académicas,
    #    todas las fuentes y los precios de Yahoo) y ALFRED entero con --refrescar.
    if refrescar_todo:
        out += [p for p in refrescar.pasos(corte, fichero_tickers=None) if p.grupo == "descargas"]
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
            Paso("curar-precios", "curado", ("curar-precios",)), _comprobar("precios", "curado")]
    out += refrescar.pasos_derivados()
    out.append(_comprobar("catalogo", "derivados"))   # opcional, a mano: python -m ...fuentes.bce_rtd_verificacion
    # 4. Examen y notebook
    if examen:
        out += [_accion("examen", "examen", *(["--descargar"] if descargar_referencias else [])),
                _accion("cuaderno", "examen"), _accion("notebook-publico", "examen"),
                _accion("notebook-completo", "examen")]
    # 5. Pruebas y resumen de lo que hay que subir
    if pruebas:
        out.append(_accion("pruebas", "final"))
    out.append(_accion("resumen-git", "final"))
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


def comprobar_entorno() -> int:
    from ingesta.comun.rutas import env
    from ingesta.mercados_series import almacen, curada
    malos = []
    c = os.environ.get("INGESTA_CORPUS_DIR")
    if not c or not Path(c).exists():
        malos.append(f"INGESTA_CORPUS_DIR no existe: {c!r}")
    elif not almacen.ruta_series().exists():
        malos.append(f"no hay base de trabajo en {almacen.ruta_series()}")
    if not (os.environ.get("FRED_API_KEY") or env("FRED_API_KEY")):
        malos.append("falta FRED_API_KEY (.env)")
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
    malos = [] if (v["filas_fallan"] == 0).all() else ["alguna verificación de la curada falla"]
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
    malos = [] if v["estado"].isin(["ok", "no aplica"]).all() else [
        "verificaciones de precios: " + ", ".join(v.loc[v["estado"] == "fallo", "verificacion"])]
    av = pd.read_csv(t / "precios_curados_avisos.csv").set_index(["ticker", "tipo"])
    for tk, n in ANULACIONES_A11.items():
        k = (tk, "dividendo_anulado")
        got = int(av.loc[k, "n"]) if k in av.index else 0
        print(f"  {tk}: {got} dividendos anulados (informe A11: {n})")
        if got != n:
            malos.append(f"{tk}: {got} anulados frente a {n}")
    for tk in CORREGIDOS_A11:
        k = (tk, "dividendo_corregido")
        print(f"  {tk}: {int(av.loc[k, 'n']) if k in av.index else 0} dividendos corregidos")
    for tk in RECORTES_A11:
        k = (tk, "historia_recortada")
        print(f"  {tk}: {int(av.loc[k, 'n']) if k in av.index else 0} sesiones recortadas")
    # DECK (A11 §3.4): pendiente de mirar en el corpus. Se enseña la vela para decidir.
    d = almacen.leer_precios("DECK", "yahoo")
    d = d[(d["sesion"] >= "1998-10-07") & (d["sesion"] <= "1998-10-20")]
    print("DECK, PENDIENTE (A11 §3.4): si la vela del 1998-10-13 está rota o sin volumen, anularla:")
    print(d[["sesion", "open", "high", "low", "close", "volume", "dividendo", "split"]].to_string(index=False))
    return _falla("; ".join(malos)) if malos else 0


def comprobar_catalogo() -> int:
    from ingesta.comun.rutas import resultados_dir
    _, _, queda, proy, _ = _lista()
    c = pd.read_csv(resultados_dir("mercados_series") / "tablas" / "catalogo_agentes.csv", low_memory=False)
    print(f"catálogo de los agentes: {len(c)} filas; por tipo {c['tipo'].value_counts().to_dict() if 'tipo' in c else '-'}")
    falta = sorted(queda - set(c.get("id", c.iloc[:, 0])))
    return _falla(f"series de la curada fuera del catálogo: {falta[:10]}") if falta else 0


COMPROBACIONES = {"entorno": comprobar_entorno, "alfred": comprobar_alfred, "wdi": comprobar_wdi,
                  "rtd": comprobar_rtd, "bancos": comprobar_bancos, "base": comprobar_base,
                  "curada": comprobar_curada, "precios": comprobar_precios, "catalogo": comprobar_catalogo}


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
        return _correr([py, "-m", "pytest", "-q", "-x", "tests/ingesta/mercados_series", "tests/test_estructura.py",
                        "tests/test_docs_enlaces.py"], cwd=RAIZ, extra_env={"T1_EXIGIR_CORPUS": "1"})   # sin saltarse los de datos
    if nombre == "resumen-git":
        r = subprocess.run(["git", "status", "--porcelain"], cwd=RAIZ, capture_output=True, text=True).stdout
        print("Ficheros cambiados por la pasada (revisar con git diff y subir en un commit):\n" + (r or "(ninguno)"))
        if "02_examen_completo_LOCAL" in r:
            return _falla("el notebook completo (sin licencia) está dentro del repo: no se sube")
        return 0
    raise SystemExit(f"acción desconocida {nombre!r}")


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog=f"python -m {ESTE}", description=__doc__.split("\n")[0])
    ap.add_argument("--corte", help="corte AAAA-MM-DD (por defecto, el de config/corte.yaml)")
    ap.add_argument("--refrescar", action="store_true", help="además, todas las descargas de `refrescar`")
    ap.add_argument("--sin-referencias-nuevas", action="store_true",
                    help="examen: no bajar las referencias que falten en REVISION_CACHE (por defecto se bajan: 1-2 h)")
    ap.add_argument("--sin-examen", action="store_true")
    ap.add_argument("--sin-pruebas", action="store_true")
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
        return COMPROBACIONES[a.comprobar]()
    if a.accion:
        return accion(a.accion, [*a.resto, *otros])
    if otros:
        ap.error(f"argumentos desconocidos: {otros}")

    from ingesta.mercados_series import almacen
    corte = refrescar.validar_corte(a.corte) if a.corte else corte_mod.corte_vigente()
    lista = pasos(corte, refrescar_todo=a.refrescar, examen=not a.sin_examen,
                  descargar_referencias=not a.sin_referencias_nuevas, pruebas=not a.sin_pruebas)
    nombres = [p.nombre for p in lista]
    if a.desde:
        if a.desde not in nombres:
            ap.error(f"--desde {a.desde}: pasos posibles: {', '.join(nombres)}")
        lista = lista[nombres.index(a.desde):]
    if a.solo:
        lista = [p for p in lista if p.nombre in a.solo]
    print(f"pasada definitiva: corte {corte.date()}; {len(lista)} pasos")
    for i, p in enumerate(lista, 1):
        print(f"  {i:2d}. [{p.grupo}] {p.nombre}: python -m {p.modulo} {' '.join(p.argv)}")
    if a.plan:
        return 0
    logs = almacen.corpus_dir(almacen.TEMA) / "logs" / refrescar.CARPETA_LOGS
    if a.refrescar:   # el CSV de tickers de Yahoo que pide el paso precios-yahoo de refrescar
        fichero = logs / f"tickers_yahoo_{corte:%Y%m%d}.csv"
        logs.mkdir(parents=True, exist_ok=True)
        pd.DataFrame({"ticker": refrescar.tickers_yahoo()}).to_csv(fichero, index=False)
        lista = [Paso(p.nombre, p.grupo, tuple(str(fichero) if x.startswith("<logs/") else x for x in p.argv),
                      p.modulo, p.repetir_si, p.max_intentos, p.tolera) for p in lista]
    os.environ["PYTHONPATH"] = os.pathsep.join([str(REVISION), os.environ.get("PYTHONPATH", "")]).rstrip(os.pathsep)
    codigo = refrescar.ejecutar(lista, corte, logs)
    print("TERMINADO SIN FALLOS" if codigo == 0 else f"PARADA con código {codigo}: mira el log del último paso y "
          f"repite con --desde <paso>")
    if codigo == 0 and corte != corte_mod.corte_config():
        print(f"Si das el resultado por bueno: config/corte.yaml → \"{corte.date()}\" y commit.")
    return codigo


if __name__ == "__main__":
    raise SystemExit(main())
