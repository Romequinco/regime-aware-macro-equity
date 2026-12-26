"""Extractor de Eurostat del Tema 1 (bloque 4): HICP por país, paro, sentimiento económico y PIB.

API SDMX 2.1 de difusión (``ec.europa.eu/eurostat/api/dissemination/sdmx/2.1/data``) con
``format=SDMX-CSV`` (``DATAFLOW, LAST UPDATE, <dimensiones>, TIME_PERIOD, OBS_VALUE, OBS_FLAG``).
Red con ``ingesta.comun.http.get`` (1 petición/s); caché cruda en
``<corpus>/mercados_series/crudo/eurostat/`` (``bce.ClienteCsv``). Una petición por conjunto con la
clave sin país (todas las zonas) y filtro local a ``GEOS``: zona euro (``EA`` composición cambiante
cuando existe, si no ``EA21``/``EA20``), UE-27 y los países del G7 que publica cada conjunto
(DE, FR, IT; UK, US, JP, CA en paro).

Conjuntos (``CONJUNTOS``):

- ``prc_hicp_minr`` (NUEVO, ECOICOP v2 desde la publicación de febrero de 2026): ``RCH_A`` del total.
- ``prc_hicp_manr`` (antiguo, ECOICOP v1; última actualización 2026-02-06, último dato 2025-12):
  ``retirada`` con ``sucesor``; ``medir_ruptura_hicp`` compara ambos en los meses comunes.
- ``une_rt_m``: paro desestacionalizado, 15-74, % de la población activa.
- ``ei_bssi_m_r2``: indicador de sentimiento económico (ESI, desestacionalizado).
- ``namq_10_gdp``: PIB real, tasa interanual (``CLV_PCH_SM``, desestacionalizado y de calendario).

Publicación: Eurostat publica a las 11:00 Europe/Luxembourg (publicador ``eurostat``), pero no da
vintages: todo es revisable y se carga con ``lag_fijo`` (regla de ``lags.yaml`` con tramos por época,
``catalogo.fecha_publicacion_clave``: HICP ``CPIAUCSL``, ESI ``UMCSENT``, paro ``EUROSTAT_PARO`` (fin
de M+2 antes de 2012; 1M10D + hábil TARGET desde 2012), PIB de agregados ``EUROSTAT_PIB`` (t+71 antes
de 2003, t+45 hasta 2015, t+30 desde 2016) y por país ``EUROSTAT_PIB_PAISES``) y la nota obligatoria de
revisables (último valor publicado). Las banderas (``OBS_FLAG``: p provisional, e estimado, b ruptura,
d definición distinta) van a la nota.

Serie empalmada para los agentes (``empalmar_hicp``): ``eurostat:HICP_EMP.<geo>`` = ECOICOP v1
(``prc_hicp_manr``) en los periodos publicados antes de la primera versión de v2 y v2
(``prc_hicp_minr``) en los demás, con ``NOTA_EMPALME_HICP``. Alias por defecto de la zona euro de
composición cambiante (``ALIAS_ZONA_EURO``): desde el 2026-12-22 son las series POR VINTAGE de la Real-Time
Database del BCE (``fuentes.bce_rtd``): ``HICP_EA`` (``ecbrtd:M.S0.N.P_C_OV.A``), ``PIB_EA``
(``deriv:PIB_EA_VINTAGES``, tasa interanual dentro de cada vintage) y ``PARO_EA`` (``ecbrtd:M.S0.S.L_UNETO.F``).
Las de Eurostat (``eurostat:HICP_EMP.EA``, ``namq_10_gdp`` ``EA``) llevan el valor revisado de hoy y quedan en la
base de trabajo para auditar, sin alias.

Zona euro de composición cambiante (paso 3b-2, ``SIN_EA``): ni ``ei_bssi_m_r2`` (ESI) ni ``une_rt_m``
(paro) publican ``EA``: la descarga completa sin zona solo trae ``EA20``/``EA21`` (ESI) y ``EA21`` (paro),
y la clave con ``EA`` da HTTP 400 (clave inválida), medido el 2026-11-20. Es una limitación de la fuente:
si Eurostat la publica, ``GEOS`` ya la recoge (id ``...EA``, sin fecha de creación). Mientras, la zona
euro cambiante del paro es ``PARO_EA`` (BCE ``U2``) y la del ESI no existe (se queda ``EA20``).

Zonas retiradas (paso 3b-2, ``zonas_retiradas``): si la descarga vigente de un conjunto ya no trae una zona de
``GEOS`` que sí traía una archivada, sus filas salen de la última descarga archivada que la traía y la
medición del conjunto lo dice (``zonas_retiradas``). Medido el 2026-11-20: Eurostat quitó ``UK`` de
``namq_10_gdp`` (serie parada en 2020-07); sin esto la serie guardada quedaba huérfana en la base.

CLI: ``python -m ingesta.mercados_series.fuentes.eurostat [--sin-red] [--fichas] [--escribir]``.
"""
from __future__ import annotations

import argparse
import io
from collections.abc import Iterable
from typing import Any

import pandas as pd

from ingesta.comun.rutas import resultados_dir
from ingesta.mercados_series import catalogo
from ingesta.mercados_series.contrato import COLUMNAS_SERIES, UTC, vacio_series, validar_series
from ingesta.mercados_series.fuentes.bce import ClienteCsv, entrada_catalogo, fecha_periodo

API_EUROSTAT = "https://ec.europa.eu/eurostat/api/dissemination/sdmx/2.1/data"
TEMA = "mercados_series"
FUENTE = "eurostat"
LICENCIA_EUROSTAT = "Eurostat: reutilización libre con cita (Decisión 2011/833/UE; © Unión Europea)"
GEOS = ("EA", "EA21", "EA20", "EU27_2020", "DE", "FR", "IT", "UK", "US", "JP", "CA")
BANDERAS = {"p": "provisional", "e": "estimado", "b": "ruptura de serie", "d": "definición distinta",
            "u": "baja fiabilidad", "c": "confidencial", "s": "estimación de Eurostat", "f": "previsión"}
NOTA_RUPTURA_HICP = ("ruptura de 2026: HICP pasa a ECOICOP v2 (prc_hicp_minr); prc_hicp_manr (ECOICOP v1) deja de "
                     "actualizarse en febrero de 2026")

# Agregados que no existían antes de esa fecha (primera publicación de Eurostat): sus valores retropolados no
# son visibles antes de su creación. Croacia entra en el euro el 2023-01-01 y la primera publicación con EA20 es
# la flash del HICP de enero de 2023 (2023-02-01); Bulgaria entra el 2026-01-01 y EA21 aparece con la flash de
# enero de 2026 (2026-02-04). No verificado con el registro de cambios de Eurostat (el agregado pudo cargarse
# en la base de datos algo después de la nota de prensa): se fija el PRIMERO DEL MES SIGUIENTE a la primera
# publicación (2023-03-01 y 2026-03-01), más tarde que la nota de prensa, luego conservador.
CREACION_GEO = {"EA20": "2023-03-01", "EA21": "2026-03-01"}
NOTA_POSTERIOR = ("serie o agregado creado después del periodo (retropolación): visible solo desde su creación; "
                  "para el pasado usar la versión vigente entonces (EA cambiante, prc_hicp_manr)")

# clave -> especificación (clave SDMX sin la zona: la zona es la última dimensión).
CONJUNTOS: dict[str, dict[str, Any]] = {
    "prc_hicp_minr": {"clave": "M.RCH_A.TOTAL.", "nombre": "HICP general (ECOICOP v2), tasa anual",
                      "frecuencia": "mensual", "unidad": "% interanual", "lag_clave": "CPIAUCSL", "estado": "activa",
                      "no_antes_de": "2026-01-28", "notas": [NOTA_RUPTURA_HICP]},
    "prc_hicp_manr": {"clave": "M.RCH_A.CP00.", "nombre": "HICP general (ECOICOP v1, serie antigua), tasa anual",
                      "frecuencia": "mensual", "unidad": "% interanual", "lag_clave": "CPIAUCSL", "estado": "retirada",
                      "sucesor": "prc_hicp_minr", "notas": [NOTA_RUPTURA_HICP]},
    "une_rt_m": {"clave": "M.SA.TOTAL.PC_ACT.T.", "nombre": "Tasa de paro 15-74, desestacionalizada",
                 "frecuencia": "mensual", "unidad": "% población activa", "lag_clave": "EUROSTAT_PARO", "estado": "activa",
                 "lag_clave_geo": {"UK": "EUROSTAT_PARO_UK"}},
    "ei_bssi_m_r2": {"clave": "M.BS-ESI-I.SA.", "nombre": "Indicador de sentimiento económico (ESI), desestacionalizado",
                     "frecuencia": "mensual", "unidad": "índice (media de largo plazo = 100)", "lag_clave": "UMCSENT",
                     "estado": "activa"},
    "namq_10_gdp": {"clave": "Q.CLV_PCH_SM.SCA.B1GQ.", "nombre": "PIB real, tasa interanual (desestacionalizado)",
                    "frecuencia": "trimestral", "unidad": "% interanual", "lag_clave": "EUROSTAT_PIB", "estado": "activa",
                    "lag_clave_geo": {g: "EUROSTAT_PIB_PAISES" for g in ("DE", "FR", "IT", "UK")}},
}

# Empalme del HICP por fecha de publicación (serie por defecto para los agentes).
PREFIJO_EMPALME = "eurostat:HICP_EMP."
NOTA_EMPALME_HICP = ("HICP empalmado por fecha de publicación: ECOICOP v1 (prc_hicp_manr) en los periodos publicados "
                     "antes de la primera versión de v2 (prc_hicp_minr) y v2 en los demás; diferencias v2-v1 en los "
                     "meses comunes de hasta 0,1-0,2 puntos (mediciones de la ficha)")
SIN_EA = {
    "ei_bssi_m_r2": ("Eurostat no publica el ESI de la zona euro cambiante (EA): solo EA20 y EA21; clave EA → HTTP 400 "
                     "(2026-11-20); se queda EA20"),
    "une_rt_m": ("Eurostat no publica el paro de la zona euro cambiante (EA): solo EA21; clave EA → HTTP 400 "
                 "(2026-11-20); zona euro cambiante del paro: BCE LFSI U2 (PARO_EA)"),
}
# Desde el 2026-12-22, las series por vintage del RTD del BCE (fuentes.bce_rtd): ninguna es de Eurostat.
ALIAS_ZONA_EURO = {"HICP_EA": "ecbrtd:M.S0.N.P_C_OV.A",
                   "PIB_EA": "deriv:PIB_EA_VINTAGES",
                   "PARO_EA": "ecbrtd:M.S0.S.L_UNETO.F"}

__all__ = ["API_EUROSTAT", "CONJUNTOS", "GEOS", "ClienteEurostat", "parsear_sdmx_csv", "id_eurostat",
           "tabla_conjunto", "tabla_eurostat", "no_antes_de", "CREACION_GEO", "medir_ruptura_hicp",
           "PREFIJO_EMPALME", "NOTA_EMPALME_HICP", "ALIAS_ZONA_EURO", "SIN_EA", "empalmar_hicp", "entradas_empalme",
           "entradas_eurostat", "ficha_eurostat", "main"]


class ClienteEurostat(ClienteCsv):
    """Cliente SDMX 2.1 de Eurostat (``format=SDMX-CSV``) con caché cruda."""

    nombre = "eurostat"
    api = API_EUROSTAT

    def datos(self, conjunto: str, clave: str, **params: Any) -> pd.DataFrame:
        return parsear_sdmx_csv(self.texto(f"{conjunto}/{clave}", {"format": "SDMX-CSV", **params}))


def parsear_sdmx_csv(texto: str) -> pd.DataFrame:
    """SDMX-CSV de Eurostat → ``geo, TIME_PERIOD, OBS_VALUE, OBS_FLAG, LAST_UPDATE`` (+ dimensiones)."""
    if not texto.strip():
        return pd.DataFrame(columns=["geo", "TIME_PERIOD", "OBS_VALUE", "OBS_FLAG", "LAST_UPDATE"])
    df = pd.read_csv(io.StringIO(texto), dtype=str, keep_default_na=False, na_values=[""])
    df = df.rename(columns={"LAST UPDATE": "LAST_UPDATE"})
    df["OBS_VALUE"] = pd.to_numeric(df["OBS_VALUE"], errors="coerce")
    if "OBS_FLAG" not in df:
        df["OBS_FLAG"] = None
    if "LAST_UPDATE" in df:
        df["LAST_UPDATE"] = pd.to_datetime(df["LAST_UPDATE"], format="%d/%m/%y %H:%M:%S", errors="coerce")
    return df


def id_eurostat(conjunto: str, clave: str, geo: str) -> str:
    """``eurostat:<conjunto>.<clave completa>`` (p. ej. ``eurostat:une_rt_m.M.SA.TOTAL.PC_ACT.T.DE``)."""
    return f"eurostat:{conjunto}.{clave}{geo}"


def entradas_eurostat(geos_por_conjunto: dict[str, list[str]]) -> dict[str, dict[str, Any]]:
    """Especificación de cada serie (conjunto × zona) con el esquema del catálogo."""
    out = {}
    for conj, geos in geos_por_conjunto.items():
        c = CONJUNTOS[conj]
        for geo in geos:
            sid = id_eurostat(conj, c["clave"], geo)
            e = {"clave": f"{conj}/{c['clave']}{geo}", "nombre": f"{c['nombre']} ({geo})",
                 "frecuencia": c["frecuencia"], "unidad": c["unidad"], "divisa": None, "metodo": "lag_fijo",
                 "lag_clave": c.get("lag_clave_geo", {}).get(geo, c["lag_clave"]), "revisable": True, "fuente": FUENTE, "estado": c["estado"],
                 "notas": [catalogo.NOTA_REVISABLE_EDICION, *c.get("notas", [])]}
            if c.get("sucesor"):
                e["sucesor"] = id_eurostat(c["sucesor"], CONJUNTOS[c["sucesor"]]["clave"], geo)
            out[sid] = e
    return out


def no_antes_de(clave: str) -> pd.Timestamp | None:
    """Primera fecha de decisión en que existía la serie ``conjunto/clave+geo`` (``None`` si siempre existió).

    Es la mayor de la creación del agregado (``CREACION_GEO``) y la del conjunto (``no_antes_de``).
    """
    conj, resto = clave.split("/", 1)
    geo = resto.rsplit(".", 1)[1]
    fechas = [f for f in (CREACION_GEO.get(geo), CONJUNTOS.get(conj, {}).get("no_antes_de")) if f]
    return max(pd.Timestamp(f) for f in fechas) if fechas else None


def tabla_conjunto(sid: str, obs: pd.DataFrame, espec: dict[str, Any]) -> pd.DataFrame:
    """Observaciones de UNA zona → filas ``lag_fijo`` (vintage ``unico``, nota de revisable y banderas).

    Valores vacíos con bandera ``c``/``:`` → nulo con nota (hueco declarado); vacíos sin bandera, fuera.
    """
    if obs.empty:
        return vacio_series()
    df = obs.copy()
    bandera = df["OBS_FLAG"].fillna("").astype(str).str.strip()
    df = df[df["OBS_VALUE"].notna() | (bandera != "")].reset_index(drop=True)
    bandera = df["OBS_FLAG"].fillna("").astype(str).str.strip()
    if df.empty:
        return vacio_series()
    ref = fecha_periodo(df["TIME_PERIOD"])
    pub = catalogo.fecha_publicacion_clave(pd.Series(ref.to_numpy()), espec["lag_clave"])
    pub = pd.Series(pub.to_numpy(), index=df.index)
    creacion = no_antes_de(espec["clave"])
    posterior = pd.Series(False, index=df.index)
    if creacion is not None:
        posterior = pub < creacion
        pub = pub.where(~posterior, creacion)
    nr = catalogo.NOTA_REVISABLE_EDICION
    extra = bandera.map(lambda b: "; ".join(f"bandera Eurostat {c}: {BANDERAS.get(c, 'otra')}" for c in b if c.isalpha()))
    nota = pd.Series(nr, index=df.index, dtype=object)
    nota = nota.where(extra == "", nr + "; " + extra)
    nota = nota.where(df["OBS_VALUE"].notna(), nota + "; hueco de la fuente (sin valor publicado)")
    nota = nota.where(~posterior, nota + "; " + NOTA_POSTERIOR)
    out = pd.DataFrame({
        "serie": sid, "fecha_referencia": ref.to_numpy(), "fecha_publicacion": pub.to_numpy(),
        "disponible_utc": pd.Series(pd.NaT, index=df.index, dtype=UTC).to_numpy(), "vintage": "unico",
        "valor": df["OBS_VALUE"].to_numpy(), "unidad": espec["unidad"], "divisa": None, "fuente": FUENTE,
        "metodo_publicacion": "lag_fijo", "nota": nota.to_numpy(),
    })
    out["disponible_utc"] = pd.to_datetime(out["disponible_utc"], utc=True)
    return out[list(COLUMNAS_SERIES)]


def zonas_retiradas(cli: ClienteCsv, conjunto: str, clave: str, presentes: Iterable[str],
                    params: dict[str, Any] | None = None) -> tuple[pd.DataFrame, dict[str, str]]:
    """Zonas de ``GEOS`` que la descarga vigente ya no trae y sí traía una archivada (Eurostat retira una zona:
    ``UK`` de ``namq_10_gdp`` en la edición de 2026-11, con la serie parada en 2020). Devuelve las filas de cada
    zona sacadas de la última descarga archivada que la traía y ``{zona: fichero}``. Así la serie se sigue
    construyendo con su última publicación (la base solo crece) en lugar de quedar huérfana."""
    ruta, params = f"{conjunto}/{clave}", {"format": "SDMX-CSV", **(params or {})}
    faltan = set(GEOS) - set(presentes)
    carpeta = cli._dir(ruta)
    if not faltan or not carpeta.exists():
        return pd.DataFrame(), {}
    partes, origen = [], {}
    for f in sorted(carpeta.glob(f"*_{cli.huella(ruta, params)}.csv"), reverse=True):
        if not faltan:
            break
        df = parsear_sdmx_csv(f.read_text(encoding="utf-8"))
        hay = sorted(faltan & set(df["geo"].dropna()))
        if hay:
            partes.append(df[df["geo"].isin(hay)])
            origen |= {g: f.name for g in hay}
            faltan -= set(hay)
    return (pd.concat(partes, ignore_index=True) if partes else pd.DataFrame()), origen


def tabla_eurostat(cliente: ClienteEurostat | None = None, *, sin_red: bool = False,
                   conjuntos: list[str] | None = None) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Series de Eurostat validadas + mediciones (una petición por conjunto). Las zonas que Eurostat retira de un
    conjunto salen de la última descarga archivada que las traía (``zonas_retiradas``)."""
    cli = cliente or ClienteEurostat(sin_red=sin_red)
    partes, med, geos = [], {}, {}
    crudos = {}
    for conj in conjuntos or list(CONJUNTOS):
        c = CONJUNTOS[conj]
        df = cli.datos(conj, c["clave"])
        df = df[df["geo"].isin(GEOS)]
        retiradas, origen = zonas_retiradas(cli, conj, c["clave"], df["geo"].unique())
        if origen:
            df = pd.concat([df, retiradas], ignore_index=True)
        crudos[conj] = df
        geos[conj] = sorted(df["geo"].unique())
        lu = df["LAST_UPDATE"].dropna() if "LAST_UPDATE" in df else pd.Series(dtype="datetime64[ns]")
        med[conj] = {"geos": geos[conj], "ultima_actualizacion": lu.max().isoformat() if len(lu) else None}
        if origen:
            med[conj]["zonas_retiradas"] = {g: f"retirada por Eurostat: última publicación en {f}"
                                            for g, f in origen.items()}
        if conj in SIN_EA:
            med[conj]["ea_cambiante"] = "EA" in geos[conj]
    espec = entradas_eurostat(geos)
    for sid, e in espec.items():
        conj, geo = e["clave"].split("/", 1)[0], e["clave"].rsplit(".", 1)[1]
        obs = crudos[conj][crudos[conj]["geo"] == geo]
        t = tabla_conjunto(sid, obs, e)
        partes.append(t)
        if len(t):
            med[sid] = {"n_obs": int(len(t)), "inicio": t["fecha_referencia"].min().date().isoformat(),
                        "fin": t["fecha_referencia"].max().date().isoformat(),
                        "n_nulos": int(t["valor"].isna().sum())}
    df = validar_series(pd.concat([p for p in partes if len(p)], ignore_index=True))
    if {"prc_hicp_minr", "prc_hicp_manr"} <= set(crudos):
        med["ruptura_hicp"] = medir_ruptura_hicp(crudos["prc_hicp_minr"], crudos["prc_hicp_manr"])
        emp = empalmar_hicp(df)
        if len(emp):
            df = validar_series(pd.concat([df, emp], ignore_index=True))
            espec.update(entradas_empalme(sorted(s[len(PREFIJO_EMPALME):] for s in emp["serie"].unique())))
            for sid, g in emp.groupby("serie"):
                med[sid] = {"n_obs": int(len(g)), "inicio": g["fecha_referencia"].min().date().isoformat(),
                            "fin": g["fecha_referencia"].max().date().isoformat(),
                            "n_v1": int(g["nota"].str.contains("tramo v1", regex=False).sum())}
    return df, {"conjuntos": med, "peticiones": cli.peticiones, "bytes": cli.bytes, "espec": espec}


def empalmar_hicp(df: pd.DataFrame, frontera: Any = None) -> pd.DataFrame:
    """Serie empalmada ``eurostat:HICP_EMP.<geo>`` por fecha de publicación.

    Por zona con las dos versiones: los periodos publicados con ECOICOP v1 llevan el valor y la fecha
    de v1 (``prc_hicp_manr`` dejó de actualizarse al salir v2: todos sus periodos se publicaron antes
    de la primera versión de v2); el resto, los de v2 (fecha ya acotada por su creación). Con
    ``frontera`` (fecha de decisión) solo cuentan como v1 los periodos cuya fila v1 es anterior a
    ella. Una fila por periodo (vintage ``unico``), nota de revisable + ``NOTA_EMPALME_HICP`` + tramo.
    """
    fr = pd.Timestamp(frontera) if frontera is not None else None
    v1 = id_eurostat("prc_hicp_manr", CONJUNTOS["prc_hicp_manr"]["clave"], "")
    v2 = id_eurostat("prc_hicp_minr", CONJUNTOS["prc_hicp_minr"]["clave"], "")
    partes = []
    for geo in sorted({s[len(v1):] for s in df["serie"].unique() if s.startswith(v1)}):
        a = df[df["serie"] == v1 + geo]
        b = df[df["serie"] == v2 + geo]
        if a.empty or b.empty:
            continue
        if fr is not None:
            a = a[a["fecha_publicacion"] < fr]
        a = a.assign(_tramo="tramo v1 (prc_hicp_manr)")
        b = b[~b["fecha_referencia"].isin(a["fecha_referencia"])].assign(_tramo="tramo v2 (prc_hicp_minr)")
        t = pd.concat([a, b], ignore_index=True).sort_values("fecha_referencia")
        t["serie"] = PREFIJO_EMPALME + geo
        t["nota"] = t["nota"].fillna(catalogo.NOTA_REVISABLE_EDICION) + "; " + NOTA_EMPALME_HICP + "; " + t["_tramo"]
        partes.append(t.drop(columns="_tramo"))
    if not partes:
        return vacio_series()
    return validar_series(pd.concat(partes, ignore_index=True)[list(COLUMNAS_SERIES)])


def entradas_empalme(geos: list[str]) -> dict[str, dict[str, Any]]:
    """Especificación (esquema del catálogo) de las series empalmadas del HICP."""
    out = {}
    for geo in geos:
        sid = PREFIJO_EMPALME + geo
        out[sid] = {"clave": f"HICP_EMP/{geo}", "nombre": f"HICP general empalmado v1→v2 por fecha de publicación ({geo})",
                    "frecuencia": "mensual", "unidad": "% interanual", "divisa": None, "metodo": "lag_fijo",
                    "lag_clave": "CPIAUCSL", "revisable": True, "fuente": FUENTE, "estado": "activa",
                    "alias": [a for a, s in ALIAS_ZONA_EURO.items() if s == sid],
                    "notas": [catalogo.NOTA_REVISABLE_EDICION, NOTA_EMPALME_HICP]}
    return out


def medir_ruptura_hicp(nuevo: pd.DataFrame, antiguo: pd.DataFrame) -> dict[str, Any]:
    """Diferencia (puntos) entre ECOICOP v2 y v1 en los meses comunes, por zona."""
    a = nuevo[["geo", "TIME_PERIOD", "OBS_VALUE"]].merge(antiguo[["geo", "TIME_PERIOD", "OBS_VALUE"]],
                                                         on=["geo", "TIME_PERIOD"], suffixes=("_v2", "_v1"))
    a = a.dropna(subset=["OBS_VALUE_v2", "OBS_VALUE_v1"])
    out = {}
    for geo, g in a.groupby("geo"):
        d = (g["OBS_VALUE_v2"] - g["OBS_VALUE_v1"]).abs()
        out[geo] = {"meses_comunes": int(len(g)), "inicio": g["TIME_PERIOD"].min(), "fin": g["TIME_PERIOD"].max(),
                    "dif_abs_media": round(float(d.mean()), 4), "dif_abs_max": round(float(d.max()), 4),
                    "meses_distintos": int((d > 1e-9).sum())}
    return out


def ficha_eurostat(df: pd.DataFrame, med: dict[str, Any]):
    from ingesta.comun.esquema import FichaFuente
    from ingesta.comun.fichas import guardar_ficha

    conj = {k: v for k, v in med["conjuntos"].items() if k in CONJUNTOS or k == "ruptura_hicp"}
    ficha = FichaFuente(
        fuente=FUENTE, nombre="Eurostat: HICP (prc_hicp_minr / prc_hicp_manr), paro (une_rt_m), ESI, PIB (namq_10_gdp)",
        tema=TEMA, agentes=["macro"], rag="serie", url="https://ec.europa.eu/eurostat/web/main/data/web-services",
        acceso="api", autenticacion="ninguna", coste="0 €", licencia_y_terminos=LICENCIA_EUROSTAT,
        cobertura_inicio=df["fecha_referencia"].min().date().isoformat(),
        cobertura_fin=df["fecha_referencia"].max().date().isoformat(),
        frecuencia="mensual (HICP, paro, ESI), trimestral (PIB)",
        retraso_publicacion=("publicación a las 11:00 Europe/Luxembourg (calendario de Euro indicators); sin vintages: "
                             "lag_fijo por tramos (HICP 1M1D desde fin de mes, ESI 1D, paro fin de M+2 antes de 2012 y "
                             "1M10D + hábil TARGET desde 2012, PIB de agregados t+71/1M18D/1M5D según época y por país "
                             "t+71/1M18D) y nota de revisables; LAST UPDATE medido por conjunto en mediciones"),
        formato="csv (SDMX-CSV 2.1)",
        volumen_estimado=f"{med.get('bytes', 0) / 1e6:.1f} MB de CSV por descarga completa ({len(CONJUNTOS)} peticiones)",
        limites="sin clave; 1 petición/s por host; claves inválidas → HTTP 400; robots.txt permite la API",
        estado_sonda="ok",
        mediciones={"n_series": int(df["serie"].nunique()), "n_filas": int(len(df)), "conjuntos": conj},
        notas=[NOTA_RUPTURA_HICP,
               "La zona euro de composición cambiante ('EA') no está en todos los conjuntos: se guarda la que haya "
               "(EA, EA21, EA20) y la UE-27",
               *[f"Limitación {c}: {m}" for c, m in SIN_EA.items()],
               "Revisables sin vintages: valor del último fichero descargado (posible fuga de revisiones)",
               "Las banderas OBS_FLAG (p, e, b, d...) se conservan en la nota de cada fila",
               NOTA_EMPALME_HICP + " (eurostat:HICP_EMP.<geo>)",
               "Alias por defecto de la zona euro de composición cambiante: "
               + ", ".join(f"{a} = {s}" for a, s in ALIAS_ZONA_EURO.items()),
               "Fechas por tramos (lags.yaml): paro EUROSTAT_PARO (fin de M+2 antes de 2012, 1M10D + hábil TARGET "
               "desde 2012), PIB EUROSTAT_PIB (agregados: t+71 antes de 2003, 1M18D 2003-2015, 1M5D desde 2016) y "
               "EUROSTAT_PIB_PAISES (DE, FR, IT, UK: t+71 antes de 2003, 1M18D después); muestras de notas de prensa "
               "archivadas en lags.yaml",
               "CREACION_GEO (EA20 2023-03-01, EA21 2026-03-01): primero del mes siguiente a la primera nota de "
               "prensa con el agregado (flash del HICP de enero de 2023 y de 2026); conservador, sin el registro "
               "de cambios de la base de datos"],
    )
    return guardar_ficha(ficha)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Extractor de Eurostat (Tema 1, bloque 4)")
    ap.add_argument("--sin-red", action="store_true")
    ap.add_argument("--fichas", action="store_true")
    ap.add_argument("--escribir", action="store_true")
    a = ap.parse_args(argv)
    cli = ClienteEurostat(sin_red=a.sin_red)
    df, med = tabla_eurostat(cli)
    print(f"Eurostat: {df['serie'].nunique()} series, {len(df)} filas, {cli.peticiones} peticiones")
    if a.fichas:
        ficha_eurostat(df, med)
        carpeta = resultados_dir(TEMA) / "tablas"
        carpeta.mkdir(parents=True, exist_ok=True)
        filas = [{"id": k, "clave_sdmx": e["clave"], "nombre": e["nombre"], "frecuencia": e["frecuencia"],
                  "unidad": e["unidad"], "lag_clave": e["lag_clave"], "estado": e["estado"],
                  **{c: med["conjuntos"].get(k, {}).get(c) for c in ("inicio", "fin", "n_obs")}}
                 for k, e in sorted(med["espec"].items())]
        pd.DataFrame(filas).to_csv(carpeta / "eurostat_series.csv", index=False)
    if a.escribir:
        from ingesta.mercados_series import almacen
        almacen.escribir_series(df)


if __name__ == "__main__":
    main()
