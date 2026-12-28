"""Informe de una página de cada pasada: qué hay nuevo, qué ha corregido la fuente, qué se ha parado y cuánto ha tardado.

- ``foto``: al empezar, guarda en ``<corpus>/mercados_series/previa/<corte>/`` lo que había (la curada, los precios, el
  S&P 500, el catálogo y los semáforos). Son enlaces duros: no ocupan, y los datos se publican con ``os.replace``, que no
  los toca. Si se reanuda la pasada, la foto se conserva.
- ``escribir``: compara con la foto y escribe ``results/ingesta/mercados_series/pasadas/<corte>.md``. Se llama al acabar la
  cadena, también si se ha parado. Solo metadatos y recuentos, ningún valor. El detalle completo va a
  ``<corpus>/mercados_series/logs/refrescar/<corte>_detalle.csv``.

    python -m ingesta.mercados_series.informe_pasada foto|escribir --corte AAAA-MM-DD
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from ingesta.comun.rutas import ROOT, resultados_dir
from ingesta.mercados_series import almacen, pasada_definitiva, refrescar

TEMA = "mercados_series"
RESULTADOS_EXAMEN = ROOT / "notebooks" / "fase2" / "revision_mercados" / "resultados"
FICHERO_FOTO = "foto.json"
MAX_LISTA = 12                       # nombres que caben en cada apartado
CAMPOS_PRECIO = ("open", "high", "low", "close", "volume", "dividendo", "split")
TOLERANCIA = 1e-6                    # diferencia relativa que es redondeo y no una corrección


def carpeta_foto(corte: pd.Timestamp) -> Path:
    return almacen.corpus_dir(TEMA) / "previa" / f"{corte:%Y%m%d}"


def _origenes() -> dict[str, Path]:
    base = almacen.corpus_dir(TEMA)
    sp500 = almacen.corpus_dir() / "sp500_master"
    return {"base_curada.parquet": base / "series" / almacen.FICHERO_SERIES_CURADA,
            "curada_manifiesto.json": base / "series" / "curada_manifiesto.json",
            "precios_curados": base / almacen.CARPETA_PRECIOS_CURADOS,
            "sp500_miembros.parquet": sp500 / "miembros.parquet", "sp500_precios.parquet": sp500 / "precios.parquet",
            "catalogo_agentes.csv": resultados_dir(TEMA) / "tablas" / "catalogo_agentes.csv",
            "examen_series.csv": RESULTADOS_EXAMEN / "examen_series.csv",
            "examen_precios.csv": RESULTADOS_EXAMEN / "examen_precios.csv"}


def _enlazar(origen: Path, destino: Path) -> None:
    destino.parent.mkdir(parents=True, exist_ok=True)
    if origen.suffix != ".parquet":        # un CSV se puede reescribir en el sitio: copia de verdad
        shutil.copy2(origen, destino)
        return
    try:
        os.link(origen, destino)
    except OSError:
        shutil.copy2(origen, destino)


def foto(corte: pd.Timestamp, origenes: dict[str, Path] | None = None) -> Path:
    """Guarda lo que hay antes de empezar. Con la foto ya hecha (pasada reanudada) no hace nada."""
    final = carpeta_foto(corte)
    if (final / FICHERO_FOTO).is_file():
        print(f"foto previa ya hecha: {final}")
        return final
    if final.exists():
        shutil.rmtree(final)               # se quedó a medias
    hay = []
    for nombre, origen in (origenes or _origenes()).items():
        if origen.is_dir():
            for f in sorted(origen.rglob("*.parquet")):
                _enlazar(f, final / nombre / f.relative_to(origen))
        elif origen.is_file():
            _enlazar(origen, final / nombre)
        else:
            continue
        hay.append(nombre)
    final.mkdir(parents=True, exist_ok=True)
    man = final / "curada_manifiesto.json"
    previo = json.loads(man.read_text(encoding="utf-8")).get("corte_g2") if man.is_file() else None
    (final / FICHERO_FOTO).write_text(json.dumps(
        {"creada_utc": pd.Timestamp.now(tz="UTC").isoformat(timespec="seconds"), "corte_previo": previo, "contiene": hay},
        indent=1), encoding="utf-8")
    print(f"foto previa: {final} ({', '.join(hay)}); corte previo {previo}")
    return final


# --- Comparaciones ------------------------------------------------------------------------------
def _distinto(a: pd.Series, b: pd.Series) -> np.ndarray:
    x, y = a.to_numpy(float), b.to_numpy(float)
    with np.errstate(invalid="ignore"):
        return (np.isnan(x) != np.isnan(y)) | (np.abs(x - y) > TOLERANCIA * np.maximum(np.maximum(np.abs(x), np.abs(y)), 1e-9))


def _distintos_sql(campos: Sequence[str]) -> str:
    return " or ".join(f"(a.{c} is null) <> (b.{c} is null) or abs(a.{c} - b.{c}) > {TOLERANCIA} * "
                       f"greatest(abs(a.{c}), abs(b.{c}), 1e-9)" for c in campos)


def _sql(consulta: str, valores: Sequence[Any], **tablas: Path | pd.DataFrame):
    """Consulta con DuckDB sobre ficheros parquet (sin cargarlos en memoria) o tablas; ``{nombre}`` es cada una."""
    import duckdb

    con = duckdb.connect()
    con.execute("set threads=4")
    fuentes = {}
    for k, t in tablas.items():
        if isinstance(t, pd.DataFrame):
            con.register(f"t_{k}", t)
        fuentes[k] = f"t_{k}" if isinstance(t, pd.DataFrame) else f"read_parquet('{t.as_posix()}')"
    try:
        return con.execute(consulta.format(**fuentes), list(valores)).df()
    finally:
        con.close()


def comparar_series(antes: Path | pd.DataFrame, ahora: Path | pd.DataFrame, corte_previo: pd.Timestamp) -> pd.DataFrame:
    """Una fila por serie: ``nuevas`` (publicadas después del corte previo), ``de_periodos_viejos`` (de ellas, revisiones de
    periodos que ya estaban), ``cambia_valor``, ``cambia_fecha``, ``quitadas`` y ``anadidas_atras`` (con fecha anterior
    al corte previo). Las cuatro últimas son cambios en lo ya publicado."""
    return _sql(f"""with t as (select serie, max(fecha_referencia) tope from {{antes}} group by 1),
        m as (select coalesce(a.serie, b.serie) serie, coalesce(a.fecha_referencia, b.fecha_referencia) ref,
            a.serie is null and b.fecha_publicacion > ? nueva, a.serie is not null en_a, b.serie is not null en_b,
            {_distintos_sql(["valor"])} cambia, a.fecha_publicacion is distinct from b.fecha_publicacion fecha
            from {{antes}} a full join {{ahora}} b on a.serie = b.serie and a.fecha_referencia = b.fecha_referencia
            and a.vintage = b.vintage)
        select m.serie, count(*) filter (where nueva) nuevas, count(*) filter (where nueva and ref <= tope) de_periodos_viejos,
            count(*) filter (where en_a and en_b and cambia) cambia_valor,
            count(*) filter (where en_a and en_b and fecha) cambia_fecha, count(*) filter (where not en_b) quitadas,
            count(*) filter (where not en_a and not nueva) anadidas_atras
        from m left join t on m.serie = t.serie group by 1 order by 1""", [corte_previo], antes=antes,
                ahora=ahora).set_index("serie").astype(int)


def comparar_precios(antes: pd.DataFrame | None, ahora: pd.DataFrame | None, corte_previo: pd.Timestamp) -> dict[str, Any]:
    """Lo mismo para un ticker, por sesión."""
    molde = (ahora if antes is None else antes).iloc[:0]
    a, b = ((molde if d is None else d).set_index("sesion") for d in (antes, ahora))
    comunes = a.index.intersection(b.index)
    x, y = a.loc[comunes], b.loc[comunes]
    campos = [c for c in CAMPOS_PRECIO if len(comunes) and _distinto(x[c], y[c]).any()]
    solo_b = b.loc[b.index.difference(a.index)]
    nuevas = int((solo_b["fecha_publicacion"] > corte_previo).sum())
    cambian = np.zeros(len(comunes), dtype=bool)
    for c in campos:
        cambian |= _distinto(x[c], y[c])
    return {"nuevas": nuevas, "cambia_valor": int(cambian.sum()), "campos": "+".join(campos),
            "cambia_fecha": int((x["fecha_publicacion"] != y["fecha_publicacion"]).sum()),
            "quitadas": len(a.index.difference(b.index)), "anadidas_atras": len(solo_b) - nuevas}


def _comparar_carpetas(antes: Path, ahora: Path, corte_previo: pd.Timestamp) -> pd.DataFrame:
    ficheros = {r: {f.relative_to(r).as_posix() for f in r.rglob("*.parquet")} for r in (antes, ahora)}
    filas = {}
    for rel in sorted(ficheros[antes] | ficheros[ahora]):
        d = [pd.read_parquet(r / rel, columns=["sesion", "fecha_publicacion", *CAMPOS_PRECIO])
             if rel in ficheros[r] else None for r in (antes, ahora)]
        filas[almacen.ticker_de_fichero(Path(rel).stem)] = comparar_precios(d[0], d[1], corte_previo)
    return pd.DataFrame.from_dict(filas, orient="index")


def comparar_sp500(antes: Path | pd.DataFrame, ahora: Path | pd.DataFrame, corte_previo: pd.Timestamp) -> dict[str, int]:
    difs = _distintos_sql(CAMPOS_PRECIO)
    return _sql(f"""with m as (select coalesce(a.ticker, b.ticker) tk, a.ticker is null and b.fecha_publicacion > ? nueva,
            a.ticker is null and b.fecha_publicacion <= ? atras, b.ticker is null quitada,
            a.ticker is not null and b.ticker is not null and ({difs}) cambia
            from {{antes}} a full join {{ahora}} b on a.ticker = b.ticker and a.sesion = b.sesion)
        select count(*) filter (where nueva) nuevas, count(distinct tk) filter (where nueva) empresas_nuevas,
            count(*) filter (where cambia) cambia_valor, count(distinct tk) filter (where cambia) empresas_cambian,
            count(*) filter (where quitada) quitadas, count(*) filter (where atras) anadidas_atras,
            count(distinct tk) filter (where atras) empresas_atras from m""", [corte_previo] * 2, antes=antes,
                ahora=ahora).iloc[0].astype(int).to_dict()


def comparar_miembros(antes: pd.DataFrame, ahora: pd.DataFrame, corte_previo: pd.Timestamp) -> tuple[list[str], int]:
    """Altas y bajas nuevas (texto) y cuántos cambios hay en las ya publicadas."""
    def eventos(d: pd.DataFrame) -> set[tuple[str, str, pd.Timestamp]]:
        t = d.drop_duplicates(["id", "alta"], keep="last")
        nombre = t["ticker"].fillna(t["id"])
        return ({(f"entra {n}", i, f) for n, i, f in zip(nombre, t["id"], t["alta"], strict=True)}
                | {(f"sale {n}", i, f) for n, i, f in zip(nombre, t["id"], t["baja"], strict=True) if pd.notna(f)})
    a, b = ({(e[0].split()[0], *e[1:]): e[0] for e in eventos(d)} for d in (antes, ahora))
    nuevos = sorted((f, txt) for (_, _, f), txt in ((k, b[k]) for k in b.keys() - a.keys()) if f > corte_previo)
    viejos = sum(1 for k in a.keys() ^ b.keys() if k[2] <= corte_previo)
    return [f"{f:%Y-%m-%d} {txt}" for f, txt in nuevos], viejos


def paradas(curada: Path | pd.DataFrame, corte: pd.Timestamp) -> dict[str, str]:
    """Series que en ``corte`` deberían haber avanzado y no lo han hecho (la misma regla que avisa a los agentes).

    Basta con el final de cada una: la última versión de sus últimas fechas de referencia."""
    from ingesta.mercados_series import tools

    d = _sql("""select serie, fecha_referencia, fecha_publicacion, valor from {t} where fecha_publicacion <= ?
        qualify row_number() over (partition by serie, fecha_referencia order by fecha_publicacion desc) = 1
            and dense_rank() over (partition by serie order by fecha_referencia desc) <= 200
        order by serie, fecha_referencia""", [corte], t=curada)
    out = {}
    for s, g in d.groupby("serie", sort=True):
        if tools._sin_aviso_atraso(str(s)):
            continue
        if tools._aviso_atraso_serie(str(s), g, corte) or tools._aviso_atraso_periodica(str(s), g, corte):
            out[str(s)] = f"{g['fecha_referencia'].max():%Y-%m-%d}"
    return out


def comparar_semaforos(antes: pd.DataFrame, ahora: pd.DataFrame, clave: Sequence[str]) -> pd.DataFrame:
    """Filas cuyo semáforo cambia (o que aparecen o desaparecen): ``clave, antes, ahora``."""
    a, b = (d.drop_duplicates(list(clave)).set_index(list(clave))["semaforo"].rename(n)
            for d, n in ((antes, "antes"), (ahora, "ahora")))
    m = pd.concat([a, b], axis=1).fillna("(no estaba)")
    m.loc[~m.index.isin(b.index), "ahora"] = "(ya no está)"
    return m[m["antes"] != m["ahora"]].reset_index()


def leer_pasos(corte: pd.Timestamp, desde: pd.Timestamp | None) -> pd.DataFrame:
    """Filas de ``refrescar_estado.csv`` de esta pasada, con los segundos de cada una."""
    r = almacen.corpus_dir(TEMA) / "logs" / refrescar.FICHERO_ESTADO
    if not r.is_file():
        return pd.DataFrame(columns=[*refrescar.COLUMNAS_ESTADO, "segundos"])
    d = pd.read_csv(r, dtype={"corte": str})
    d["inicio"], d["fin"] = (pd.to_datetime(d[c], utc=True) for c in ("inicio", "fin"))
    d = d[d["corte"] == f"{corte:%Y%m%d}"]
    if desde is not None:
        d = d[d["inicio"] >= desde - pd.Timedelta(hours=1)]      # la foto es el segundo paso
    return d.assign(segundos=(d["fin"] - d["inicio"]).dt.total_seconds()).reset_index(drop=True)


def fuentes_sin_datos(base: Path, corte: pd.Timestamp, desde: pd.Timestamp) -> dict[str, list[str]]:
    """Ficheros que una fuente no ha dado en esta pasada, por fuente. El paso acaba bien (se sigue con lo guardado), así
    que solo se ve en el ``.meta.json`` de cada descarga y, para los bancos centrales, en el log del paso."""
    ultimo: dict[tuple[str, str], tuple[pd.Timestamp, bool]] = {}
    for p in (base / "crudo").glob("*/*.meta.json"):
        if p.stat().st_mtime < desde.timestamp():
            continue
        m = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(m, dict) or "descargado_utc" not in m:
            continue
        clave = p.parent.name, re.sub(r"^\d{8}_", "", p.name.removesuffix(".meta.json"))
        cuando = pd.Timestamp(m["descargado_utc"])
        if clave not in ultimo or cuando >= ultimo[clave][0]:
            ultimo[clave] = cuando, bool(m.get("error"))
    r: dict[str, list[str]] = {}
    for (fuente, nombre), (_, mal) in sorted(ultimo.items()):
        if mal:
            r.setdefault(fuente, []).append(nombre)
    log = base / "logs" / refrescar.CARPETA_LOGS / f"{corte:%Y%m%d}_descargar-bancos.log"
    if log.is_file():
        intento = log.read_text(encoding="utf-8", errors="replace").rsplit("\n### ", 1)[-1]
        for linea in re.findall(r"^(?:AVISO: el sitio|NO SE HAN).*: (.+)$", intento, re.M):
            for sid in linea.split(", "):
                r.setdefault(sid.split(":")[0], []).append(sid)
    return r


# --- Texto --------------------------------------------------------------------------------------
def _n(x: float) -> str:
    return f"{int(x):,}".replace(",", ".")


def _lista(xs: Sequence[str]) -> str:
    xs = list(xs)
    resto = f" y {_n(len(xs) - MAX_LISTA)} más" if len(xs) > MAX_LISTA else ""
    return ", ".join(f"`{x}`" for x in xs[:MAX_LISTA]) + resto


def _tiempo(s: float) -> str:
    m = int(round(s / 60))
    return f"{m // 60} h {m % 60:02d} min" if m >= 60 else (f"{m} min" if m else f"{int(s)} s")


def _cambios(c: pd.DataFrame, que: str) -> list[str]:
    """Líneas sobre lo ya publicado que ha cambiado."""
    textos = (("cambia_valor", "valores corregidos"), ("cambia_fecha", "fechas de publicación cambiadas"),
              ("quitadas", "filas que ya no están"), ("anadidas_atras", "filas añadidas con fecha anterior al corte previo"))
    out = []
    for col, texto in textos:
        t = c[c[col] > 0].sort_values(col, ascending=False)
        if len(t):
            out.append(f"- {que}, {texto}: {_n(t[col].sum())} en {_n(len(t))} ({_lista(t.index)}).")
    return out


def redactar(corte: pd.Timestamp, r: dict[str, Any]) -> str:
    pasos: pd.DataFrame = r["pasos"]
    ultimos = pasos.drop_duplicates("paso", keep="last")
    mal = ultimos[ultimos["codigo"] != 0]
    faltan = [p for p in r.get("plan") or [] if p not in set(ultimos["paso"])]
    estado = "sin pasos registrados" if pasos.empty else (
        f"PARADA en `{mal['paso'].iloc[-1]}`" if len(mal) else
        "sin plan apuntado: no se sabe si está completa" if not r.get("plan") else
        f"a medias, faltan {len(faltan)} pasos de {len(r['plan'])} ({_lista(faltan)})" if faltan else
        "completa, sin fallos pendientes")
    ln = [f"# Pasada de datos {corte:%Y-%m-%d}", "",
          f"Estado: **{estado}**. Corte anterior: {r.get('corte_previo') or 'desconocido'}. "
          f"Tiempo de los pasos: {_tiempo(pasos['segundos'].sum())}. Los datos no están aquí, solo su recuento.", ""]
    ln += ["## Datos nuevos", ""]
    s, p = r.get("series"), r.get("precios")
    if s is not None:
        con = s[s["nuevas"] > 0]
        ln.append(f"- Series: {_n(len(con))} de {_n(len(s))} con datos nuevos ({_n(con['nuevas'].sum())} filas; "
                  f"{_n(con['de_periodos_viejos'].sum())} son revisiones normales de periodos que ya estaban).")
    if p is not None:
        con = p[p["nuevas"] > 0]
        ln.append(f"- Precios: {_n(len(con))} de {_n(len(p))} con sesiones nuevas ({_n(con['nuevas'].sum())}).")
    if "sp500" in r:
        x = r["sp500"]
        ln.append(f"- S&P 500: {_n(x['nuevas'])} sesiones nuevas de {_n(x['empresas_nuevas'])} empresas. Cambios del índice: "
                  f"{'; '.join(r['sp500_eventos']) or 'ninguno'}.")
    if s is None and p is None:
        ln.append("- Sin comparar: la pasada no llegó a renovar los datos o falta la foto previa.")
    ln += ["", "## Datos ya publicados que han cambiado", ""]
    cambios = (_cambios(s, "Series") if s is not None else []) + (_cambios(p, "Precios") if p is not None else [])
    if "sp500" in r:
        x = r["sp500"]
        if x["cambia_valor"] or x["quitadas"] or x["anadidas_atras"] or r["sp500_viejos"]:
            cambios.append(f"- S&P 500: {_n(x['cambia_valor'])} sesiones corregidas en {_n(x['empresas_cambian'])} empresas; "
                           f"{_n(x['quitadas'])} quitadas; {_n(x['anadidas_atras'])} añadidas hacia atrás en "
                           f"{_n(x['empresas_atras'])} empresas; {_n(r['sp500_viejos'])} altas o bajas viejas cambiadas.")
    if r.get("revisiones_yahoo"):
        cambios.append(f"- Yahoo ha retocado {_n(r['revisiones_yahoo'])} datos ya guardados: se conserva lo guardado y "
                       f"quedan anotados en `logs/revisiones_precios_yahoo.csv`.")
    ln += cambios or ["Ninguno."]
    ln += ["", "## No han avanzado y deberían", ""]
    par, antes = r.get("paradas", {}), r.get("paradas_antes", {})
    nuevas, viejas = [x for x in par if x not in antes], [x for x in par if x in antes]
    if nuevas:
        ln.append(f"- Series paradas desde esta pasada ({len(nuevas)}): " + _lista([f"{x} ({par[x]})" for x in nuevas]) + ".")
    if viejas:
        ln.append(f"- Series que ya estaban paradas ({len(viejas)}): " + _lista([f"{x} ({par[x]})" for x in viejas]) + ".")
    if r.get("precios_cortos"):
        ln.append(f"- Precios que no llegan al corte ({len(r['precios_cortos'])}): " + _lista(r["precios_cortos"]) + ".")
    if not (par or r.get("precios_cortos")):
        ln.append("Ninguno.")
    ln += ["", "## Cambios de semáforo", ""]
    sem = r.get("semaforos")
    if sem is None:
        ln.append("Sin examen en esta pasada.")
    elif sem.empty:
        ln.append("Ninguno.")
    else:
        for (a, b), g in sem.groupby(["antes", "ahora"], sort=True):
            ln.append(f"- {a} → {b}: {len(g)} ({_lista(g['id'])}).")
    ln += ["", "## Fallos", ""]
    fallos = pasos[pasos["codigo"] != 0]
    for f in fallos.itertuples():
        arreglado = "resuelto al repetirlo" if f.paso not in set(mal["paso"]) else "**sin resolver**"
        ln.append(f"- `{f.paso}` ({f.inicio:%Y-%m-%d %H:%M} UTC, código {f.codigo}): {arreglado}. Log: `{f.log}`.")
    if r.get("tickers_mal"):
        ln.append(f"- Yahoo no ha dado, o el almacén no ha aceptado, {len(r['tickers_mal'])} tickers (se conserva lo "
                  f"guardado): {_lista(r['tickers_mal'])}.")
    if r.get("tickers_baja"):
        ln.append(f"- Yahoo ha borrado la historia de {len(r['tickers_baja'])} tickers (posibles bajas; se conserva lo guardado y "
                  f"no avanzan): {_lista(r['tickers_baja'])}.")
    if r.get("eventos_yahoo"):
        ln.append(f"- Eventos que Yahoo da y no aplica a sus precios, corregidos sin tocar lo guardado: {'; '.join(r['eventos_yahoo'])}.")
    if r.get("sin_datos"):
        ln.append("- Fuentes que no han dejado descargar (se sigue con lo guardado): "
                  + "; ".join(f"{f} ({_lista(x)})" for f, x in r["sin_datos"].items()) + ".")
    if fallos.empty and not any(r.get(k) for k in ("tickers_mal", "tickers_baja", "eventos_yahoo", "sin_datos")):
        ln.append("Ninguno.")
    ln += ["", "## Duración por paso", "", "| Paso | Tiempo | Veces |", "|---|---:|---:|"]
    t = pasos.groupby("paso", sort=False)["segundos"].agg(["sum", "size"])
    for paso, f in t[t["sum"] >= 60].iterrows():
        ln.append(f"| {paso} | {_tiempo(f['sum'])} | {int(f['size'])} |")
    cortos = t[t["sum"] < 60]
    if len(cortos):
        ln.append(f"| los otros {len(cortos)} pasos | {_tiempo(cortos['sum'].sum())} | {int(cortos['size'].sum())} |")
    return "\n".join(ln) + "\n"


# --- Reunirlo todo ------------------------------------------------------------------------------
def reunir(corte: pd.Timestamp) -> dict[str, Any]:
    previa, o = carpeta_foto(corte), _origenes()
    info = json.loads((previa / FICHERO_FOTO).read_text(encoding="utf-8")) if (previa / FICHERO_FOTO).is_file() else {}
    creada = pd.Timestamp(info["creada_utc"]) if info else None
    r: dict[str, Any] = {"pasos": leer_pasos(corte, creada), "plan": pasada_definitiva.leer_plan(corte),
                         "corte_previo": info.get("corte_previo")}
    if creada is not None:
        r["sin_datos"] = fuentes_sin_datos(almacen.corpus_dir(TEMA), corte, creada)
    if not info.get("corte_previo"):
        return r
    cp, bien = pd.Timestamp(info["corte_previo"]), r["pasos"]
    hechos = set(bien.drop_duplicates("paso", keep="last").query("codigo == 0")["paso"])
    if "curar" in hechos:
        a, b = previa / "base_curada.parquet", o["base_curada.parquet"]
        r |= {"series": comparar_series(a, b, cp), "paradas": paradas(b, corte), "paradas_antes": paradas(a, cp)}
    if "curar-precios" in hechos:
        r["precios"] = _comparar_carpetas(previa / "precios_curados", o["precios_curados"], cp)
        av = pd.read_csv(resultados_dir(TEMA) / "tablas" / "precios_curados_avisos.csv", dtype=str)
        r["precios_cortos"] = [f"{x.ticker} ({x.primera})" for x in av[av["tipo"] == "no_llega_corte"].itertuples()]
    if "sp500-master" in hechos and (previa / "sp500_precios.parquet").is_file():
        r["sp500"] = comparar_sp500(previa / "sp500_precios.parquet", o["sp500_precios.parquet"], cp)
        r["sp500_eventos"], r["sp500_viejos"] = comparar_miembros(
            pd.read_parquet(previa / "sp500_miembros.parquet"), pd.read_parquet(o["sp500_miembros.parquet"]), cp)
    if "examen" in hechos and (previa / "examen_series.csv").is_file():
        partes = []
        for f, clave in (("examen_series.csv", ("serie", "ventana")), ("examen_precios.csv", ("id",))):
            d = comparar_semaforos(*(pd.read_csv(x, low_memory=False) for x in (previa / f, o[f])), clave)
            d["id"] = d["id"] if "id" in d else d["serie"] + " · " + d["ventana"].astype(str)
            partes.append(d[["id", "antes", "ahora"]])
        r["semaforos"] = pd.concat(partes, ignore_index=True)
    logs = almacen.corpus_dir(TEMA) / "logs"
    reg = logs / f"yahoo_refresco_{corte:%Y%m%d}.jsonl"
    if reg.is_file():
        d = pd.read_json(reg, lines=True, dtype=False).drop_duplicates("ticker", keep="last")
        r["tickers_mal"] = sorted(d.loc[d["estado"] != "ok", "ticker"])
        if "avisos" in d:
            from ingesta.mercados_series.proveedores import yahoo
            r["tickers_baja"] = sorted(d.loc[d["avisos"].astype(str).str.contains(yahoo.AVISO_SIN_ENLAZAR, regex=False), "ticker"])
            r["eventos_yahoo"] = [f"{f.ticker} ({av.split(': ', 1)[1]})" for f in d.sort_values("ticker").itertuples()
                                  if isinstance(f.avisos, list) for av in f.avisos if av.startswith(yahoo.AVISO_EVENTO)]
    rev = logs / "revisiones_precios_yahoo.csv"
    if rev.is_file():
        r["revisiones_yahoo"] = int((pd.to_datetime(pd.read_csv(rev, usecols=["detectado"])["detectado"], utc=True) >= creada).sum())
    return r


def _detalle(corte: pd.Timestamp, r: dict[str, Any]) -> Path:
    partes = [r[k].rename_axis("id").reset_index().assign(tipo=k) for k in ("series", "precios") if k in r]
    if "semaforos" in r:
        partes.append(r["semaforos"].assign(tipo="semaforo"))
    partes += [pd.DataFrame({"id": list(r[k]), "hasta": list(r[k].values()), "tipo": k}) for k in ("paradas",) if r.get(k)]
    ruta = almacen.corpus_dir(TEMA) / "logs" / refrescar.CARPETA_LOGS / f"{corte:%Y%m%d}_detalle.csv"
    ruta.parent.mkdir(parents=True, exist_ok=True)
    (pd.concat(partes, ignore_index=True) if partes else pd.DataFrame()).to_csv(ruta, index=False, encoding="utf-8")
    return ruta


def escribir(corte: pd.Timestamp, destino: Path | None = None) -> Path:
    r = reunir(corte)
    destino = destino or resultados_dir(TEMA) / "pasadas" / f"{corte:%Y-%m-%d}.md"
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(redactar(corte, r), encoding="utf-8", newline="\n")
    print(f"informe de la pasada: {destino}; detalle: {_detalle(corte, r)}")
    return destino


def main(argv: Sequence[str] | None = None) -> int:
    from ingesta.mercados_series import corte as corte_mod

    p = argparse.ArgumentParser(prog="python -m ingesta.mercados_series.informe_pasada", description=__doc__.split("\n")[0])
    p.add_argument("accion", choices=("foto", "escribir"))
    p.add_argument("--corte", help="por defecto, el vigente")
    a = p.parse_args(argv)
    corte = refrescar.validar_corte(a.corte) if a.corte else corte_mod.corte_vigente()
    foto(corte) if a.accion == "foto" else escribir(corte)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
