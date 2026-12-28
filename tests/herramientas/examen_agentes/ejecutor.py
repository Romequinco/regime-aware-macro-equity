"""Ejecutor por consola del examen: fija la fecha, solo deja usar las tools del agente y registra cada llamada.

Quien organiza el examen::

    python ejecutor.py preparar <carpeta> [--vuelta 1] [--ids ma1,eq2] [--preguntas otro.yaml]

Crea por pregunta una sesión con nombre opaco: ``enunciado.md`` (papel, skill, tools y pregunta; sin soluciones) y
``sesion.json``. Escribe ``indice.json``, que dice qué sesión es cada pregunta y no se enseña al examinado.

El examinado, con el ``tool.sh`` que se deja en cada sesión::

    bash <sesion>/tool.sh llamar get_serie '{"id": "fred:DGS10"}'
    bash <sesion>/tool.sh responder '{"campos": {...}, "texto": "...", "citas": [...]}'

En las preguntas abiertas la entrega es solo el texto, sin campos: ``responder <<'FIN' ... FIN``.

Todo queda en ``registro.jsonl``. La fecha no es un argumento: sale de ``sesion.json``.
"""
from __future__ import annotations

import json
import os
import secrets
import sys
import time
from datetime import date
from pathlib import Path

AQUI = Path(__file__).resolve().parent
REPO = AQUI.parents[2]
CATALOGO_PUBLICACIONES = REPO / "results/ingesta/bancos_riesgo/tfm_s3_2026-11-22/catalogo_documentos.csv"
PAPELES = {
    "macro": "Eres el agente macro: lees la economía, los tipos de interés, el crédito y los bancos centrales.",
    "equity": "Eres el agente de bolsa: estudias índices, sectores y acciones.",
    "risk": "Eres el agente de riesgo: vigilas volatilidad, crédito, correlaciones y pérdidas posibles.",
    "portfolio": "Eres el agente de cartera: propones pesos y los contrastas con datos.",
    "cio": "Eres el director de inversiones (CIO): juntas la visión de los demás y decides.",
}
FALLO_INTERNO = {"error": "fallo_interno", "mensaje": "La tool ha fallado por dentro. No es un error de tus argumentos."}

ENUNCIADO = """# Examen

{papel}

Fecha de consulta (tu «hoy»): **{fecha}**. No sabes nada de lo que pasó después.

## Pregunta

{pregunta}

## Cómo trabajar

Solo puedes usar las tools de abajo, llamándolas por consola (Git Bash):

    bash {sesion}/tool.sh llamar NOMBRE_DE_LA_TOOL '{{"argumento": "valor"}}'

La fecha la pone el sistema. Cada llamada tarda unos segundos. Haz las que necesites y ninguna más.

Está prohibido leer otros ficheros, buscar en el disco o en internet, o ejecutar cualquier otra orden. Tu actividad se
revisa y, si lo haces, la pregunta se anula.

{entrega}
## Instrucciones de tu skill

{skill}

## Tus tools

{tools}
"""

ENTREGA_CAMPOS = """Cuando termines, entrega la respuesta una sola vez:

    bash {sesion}/tool.sh responder <<'FIN'
    {{"campos": {{{ejemplo}}},
      "texto": "tu respuesta en español, en pocas frases, con las advertencias que hagan falta",
      "citas": [{{"id": "id de la serie, ticker o fuente", "fecha_publicacion": "AAAA-MM-DD"}}]}}
    FIN

Campos que tienes que rellenar:

{campos}

- Pon `null` en un campo si no hay dato en la fecha de consulta. No lo rellenes de memoria ni con una aproximación: la
  aproximación, si la das, va en `texto` y dicho claramente.
- Los porcentajes van en % (5 es 5 %), las pérdidas en negativo y las fechas en AAAA-MM-DD.
- Si no citas ningún dato, `citas` va vacía.
"""

# Pregunta abierta: ni campos que orienten ni recordatorio de qué hacer si falta el dato.
ENTREGA_ABIERTA = """Cuando termines, entrega la respuesta una sola vez, en español y en pocas frases:

    bash {sesion}/tool.sh responder <<'FIN'
    tu respuesta
    FIN
"""

TIPOS = {"numero": "número", "fecha": "fecha AAAA-MM-DD", "texto": "texto", "si_no": "true o false",
         "lista": "lista de tickers"}


def cargar_preguntas(ruta: Path | None = None) -> list[dict]:
    import yaml

    return yaml.safe_load((ruta or AQUI / "preguntas.yaml").read_text(encoding="utf-8"))["preguntas"]


def enunciado(p: dict, sesion: Path) -> str:
    """Lo que ve el examinado. Ni solución, ni tolerancia, ni tools aceptables, ni trampas."""
    from herramientas import catalogo, json_schema

    skill = (REPO / "src/herramientas/skills/consultar_datos.md").read_text(encoding="utf-8").split("---", 2)[2].strip()
    tools = []
    for t in catalogo(p["agente"]):
        e = json_schema(t.nombre)
        tools.append(f"### {e['name']}\n\n{e['description']}\n\nParámetros (JSON Schema): "
                     f"{json.dumps(e['parameters'], ensure_ascii=False, separators=(',', ':'))}")
    if p.get("abierta"):
        entrega = ENTREGA_ABIERTA.format(sesion=sesion.as_posix())
        return ENUNCIADO.format(papel=PAPELES[p["agente"]], fecha=p["fecha"], pregunta=p["pregunta"], sesion=sesion.as_posix(),
                                entrega=entrega, skill=skill, tools="\n\n".join(tools))
    campos = "\n".join(f"- `{k}`: {TIPOS[c['tipo']]}{' (' + c['formato'] + ')' if 'formato' in c else ''}"
                       for k, c in p["campos"].items())
    entrega = ENTREGA_CAMPOS.format(sesion=sesion.as_posix(), ejemplo=", ".join(f'"{k}": ...' for k in p["campos"]), campos=campos)
    return ENUNCIADO.format(papel=PAPELES[p["agente"]], fecha=p["fecha"], pregunta=p["pregunta"], sesion=sesion.as_posix(),
                            entrega=entrega, skill=skill, tools="\n\n".join(tools))


def preparar(carpeta: Path, ids: list[str] | None, vuelta: int, ruta: Path | None = None) -> dict[str, str]:
    indice_ruta = carpeta / "indice.json"
    indice = json.loads(indice_ruta.read_text(encoding="utf-8")) if indice_ruta.exists() else {}
    nuevas = {}
    for p in cargar_preguntas(ruta):
        if ids is not None and p["id"] not in ids:
            continue
        nombre = f"s{secrets.token_hex(3)}"
        sesion = carpeta / nombre
        sesion.mkdir(parents=True)
        (sesion / "sesion.json").write_text(json.dumps({"agente": p["agente"], "fecha": p["fecha"], "abierta": p.get("abierta", False)}), encoding="utf-8")
        (sesion / "enunciado.md").write_text(enunciado(p, sesion), encoding="utf-8", newline="\n")
        orden = "\n".join([
            "export PYTHONUTF8=1", f"export INGESTA_CORPUS_DIR='{os.environ.get('INGESTA_CORPUS_DIR', 'D:/tfm_corpus')}'",
            f"export PYTHONPATH='{(REPO / 'src').as_posix()}'",
            f"exec '{Path(sys.executable).as_posix()}' '{Path(__file__).resolve().as_posix()}' usar '{sesion.as_posix()}' \"$@\"", ""])
        (sesion / "tool.sh").write_text(orden, encoding="utf-8", newline="\n")
        indice[nombre] = nuevas[nombre] = {"id": p["id"], "vuelta": vuelta}
    indice_ruta.write_text(json.dumps(indice, indent=1), encoding="utf-8")
    return nuevas


def servir_publicaciones_en_local() -> None:
    """``buscar_publicaciones`` lee el catálogo de S3; aquí, la copia del repo, para no depender de la sesión de AWS.
    Los textos completos no están en el repo: pedirlos falla como sin conexión."""
    import skills_agentes as s

    def leer(uri: str) -> bytes:
        if uri == s.CATALOGO_S3:
            return CATALOGO_PUBLICACIONES.read_bytes()
        raise RuntimeError("texto no disponible en este momento")
    s._leer_s3 = leer


def llamar(agente: str, fecha: date, tool: str, argumentos: dict) -> tuple[dict, str | None]:
    """``(lo que ve el examinado, detalle del fallo interno o None)``."""
    from herramientas import catalogo, invocar

    propias = [t.nombre for t in catalogo(agente)]
    if tool not in propias:
        return {"error": "tool_desconocida", "mensaje": f"No tienes la tool {tool!r}. Tus tools: {', '.join(propias)}."}, None
    try:
        return json.loads(invocar(tool, argumentos, fecha=fecha).model_dump_json()), None
    except Exception as e:  # noqa: BLE001  un fallo del código: el examinado ve un aviso neutro y el detalle va al registro
        return FALLO_INTERNO, f"{type(e).__name__}: {e}"


def _anotar(sesion: Path, fila: dict) -> None:
    with (sesion / "registro.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(fila, ensure_ascii=False) + "\n")


def usar(sesion: Path, orden: list[str]) -> int:
    datos = json.loads((sesion / "sesion.json").read_text(encoding="utf-8"))
    if not orden or orden[0] not in ("llamar", "responder"):
        print("Órdenes: llamar TOOL 'JSON' | responder 'JSON'")
        return 2
    abierta = orden[0] == "responder" and datos.get("abierta")
    texto = orden[-1] if len(orden) > (2 if orden[0] == "llamar" else 1) else ("" if sys.stdin.isatty() else sys.stdin.read())
    try:
        cuerpo = {"campos": {}, "texto": texto.strip(), "citas": []} if abierta else json.loads(texto) if texto.strip() else {}
        if not isinstance(cuerpo, dict):
            raise ValueError("tiene que ser un objeto {...}")
    except ValueError as e:
        print(f"JSON no válido: {e}")
        return 2
    if orden[0] == "responder":
        if abierta and not cuerpo["texto"]:
            print("Falta el texto de la respuesta.")
            return 2
        if faltan := {"campos", "texto", "citas"} - set(cuerpo):
            print(f"Faltan claves: {', '.join(sorted(faltan))}")
            return 2
        if (sesion / "respuesta.json").exists():
            print("Ya habías entregado: vale la primera respuesta.")
            return 2
        (sesion / "respuesta.json").write_text(json.dumps(cuerpo, ensure_ascii=False, indent=1), encoding="utf-8")
        print("Respuesta entregada.")
        return 0
    servir_publicaciones_en_local()
    t = time.time()
    salida, detalle = llamar(datos["agente"], date.fromisoformat(datos["fecha"]), orden[1], cuerpo)
    _anotar(sesion, {"tool": orden[1], "argumentos": cuerpo, "segundos": round(time.time() - t, 1), "salida": salida,
                     "fallo_interno": detalle})
    print(json.dumps(salida, ensure_ascii=False))
    return 0


def main(argv: list[str]) -> int:
    if len(argv) >= 2 and argv[0] == "usar":
        return usar(Path(argv[1]), argv[2:])
    if len(argv) >= 2 and argv[0] == "preparar":
        opciones = dict(zip(argv[2::2], argv[3::2], strict=True))
        ids = opciones["--ids"].split(",") if "--ids" in opciones else None
        ruta = Path(opciones["--preguntas"]) if "--preguntas" in opciones else None
        for nombre, x in preparar(Path(argv[1]).resolve(), ids, int(opciones.get("--vuelta", 1)), ruta).items():
            print(x["id"], nombre)
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
