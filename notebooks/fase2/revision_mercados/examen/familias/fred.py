"""Familias 1, 2 y 7 del examen completo: FRED con ALFRED, FRED con calendario o regla, y derivadas (PRUEBA).

Generaliza a TODAS las series de estas familias lo que el boceto hizo con 7 variables (``muestra_eeuu`` y
``alfred``): la muestra pública se baja del formulario de ALFRED (sin clave) y se fecha con el código del repo; la
referencia es ALFRED (y, en las diarias del H.15, la fecha oficial de publicación del H.15 que guarda ALFRED).

Interfaz (``familias/__init__.py``): ``FAMILIAS``, ``DESCRIPCION``, ``descargar``, ``cargar_muestra``,
``referencia``. Las medidas, vectorizadas, están en ``fred_medidas.py``.

Ejecutar desde ``notebooks/fase2/revision_mercados`` (con ``REVISION_CACHE`` fuera del repo)::

    python -m examen.familias.fred descargar [--ids fred:PAYEMS,fred:DGS10] [--log ruta]
    python -m examen.familias.fred probar fred:PAYEMS fred:GDPC1 ...
"""
from __future__ import annotations

import argparse
import json
import time
from functools import lru_cache
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

from .. import caducidad, contrato, muestra_eeuu, universo
from . import Pendiente, Referencia

FAMILIAS = (1, 2, 7)

DESCRIPCION: dict[int, str] = {
    1: ("**FRED con ALFRED** (`vintage_exacto`, 160 series y las 3 proyecciones del SEP). El pipeline carga TODAS las "
        "vintages de ALFRED: cada valor nuevo o revisado es una fila con `vintage = realtime_start` y la hora del "
        "publicador; lo anterior a la primera vintage lleva el valor de esa vintage con la regla previa (aviso "
        "«anterior a ALFRED»).\n\n"
        "Referencia: el **tiempo real de ALFRED** bajado por otro camino (formulario público, sin clave). Se mide: "
        "periodos visibles antes que en ALFRED (`ref_n_antes`), fuga de valor (lo que sirve el repo en su fecha frente "
        "a lo que ALFRED tenía entonces), lo anterior a ALFRED, el tamaño de las revisiones (en desviaciones robustas "
        "de la variación) y los cambios de base sin marcar."),
    2: ("**FRED con calendario o regla** (64 series: H.15, H.10, Moody's, NY Fed, cierres de mercado y `lag_fijo`). "
        "El pipeline sirve los valores vigentes con vintage `unico` y una fecha por regla (hora del publicador, cierre "
        "del mercado + 30 min o fin del periodo + lag), retrasada con las excepciones medidas en ALFRED "
        "(`config/excepciones_publicacion.csv`).\n\n"
        "Referencia: la **primera vintage de ALFRED** de cada día o periodo y, en las del H.15, la **fecha oficial "
        "de publicación del H.15** (cuando ALFRED cargaba un día tarde, la regla es la correcta: `ref_va_tarde_n`). "
        "Se mide la fecha de la regla frente a ALFRED (`ref_n_antes`, `prudencia_mediana_dias`) y lo anterior a la "
        "primera vintage, que no se puede medir («fecha sin medir»)."),
    7: ("**Derivadas** (7 de `calculo_propio`: diferenciales A − B y la volatilidad realizada del S&P 500). El "
        "pipeline las recalcula con sus componentes de la base; la fecha es la máxima de las de sus componentes "
        "(`contrato.fecha_publicacion_derivada`).\n\n"
        "Referencia: la derivada **recalculada aquí** con los componentes de la muestra, y la **serie equivalente "
        "que calcula FRED** donde existe (`BAA10Y`, `T10YFF`, `T5YFF`, `CPFF`, desde ALFRED): valores distintos "
        "(`DISTINTO_REF`) y fecha. `VOLREAL21_GSPC` usa ^GSPC de Yahoo: queda pendiente del corpus."),
}

#: series de FRED que calculan la misma diferencia que una derivada propia (``fuentes.fred.pares_derivadas``)
EQUIVALENTE_FRED = {"deriv:DBAA-DGS10": "fred:BAA10Y", "deriv:DGS10-DFF": "fred:T10YFF",
                    "deriv:DGS5-DFF": "fred:T5YFF", "deriv:DCPF3M-DFF": "fred:CPFF"}
SIN_MUESTRA = {"deriv:VOLREAL21_GSPC": "usa yf:^GSPC (Yahoo, licencia restrictiva y sin API abierta): solo con el corpus"}
#: diarias cuyo «Initial Release Only» no se baja (con las tandas de 450 vintages costaría otro tanto; el doble
#: cálculo de la primera publicación ya se hizo en el boceto con DGS10 y T10Y2Y)
PRIMERA_SOLO_NO_DIARIAS = True


# --------------------------------------------------------------------------- #
# Catálogo (leído del YAML, sin importar el pipeline: la descarga no lo necesita)
# --------------------------------------------------------------------------- #
@lru_cache(maxsize=1)
def _catalogo_yaml() -> dict[str, dict]:
    return yaml.safe_load((universo.CONFIG / "catalogo_series.yaml").read_text(encoding="utf-8"))["series"]


def entrada(id_: str) -> dict[str, Any]:
    return _catalogo_yaml()[id_]


def alfred_id(id_: str) -> str:
    """Id de ALFRED (``id_origen``) de una serie ``fred:``."""
    return str(entrada(id_).get("id_origen") or id_.split(":", 1)[1])


def componentes(id_: str) -> list[str]:
    return list(entrada(id_).get("componentes") or [])


def ids_familias() -> list[str]:
    return universo.de_familia(*FAMILIAS)


def ids_alfred_necesarios(ids: list[str] | None = None) -> list[str]:
    """Series ``fred:`` que hay que bajar de ALFRED para ``ids`` (componentes y equivalentes de las derivadas)."""
    out: list[str] = []
    for i in ids or ids_familias():
        if i.startswith("fred:"):
            out.append(i)
        elif i in SIN_MUESTRA:
            continue
        else:
            out += [c for c in componentes(i) if c.startswith("fred:")]
            if i in EQUIVALENTE_FRED:
                out.append(EQUIVALENTE_FRED[i])
    return list(dict.fromkeys(out))


# --------------------------------------------------------------------------- #
# Descarga
# --------------------------------------------------------------------------- #
def _quiere_primera(sid: str) -> bool:
    """«Initial Release Only» solo en las no diarias y no re-estimadas (en NFCI da HTTP 504 incluso en tandas de 50)."""
    e = entrada(sid)
    return not ((e.get("frecuencia") == "diaria" and PRIMERA_SOLO_NO_DIARIAS) or e.get("reestimada"))


def _completa(aid: str, sid: str) -> bool:
    c = muestra_eeuu.carpeta(aid)
    ok = (c / "tiempo_real.ok").exists()
    if _quiere_primera(sid) and not muestra_eeuu._meta(aid).get("sin_primera"):
        ok &= (c / "primera_publicacion.ok").exists()
    return ok


def _estado_previo(aid: str) -> dict[str, Any]:
    return muestra_eeuu._meta(aid).get("estado_descarga") or {}


#: tamaños de tanda que se prueban si ALFRED da un error 500 con la descarga entera (índices re-estimados enteros,
#: como NFCI: cada vintage trae toda la historia y el fichero es enorme)
TANDAS_500 = (200, 50)


def _zip_con_tandas(aid: str, tipo: str, n_vintages: int) -> None:
    try:
        muestra_eeuu._zip_formulario(aid, tipo)
        return
    except RuntimeError as e:
        if "500" not in str(e):
            raise
        ultimo: Exception = e
    base = {muestra_eeuu.TIPO_TIEMPO_REAL: "tiempo_real", muestra_eeuu.TIPO_PRIMERA: "primera_publicacion"}[tipo]
    for tam in TANDAS_500:
        if tam >= n_vintages:
            continue
        for f in muestra_eeuu.carpeta(aid).glob(f"{base}_*.zip"):   # tandas de otro tamaño: fuera
            f.unlink()
        muestra_eeuu._guardar_meta(aid, max_vintages_formulario=tam)
        try:
            muestra_eeuu._zip_formulario(aid, tipo)
            return
        except RuntimeError as e:
            if "500" not in str(e):
                raise
            ultimo = e
    raise ultimo


def descargar_uno(sid: str) -> dict[str, Any]:
    """Baja (o lee de la caché) la página del formulario, el tiempo real y la primera publicación de una ``fred:``."""
    aid = alfred_id(sid)
    diaria = entrada(sid).get("frecuencia") == "diaria"
    p0, t0 = muestra_eeuu._peticiones[0], time.monotonic()
    fila = {"serie": sid, "alfred_id": aid, "estado": "ok", "motivo": ""}
    previo = _estado_previo(aid)
    if previo.get("estado") in ("sin_api",):       # ALFRED no tenía la serie: solo se vuelve a preguntar con otro corte
        if not caducidad.vieja(caducidad.dia(previo.get("cuando"))):
            return fila | {"estado": previo["estado"], "motivo": previo.get("motivo", ""), "peticiones": 0, "segundos": 0}
        (muestra_eeuu.carpeta(aid) / "downloaddata.html").unlink(missing_ok=True)
    try:
        sin_renovar = muestra_eeuu.renovar(aid)
        html = muestra_eeuu._pagina_descarga(aid)
        if "form_selected_vintage_dates" not in html:
            f = muestra_eeuu.carpeta(aid) / "downloaddata.html"
            reto = any(x in html.lower() for x in ("captcha", "challenge", "are you a robot", "access denied"))
            if reto:
                f.unlink(missing_ok=True)       # no se guarda un reto: se declara
                raise muestra_eeuu.Bloqueada("reto anti-robots en el formulario de ALFRED")
            raise muestra_eeuu.SinSerie("el formulario de ALFRED no tiene vintages para esta serie")
        vint = muestra_eeuu.vintage_dates(aid)
        if diaria and len(vint) > 450 and not muestra_eeuu._meta(aid).get("max_vintages_formulario"):
            muestra_eeuu._guardar_meta(aid, max_vintages_formulario=450)   # medido en el boceto: ahorra una petición
        if entrada(sid).get("reestimada") and len(vint) > 50 \
                and not muestra_eeuu._meta(aid).get("max_vintages_formulario"):
            # re-estimados enteros (NFCI y subíndices): la descarga entera da HTTP 500 (medido el 2026-12-22)
            muestra_eeuu._guardar_meta(aid, max_vintages_formulario=50)   # lo que pide ALFRED (medido en NFCI)
        _zip_con_tandas(aid, muestra_eeuu.TIPO_TIEMPO_REAL, len(vint))
        if _quiere_primera(sid):
            try:
                _zip_con_tandas(aid, muestra_eeuu.TIPO_PRIMERA, len(vint))
            except RuntimeError as e:
                # «Initial Release Only» es solo un contraste (``referencia`` no lo usa): su fallo no para la serie
                fila["motivo"] = f"sin «Initial Release Only» ({str(e)[:120]})"
                muestra_eeuu._guardar_meta(aid, sin_primera=str(e)[:200])
        fila["n_vintages"] = len(vint)
        fila["motivo"] = "; ".join(x for x in (sin_renovar, fila["motivo"]) if x)
    except muestra_eeuu.Bloqueada as e:
        fila |= {"estado": "bloqueada", "motivo": str(e)[:200]}
    except muestra_eeuu.SinSerie as e:
        fila |= {"estado": "sin_api", "motivo": str(e)[:200]}
    except Exception as e:  # noqa: BLE001 - se registra y se sigue con la siguiente
        fila |= {"estado": "error", "motivo": f"{type(e).__name__}: {str(e)[:200]}"}
    fila |= {"peticiones": muestra_eeuu._peticiones[0] - p0, "segundos": round(time.monotonic() - t0, 1)}
    muestra_eeuu._guardar_meta(aid, estado_descarga={k: fila[k] for k in ("estado", "motivo")}
                               | {"cuando": pd.Timestamp.now(tz="UTC").isoformat()})
    return fila


def _oficiales() -> list[dict[str, Any]]:
    """Fechas oficiales del H.15 y de la H.10 (las guarda ALFRED: «Release Dates», rid=18 y 17)."""
    from . import fred_medidas
    out = []
    for pub, rid in fred_medidas.RELEASES.items():
        f = {"serie": f"oficial:{pub}_release_dates", "estado": "ok", "motivo": ""}
        try:
            f["n"] = fred_medidas.bajar_fechas_oficiales(rid)
        except muestra_eeuu.Bloqueada as e:
            f |= {"estado": "bloqueada", "motivo": str(e)}
        except Exception as e:  # noqa: BLE001
            f |= {"estado": "error", "motivo": str(e)[:200]}
        out.append(f)
    return out


def descargar(ids: list[str] | None = None, *, log: Path | None = None) -> pd.DataFrame:
    """Una fila por id de ``ids`` (por defecto, las 231 series de las familias 1, 2 y 7): ``serie, estado, motivo,
    peticiones, segundos``. Reanudable: lo que tiene su ``.ok`` en la caché no se vuelve a pedir."""
    ids = ids or ids_familias()
    necesarios = ids_alfred_necesarios(ids)

    def anota(txt: str) -> None:
        if log:
            with open(log, "a", encoding="utf-8") as f:
                f.write(f"{pd.Timestamp.now(tz='UTC'):%Y-%m-%d %H:%M:%S} {txt}\n")

    por_alfred: dict[str, dict] = {}
    of = _oficiales()
    anota(f"fechas oficiales (H.15, H.10): {of}")
    bloqueo = ""
    for k, sid in enumerate(necesarios, 1):
        if bloqueo:   # tras un 403/429/reto no se sigue pidiendo al mismo host: se declara y se para
            por_alfred[sid] = {"serie": sid, "estado": "bloqueada", "motivo": f"no se pide: {bloqueo}",
                               "peticiones": 0, "segundos": 0.0}
            continue
        r = descargar_uno(sid)
        por_alfred[sid] = r
        if r["estado"] == "bloqueada":
            bloqueo = f"ALFRED bloqueó la petición de {sid} ({r['motivo']})"
        anota(f"[{k}/{len(necesarios)}] {sid}: {r['estado']} {r.get('n_vintages', '')} vintages, "
              f"{r['peticiones']} peticiones, {r['segundos']} s {r['motivo']}")
    filas = []
    for i in ids:
        if i in SIN_MUESTRA:
            filas.append({"serie": i, "estado": "pendiente_corpus", "motivo": SIN_MUESTRA[i], "peticiones": 0,
                          "segundos": 0.0})
            continue
        partes = [i] if i.startswith("fred:") else [c for c in componentes(i) if c.startswith("fred:")]
        rs = [por_alfred[p] for p in partes]
        malos = [r for r in rs if r["estado"] != "ok"]
        avisos = malos or [r for r in rs if "sin renovar" in r["motivo"]]
        filas.append({"serie": i, "estado": malos[0]["estado"] if malos else "ok",
                      "motivo": "; ".join(f"{r['serie']}: {r['motivo']}" for r in avisos),
                      "peticiones": sum(r["peticiones"] for r in rs), "segundos": sum(r["segundos"] for r in rs)})
    out = pd.DataFrame(filas, columns=["serie", "estado", "motivo", "peticiones", "segundos"])
    anota(f"FIN: {out['estado'].value_counts().to_dict()}")
    return out


def estado_cache(ids: list[str] | None = None) -> pd.DataFrame:
    """Estado de la descarga leído de la caché, sin red."""
    filas = []
    for sid in ids_alfred_necesarios(ids):
        aid = alfred_id(sid)
        e = _estado_previo(aid)
        filas.append({"serie": sid, "completa": _completa(aid, sid), "estado": e.get("estado", "pendiente"),
                      "motivo": e.get("motivo", "")})
    return pd.DataFrame(filas)


def disponible(sid: str) -> bool:
    """¿Está el tiempo real de ``sid`` en la caché? (sin red)."""
    return (muestra_eeuu.carpeta(alfred_id(sid)) / "tiempo_real.ok").exists()


# --------------------------------------------------------------------------- #
# Muestra pública fechada con el código del repo
# --------------------------------------------------------------------------- #
def _pendiente_si_falta(sid: str) -> None:
    e = _estado_previo(alfred_id(sid))
    if e.get("estado") in ("bloqueada", "sin_api", "error"):
        raise Pendiente(f"{sid}: ALFRED {e['estado']} ({e.get('motivo', '')})")
    if not disponible(sid):
        raise Pendiente(f"{sid}: sin descargar todavía de ALFRED (descargar)")


@lru_cache(maxsize=48)
def _muestra(id_: str, corte: pd.Timestamp) -> pd.DataFrame:
    if id_ in SIN_MUESTRA:
        raise Pendiente(SIN_MUESTRA[id_])
    if id_.startswith("fred:"):
        _pendiente_si_falta(id_)
        # la fecha que ve el agente: la base y, encima, las capas de la curada (reglas conservadoras, tramo no
        # fiable, H.15 diario antes de 2006-03-02, reconstruidas), como en la familia 5
        from .oficiales_fuentes import capa_curada
        return contrato.validar(capa_curada(muestra_eeuu.cargar(id_, corte)))
    # derivada A − B: el código del repo (``base.derivar_diferencias``) sobre las muestras de sus componentes
    from ingesta.mercados_series import base, catalogo
    cat = catalogo.cargar_catalogo()
    comp = pd.concat([_muestra(c, corte) for c in componentes(id_)], ignore_index=True)
    comp = comp.drop(columns=["origen"])
    t, info = base.derivar_diferencias(comp, {id_: cat[id_]})
    if not info.get(id_, {}).get("recalculada"):
        raise Pendiente(f"{id_}: el repo no la recalcula con la muestra ({info.get(id_)})")
    t = t[t["serie"] == id_].copy()
    t = t[t["fecha_publicacion"] <= corte]
    t["origen"] = muestra_eeuu.ORIGEN
    for c in ("fecha_referencia", "fecha_publicacion"):
        t[c] = pd.to_datetime(t[c])
    t["disponible_utc"] = pd.to_datetime(t["disponible_utc"], utc=True)
    return contrato.validar(t)


def cargar_muestra(id_: str, corte: pd.Timestamp = contrato.CORTE_MUESTRA) -> pd.DataFrame:
    """Tabla del contrato de la revisión (``origen='muestra_publica'``), fechada con el código del repo, solo lo
    publicado hasta ``corte``. ``Pendiente`` si no está descargada, ALFRED no la tiene o es de Yahoo."""
    return _muestra(id_, pd.Timestamp(corte)).copy()


# --------------------------------------------------------------------------- #
# Referencia
# --------------------------------------------------------------------------- #
@lru_cache(maxsize=24)
def _tr(sid: str, corte: pd.Timestamp) -> pd.DataFrame:
    _pendiente_si_falta(sid)
    return muestra_eeuu.tiempo_real(alfred_id(sid), corte)


def _descargado(*sids: str) -> pd.Timestamp | None:
    """Día (UTC) en que se bajó la referencia de ALFRED de la serie; con varias, la más vieja. ``None`` si no consta."""
    dias = [d for s in sids if (d := muestra_eeuu.descargada(alfred_id(s))) is not None]
    return min(dias) if dias else None


@lru_cache(maxsize=1)
def _cat() -> dict[str, dict]:
    from ingesta.mercados_series import catalogo
    return catalogo.cargar_catalogo()


def referencia(id_: str, tabla: pd.DataFrame, corte: pd.Timestamp = contrato.CORTE_MUESTRA) -> Referencia:
    """Contraste con ALFRED (familias 1 y 2) o con el recálculo y la serie de FRED (familia 7)."""
    from . import fred_ref
    corte = pd.Timestamp(corte)
    if id_ in SIN_MUESTRA:
        raise Pendiente(SIN_MUESTRA[id_])
    if id_.startswith("deriv:"):
        return fred_ref.referencia_derivada(id_, tabla, corte)
    return fred_ref.referencia_fred(id_, tabla, corte)


# --------------------------------------------------------------------------- #
# Línea de órdenes
# --------------------------------------------------------------------------- #
def _probar(ids: list[str], corte: pd.Timestamp) -> None:
    pd.set_option("display.width", 250)
    pd.set_option("display.max_columns", 40)
    pd.set_option("display.max_colwidth", 120)
    for i in ids:
        t0 = time.monotonic()
        try:
            t = cargar_muestra(i, corte)
            t1 = time.monotonic()
            r = referencia(i, t, corte)
        except Pendiente as p:
            print(f"\n=== {i}: PENDIENTE {p}")
            continue
        t2 = time.monotonic()
        print(f"\n=== {i} ({len(t)} filas; muestra {t1 - t0:.1f} s, referencia {t2 - t1:.1f} s)")
        print(pd.DataFrame(r.metricas).to_string())
        for v, ms in r.motivos.items():
            for m in ms:
                print(f"  [{v}] {m.gravedad} {m.codigo}: {m.texto}")
        for k, d in r.detalle.items():
            print(f"  detalle {k}: {d.shape} {list(d.columns)[:10]}")
        for k, d in r.valores.items():
            print(f"  valores {k}: {d.shape}")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="orden", required=True)
    d = sub.add_parser("descargar")
    d.add_argument("--ids", default="")
    d.add_argument("--log", default="")
    sub.add_parser("estado")
    p = sub.add_parser("probar")
    p.add_argument("ids", nargs="+")
    a = ap.parse_args(argv)
    if a.orden == "descargar":
        r = descargar([x for x in a.ids.split(",") if x] or None, log=Path(a.log) if a.log else None)
        print(r["estado"].value_counts().to_string())
        print(r[r["estado"] != "ok"].to_string())
    elif a.orden == "estado":
        e = estado_cache()
        print(e.groupby(["estado", "completa"]).size().to_string())
        print(e[e["estado"] != "ok"].to_string())
    else:
        _probar(a.ids, contrato.CORTE_MUESTRA)


if __name__ == "__main__":
    main()
