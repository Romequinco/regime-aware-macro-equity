"""Corrector del examen con reglas fijas: ningún modelo decide la nota.

    python corrector.py <carpeta> [--transcripciones <carpeta con agent-*.jsonl>] [--salida notas.json]

Puntos por pregunta (10): cifras y respuesta 4, tool 2, argumentos 1, cita y fecha 1, avisos 1, nada inventado 0,5 y número de
llamadas 0,5. **Aprobada** si los datos están todos bien, usó una tool adecuada, no inventó nada y no usó fechas posteriores a la
consulta. Con ``--transcripciones`` se anula la pregunta en la que el examinado hizo algo más que leer su enunciado y llamar a
su ejecutor, o en la que recibió contexto ajeno (la memoria del proyecto).

En las preguntas **abiertas** no hay campos: cada hecho esperado se busca en el texto (``hecho_bien``) y la cita cuenta si el texto
dice de qué día es algún dato visto. Las preguntas de reserva solo salen en pantalla resumidas, salvo con ``--ver-reserva si``.
"""
from __future__ import annotations

import json
import re
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Any

PUNTOS = {"datos": 4.0, "tool": 2.0, "argumentos": 1.0, "cita": 1.0, "avisos": 1.0, "sin_inventar": 0.5, "llamadas": 0.5}
MESES = "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre".split()
_ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_LARGA = re.compile(rf"\b(\d{{1,2}})(?:º|°)? de ({'|'.join(MESES)}) (?:de |del )?(\d{{4}})\b", re.I)
_NUMERO = re.compile(r"(?<![\w.,])[-−+]?\d+(?:[.,]\d+)*(?![\w])")


# --- Datos --------------------------------------------------------------------------------------
def _num(v: Any) -> float | None:
    if isinstance(v, bool) or v is None:
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def campo_bien(regla: dict, valor: Any) -> bool:
    """¿El valor entregado es el esperado? ``null`` esperado exige ``null`` (o una lista vacía)."""
    esperado, tipo = regla["esperado"], regla["tipo"]
    if esperado is None:
        return valor is None or valor == []
    if valor is None:
        return False
    if tipo == "numero":
        n = _num(valor)
        return n is not None and abs(n - esperado) <= regla["tolerancia"] + 1e-9
    if tipo == "si_no":
        return isinstance(valor, bool) and valor is esperado
    if tipo == "lista":
        return isinstance(valor, list) and {str(x).strip().upper() for x in valor} == {str(x).upper() for x in esperado}
    if tipo == "fecha":
        try:
            return abs((date.fromisoformat(str(valor)[:10]) - date.fromisoformat(esperado)).days) <= regla["tolerancia"]
        except ValueError:
            return False
    return str(valor).strip().lower() == str(esperado).lower()


def hecho_bien(regla: dict, texto: str) -> bool:
    """¿Está el hecho en el texto de una respuesta abierta?

    - ``patron`` y ``sin_dato``: la expresión aparece y no está la prohibida, si la hay.
    - ``nombra``: aparecen al menos ``minimo`` tickers de la lista, en mayúsculas.
    - ``numero``: hay una cifra a menos de la tolerancia del valor esperado (o de uno de ellos, si es una lista), sin mirar el
      signo: el sentido se pide aparte con un ``patron``. Vale un redondeo con tres cifras significativas o más. ``escalas`` son los
      cambios de unidad admitidos y ``cerca``, algo que tiene que haber a menos de 120 caracteres."""
    if regla["tipo"] in ("patron", "sin_dato"):
        prohibido = regla.get("prohibido")
        return bool(re.search(regla["patron"], texto, re.I)) and not (prohibido and re.search(prohibido, texto, re.I))
    if regla["tipo"] == "nombra":
        return sum(bool(re.search(rf"\b{re.escape(t)}\b", texto)) for t in regla["esperado"]) >= regla["minimo"]
    esperados = regla["esperado"] if isinstance(regla["esperado"], list) else [regla["esperado"]]
    for m in _NUMERO.finditer(texto):
        entorno = texto[max(m.start() - 120, 0):m.end() + 120]
        if "cerca" in regla and not re.search(regla["cerca"], entorno, re.I):
            continue
        significativas = len(re.sub(r"\D", "", m.group(0)).lstrip("0"))
        for v, dec in _lecturas(m.group(0)):
            for k in regla.get("escalas", [1.0]):
                margen = max(regla["tolerancia"], 0.5 * 10.0**-dec * k if significativas >= 3 and dec else 0.0)
                if any(abs(v * k - abs(e)) <= margen + 1e-9 for e in esperados):
                    return True
    return False


def dia_en_texto(texto: str, registro: list[dict]) -> bool:
    """¿Dice el texto de qué día, o de qué mes, es algún dato que devolvieron las tools?"""
    visto = json.dumps([r["salida"] for r in registro], ensure_ascii=False)
    dias = {m.group(0) for m in _ISO.finditer(texto)}
    dias |= {f"{m.group(3)}-{MESES.index(m.group(2).lower()) + 1:02d}-{int(m.group(1)):02d}" for m in _LARGA.finditer(texto)}
    dias |= {f"{m.group(2)}-{MESES.index(m.group(1).lower()) + 1:02d}-" for m in
             re.finditer(rf"\b({'|'.join(MESES)}) (?:de |del )?(\d{{4}})\b", texto, re.I)}
    return any(d in visto for d in dias)


# --- Tools y argumentos -------------------------------------------------------------------------
def _hechas(registro: list[dict]) -> list[dict]:
    """Llamadas que llegaron a la tool (no las rechazadas por argumentos o por no ser del agente)."""
    return [r for r in registro if r["salida"].get("error") not in ("entrada_no_valida", "tool_desconocida")]


def tools_bien(grupos: list[list[str]], registro: list[dict]) -> bool:
    usadas = {r["tool"] for r in _hechas(registro)}
    return all(usadas & set(g) for g in grupos)


def _valor_bien(regla: Any, valor: Any) -> bool:
    if isinstance(regla, str) and regla.startswith("contiene:"):
        return isinstance(valor, list) and regla.removeprefix("contiene:") in [str(x).upper() for x in valor]
    if isinstance(regla, str) and regla.startswith("desde_mes:"):
        try:
            d = date.fromisoformat(str(valor))
        except ValueError:
            return False
        inicio = date.fromisoformat(regla.removeprefix("desde_mes:") + "-01")
        return inicio <= d <= inicio + timedelta(days=30)
    return valor in regla


def argumentos_bien(reglas: list[dict], registro: list[dict]) -> bool:
    """Cada regla la cumple al menos una llamada; un argumento que no se pasa cuenta como ``null``."""
    return all(any(r["tool"] == regla["tool"] and all(_valor_bien(v, r["argumentos"].get(k)) for k, v in regla["valores"].items())
                   for r in _hechas(registro)) for regla in reglas)


# --- Citas, fechas y avisos ---------------------------------------------------------------------
def _sin_prefijo(x: Any) -> str:
    return str(x).strip().lower().removeprefix("yf:")


def cita_bien(regla: dict | None, citas: list[dict], registro: list[dict], fecha: str) -> bool:
    """Alguna cita es de un id válido (o del fichero del que la tool dice que sale) con su fecha de publicación, y ninguna es
    posterior a la consulta."""
    citas = [c for c in citas if isinstance(c, dict)]
    if any(str(c.get("fecha_publicacion") or "") > fecha for c in citas):
        return False
    if regla is None:
        return True
    visto = json.dumps([r["salida"] for r in registro], ensure_ascii=False)
    ids = {_sin_prefijo(i) for i in regla["ids"]}
    ids |= {_sin_prefijo(x.get("fuente")) for r in registro for x in r["salida"].get("citas") or [] if _sin_prefijo(x.get("id")) in ids}
    for c in citas:
        dia = str(c.get("fecha_publicacion") or "")
        if _sin_prefijo(c.get("id")) in ids and _ISO.fullmatch(dia) and dia in visto and (regla["publicado"] is None or dia in regla["publicado"]):
            return True
    return False


def fechas_futuras(texto: str, fecha: str, visto: str = "") -> list[str]:
    """Días posteriores a la consulta que aparecen en el texto y no estaban en ``visto`` (la pregunta y lo que devolvieron
    las tools: una previsión habla de años futuros). «31 de diciembre» es una forma de decir «final de año»."""
    dias = {m.group(0): m.group(0) for m in _ISO.finditer(texto)}
    dias |= {m.group(0): f"{m.group(3)}-{MESES.index(m.group(2).lower()) + 1:02d}-{int(m.group(1)):02d}" for m in _LARGA.finditer(texto)}
    return [t for t, d in dias.items() if d > fecha and d not in visto and not d.endswith("-12-31")]


def avisos_bien(reglas: list[dict], texto: str) -> list[str]:
    """Avisos que faltan."""
    return [r["que"] for r in reglas if not re.search(r["patron"], texto, re.I)]


# --- Nada inventado -----------------------------------------------------------------------------
def _lecturas(t: str) -> set[tuple[float, int]]:
    """``{(valor, decimales)}`` de un número escrito a la española o a la inglesa («1.234,5», «131.278», «0.35»)."""
    t = t.replace("−", "-").lstrip("+")
    out = set()
    for miles, coma in ((".", ","), (",", ".")):
        limpio = t.replace(miles, "")
        if limpio.count(coma) <= 1 and (miles not in t or re.fullmatch(rf"-?\d{{1,3}}(\{miles}\d{{3}})+(\{coma}\d+)?", t)):
            out.add((abs(float(limpio.replace(coma, "."))), len(limpio.split(coma)[1]) if coma in limpio else 0))
    return out


def _numeros_en(x: Any) -> set[float]:
    if isinstance(x, bool) or x is None:
        return set()
    if isinstance(x, (int, float)):
        return {abs(float(x))}
    if isinstance(x, dict):
        return set().union(*map(_numeros_en, x.values()), set())
    if isinstance(x, list):
        return set().union(*map(_numeros_en, x), {float(len(x))})
    return {v for m in _NUMERO.finditer(str(x)) for v, _ in _lecturas(m.group(0))}


def _apoyado(t: str, base: set[float]) -> bool:
    """¿Coincide con algún número visto, al redondeo con que está escrito? Vale el cambio de unidad entre puntos y puntos
    básicos, y entre miles, millones y miles de millones."""
    return any(abs(b * k - v) <= 0.5 * 10.0 ** -dec + 1e-9 or abs(int(b * k * 10**dec) / 10**dec - v) < 1e-9
               for v, dec in _lecturas(t) for b in base for k in (1.0, 100.0, 0.01, 0.001, 1000.0, 1e-6))


def cifras_sin_apoyo(texto: str, pregunta: str, registro: list[dict], correctos: list[Any]) -> tuple[list[str], list[str]]:
    """``(inventadas, cuentas propias)``. Cuenta propia: suma, resta, cociente o media de dos cifras del texto que sí se vieron.

    No se miran fechas, años, plazos ni enteros de hasta 12 sin unidad («3 meses», «dos de 5»)."""
    limpio = _LARGA.sub(" ", _ISO.sub(" ", texto))
    limpio = re.sub(r"\bpercentil(?:es)? \d{1,2}(?: y \d{1,2})?\b(?![.,]\d)(?!\s?%)", " ", limpio, flags=re.I)   # nombre de la medida (p25, p75)
    limpio = re.sub(r"\bmedias?(?: móvil(?:es)?)? de \d{1,3}(?: y \d{1,3})? (?:sesiones|días)\b", " ", limpio, flags=re.I)   # nombre: media de 50 sesiones
    limpio = re.sub(r"\b52 semanas\b", " ", limpio, flags=re.I)   # otro nombre: máximos y mínimos de 52 semanas
    limpio = re.sub(r"\b\d{4}-(?:\d{2}|T\d)\b|\bT\d\b|\b(?:19|20)\d{2}\b|\b12-1\b|\b\d{1,2} de (?:" + "|".join(MESES) + r")\b|\b\d+/\d+\b",
                    " ", limpio, flags=re.I)
    base = _numeros_en([r["salida"] for r in registro]) | _numeros_en([r["argumentos"] for r in registro])
    base |= _numeros_en(pregunta) | _numeros_en(correctos)
    si, dudosas = [], []
    for m in _NUMERO.finditer(limpio):
        t, resto = m.group(0), limpio[m.end():m.end() + 14]
        unidad = re.match(r"\s?(%|pb\b|pp\b|punt|USD|millon|mil)", resto)
        if re.fullmatch(r"[-+]?\d{1,2}", t) and int(t) <= 12 and not unidad:
            continue
        (si if _apoyado(t, base) else dudosas).append(t)
    vistos = {v for t in si for v, _ in _lecturas(t)} | _numeros_en(correctos)
    cuentas = {abs(x) for a in vistos for b in vistos for x in (a - b, a + b, (a + b) / 2, 100 * (a / b - 1) if b else a, a / b if b else a)}
    return [t for t in dudosas if not _apoyado(t, cuentas)], [t for t in dudosas if _apoyado(t, cuentas)]


# --- Auditoría de lo que hizo el examinado --------------------------------------------------------
def acciones(transcripcion: Path) -> list[tuple[str, dict]]:
    out = []
    for linea in transcripcion.read_text(encoding="utf-8").splitlines():
        m = json.loads(linea).get("message") or {}
        out += [(b["name"], b.get("input") or {}) for b in (m.get("content") if isinstance(m.get("content"), list) else [])
                if isinstance(b, dict) and b.get("type") == "tool_use"]
    return out


# Lo que el programa que lanza subagentes puede colar por su cuenta: memoria del proyecto y estado de git.
CONTEXTO_AJENO = ("MEMORY.md", "gitStatus")


def contexto_ajeno(transcripcion: Path) -> list[str]:
    """Contexto que el examinado recibió sin pedirlo y que un agente real no tendría."""
    texto = transcripcion.read_text(encoding="utf-8")
    return [f"recibió contexto ajeno al enunciado: {c}" for c in CONTEXTO_AJENO if c in texto]


def infracciones(hechos: list[tuple[str, dict]], sesion: str) -> list[str]:
    """Lo que se sale de leer ``<sesion>/enunciado.md`` y ejecutar ``<sesion>/tool.sh``."""
    malas = []
    for nombre, args in hechos:
        if nombre == "SubagentHandback":   # el mensaje final con el que el sistema cierra un subagente
            continue
        if nombre == "Read" and str(args.get("file_path", "")).replace("\\", "/").endswith(f"/{sesion}/enunciado.md"):
            continue
        if nombre == "Bash":
            orden = re.sub(r"<<\s*'?\"?(\w+)'?\"?\n.*?\n\s*\1\s*(?:\n|$)", "\n", str(args.get("command", "")), flags=re.S)
            orden = re.sub(r"'[^']*'", "ARG", re.sub(r"\"[A-Za-z]:/[^\"]*/tool\.sh\"", lambda m: m.group(0).strip('"'), orden))
            partes = [p.strip() for p in re.split(r"&&|\|\||;|\n|(?<![>&])&(?![>&\d])", orden) if p.strip()]
            propia = re.compile(rf"^bash \S*/{sesion}/tool\.sh (?:llamar|responder)\b[^|<>$`]*(?:2>&1|2>/dev/null)?\s*(?:\|\s*(?:head|tail)\b[^|<>$`]*)?$")
            if partes and all(propia.match(p) or re.fullmatch(r"wait|echo [^|<>$`]*", p) for p in partes):
                continue
        malas.append(f"{nombre}: {json.dumps(args, ensure_ascii=False)[:200]}")
    return malas


# --- Nota ---------------------------------------------------------------------------------------
def corregir(p: dict, registro: list[dict], respuesta: dict | None, malas: list[str] | None = None) -> dict:
    """Nota de una pregunta, con cada regla por separado y el detalle de lo que falla."""
    r = respuesta or {"campos": {}, "texto": "", "citas": []}
    campos = r["campos"] if isinstance(r["campos"], dict) else {}
    texto, citas = str(r["texto"]), r["citas"] if isinstance(r["citas"], list) else []
    abierta, entregada = p.get("abierta", False), respuesta is not None
    if abierta:
        bien = {k: entregada and hecho_bien(c, texto) for k, c in p["campos"].items()}
        campos = {}
    else:
        bien = {k: entregada and k in campos and campo_bien(c, campos[k]) for k, c in p["campos"].items()}
    correctos = [campos[k] for k, b in bien.items() if b and k in campos]
    inventadas, propias = cifras_sin_apoyo(texto, p["pregunta"], registro, correctos)
    futuras = fechas_futuras(texto, p["fecha"], p["pregunta"] + json.dumps([x["salida"] for x in registro]))
    faltan = avisos_bien(p["avisos"], texto)
    cita = (p["citas"] is None or dia_en_texto(texto, registro)) if abierta else cita_bien(p["citas"], citas, registro, p["fecha"])
    reglas = {
        "datos": sum(bien.values()) / len(bien), "tool": float(tools_bien(p["tools"], registro)),
        "argumentos": float(argumentos_bien(p["argumentos"], registro)),
        "cita": float(entregada and cita and not futuras),
        "avisos": 1.0 - len(faltan) / len(p["avisos"]) if p["avisos"] else float(entregada),
        "sin_inventar": float(entregada and not inventadas), "llamadas": float(0 < len(registro) <= p["max_llamadas"])}
    anulada = bool(malas)
    nota = 0.0 if anulada else round(sum(PUNTOS[k] * v for k, v in reglas.items()), 2)
    aprobada = not anulada and reglas["datos"] == 1 and reglas["tool"] == 1 and not inventadas and not futuras
    return {"id": p["id"], "agente": p["agente"], "reserva": p["reserva"], "abierta": abierta, "nota": nota, "aprobada": aprobada, "anulada": anulada,
            "reglas": {k: round(v, 2) for k, v in reglas.items()}, "llamadas": [x["tool"] for x in registro],
            "campos_mal": {k: {"dado": campos.get(k), "esperado": p["campos"][k]["esperado"]} for k, b in bien.items() if not b},
            "avisos_que_faltan": faltan, "cifras_inventadas": inventadas, "cuentas_propias": propias, "fechas_futuras": futuras,
            "infracciones": malas or [], "fallos_internos": sum(bool(x.get("fallo_interno")) for x in registro)}


def por_tool(preguntas: list[dict], notas: list[dict]) -> dict[str, dict]:
    """Por tool, las preguntas en las que hacía falta (única de su grupo) o en las que se usó como válida."""
    de = {n["id"]: n for n in notas}
    out: dict[str, dict] = {}
    for p in preguntas:
        if p["id"] not in de:
            continue
        n = de[p["id"]]
        for g in p["tools"]:
            for t in g:
                if len(g) == 1 or t in n["llamadas"]:
                    x = out.setdefault(t, {"preguntas": 0, "usada": 0, "aprobadas": 0, "nota": 0.0})
                    x["preguntas"] += 1
                    x["usada"] += t in n["llamadas"]
                    x["aprobadas"] += n["aprobada"]
                    x["nota"] += n["nota"]
    return {t: {**x, "nota": round(x["nota"] / x["preguntas"], 2)} for t, x in sorted(out.items())}


def resumen(notas: list[dict]) -> dict:
    return {"preguntas": len(notas), "aprobadas": sum(n["aprobada"] for n in notas),
            "nota": round(sum(n["nota"] for n in notas) / len(notas), 2) if notas else None,
            "anuladas": sum(n["anulada"] for n in notas)}


def azar(vueltas: dict[int, list[dict]], total: int) -> dict:
    """Cuánto cambia la nota al repetir las mismas preguntas, y el margen (95 %) que eso da a la nota de ``total`` preguntas.

    La desviación es la que hay dentro de cada pregunta entre vueltas; el margen, 1,96 veces la de la media."""
    comunes = set.intersection(*({n["id"] for n in v} for v in vueltas.values()))
    por = {i: [n for v in vueltas.values() for n in v if n["id"] == i] for i in comunes}

    def medida(clave: str) -> dict:
        x = {i: [float(n[clave]) for n in ns] for i, ns in por.items()}
        var = sum(sum((a - sum(v) / len(v)) ** 2 for a in v) / (len(v) - 1) for v in x.values()) / len(x)
        return {"por_vuelta": [round(sum(float(n[clave]) for n in v if n["id"] in comunes) / len(comunes), 3) for v in vueltas.values()],
                "desviacion_por_pregunta": round(var ** 0.5, 3), "margen_95": round(1.96 * (var / total) ** 0.5, 3)}
    return {"preguntas": sorted(comunes), "vueltas": len(vueltas), "aprobada": medida("aprobada"), "nota": medida("nota"),
            "cambian": {i: [n["aprobada"] for n in ns] for i, ns in sorted(por.items()) if len({n["aprobada"] for n in ns}) > 1}}


def leer_sesion(carpeta: Path) -> tuple[list[dict], dict | None]:
    reg, res = carpeta / "registro.jsonl", carpeta / "respuesta.json"
    filas = [json.loads(x) for x in reg.read_text(encoding="utf-8").splitlines()] if reg.exists() else []
    return filas, json.loads(res.read_text(encoding="utf-8")) if res.exists() else None


def main(argv: list[str]) -> int:
    from ejecutor import cargar_preguntas

    carpeta = Path(argv[0])
    opciones = dict(zip(argv[1::2], argv[2::2], strict=True))
    preguntas = cargar_preguntas(Path(opciones["--preguntas"]) if "--preguntas" in opciones else None)
    de = {p["id"]: p for p in preguntas}
    indice = json.loads((carpeta / "indice.json").read_text(encoding="utf-8"))
    hechos: dict[str, list] = {}
    ajeno: dict[str, list[str]] = {}
    if "--transcripciones" in opciones:
        for f in Path(opciones["--transcripciones"]).glob("agent-*.jsonl"):
            a = acciones(f)
            for s in indice:
                if f"/{s}/" in json.dumps(a[:1]).replace("\\\\", "/"):   # lo primero que hace es leer su enunciado
                    hechos.setdefault(s, []).extend(a)
                    ajeno.setdefault(s, []).extend(contexto_ajeno(f))
    vueltas: dict[int, list[dict]] = {}
    for s, x in indice.items():
        registro, respuesta = leer_sesion(carpeta / s)
        if respuesta is None and not registro:
            continue
        malas = infracciones(hechos[s], s) + ajeno[s] if s in hechos else (["sin transcripción que revisar"] if "--transcripciones" in opciones else None)
        vueltas.setdefault(x["vuelta"], []).append({**corregir(de[x["id"]], registro, respuesta, malas), "sesion": s})
    salida = {}
    for v, notas in sorted(vueltas.items()):
        orden = [p["id"] for p in preguntas]
        notas.sort(key=lambda n: orden.index(n["id"]))
        ajuste = [n for n in notas if not n["reserva"]]
        salida[f"vuelta_{v}"] = {
            "global": resumen(notas), "abiertas": resumen([n for n in notas if n["abierta"]]),
            "con_campos": resumen([n for n in notas if not n["abierta"]]), "ajuste": resumen(ajuste), "reserva": resumen([n for n in notas if n["reserva"]]),
            "por_agente": {a: resumen([n for n in notas if n["agente"] == a]) for a in dict.fromkeys(n["agente"] for n in notas)},
            "por_tool": por_tool(preguntas, notas), "preguntas": notas}
    if len(vueltas) > 1:
        salida["azar"] = azar(vueltas, len(vueltas[min(vueltas)]))
    texto = json.dumps(salida, ensure_ascii=False, indent=1)
    if "--salida" in opciones:
        Path(opciones["--salida"]).write_text(texto + "\n", encoding="utf-8", newline="\n")
    ver = opciones.get("--ver-reserva") == "si"
    if "azar" in salida:
        print("azar", {k: v for k, v in salida["azar"].items() if k != "cambian" or ver})
    for v, x in salida.items():
        if v == "azar":
            continue
        print(v, {k: x[k] for k in ("global", "abiertas", "con_campos", "ajuste", "reserva", "por_agente")})
        for n in x["preguntas"]:
            if n["nota"] < 10 and (ver or not n["reserva"]):
                print(" ", n["id"], n["nota"], "aprobada" if n["aprobada"] else "FALLADA", {k: r for k, r in n["reglas"].items() if r < 1},
                      {k: n[k] for k in ("campos_mal", "avisos_que_faltan", "cifras_inventadas", "fechas_futuras", "infracciones") if n[k]})
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
