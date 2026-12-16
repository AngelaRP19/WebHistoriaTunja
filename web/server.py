"""Servidor mínimo de «Cronista de Tunja».

Sirve la página estática y reenvía las preguntas al endpoint de Databricks.
El token se lee de la variable de entorno DATABRICKS_TOKEN (archivo web/.env)
y nunca llega al navegador ni se escribe en los logs.
"""

import ast
import json
import os
import re
import time
import unicodedata
from collections import defaultdict, deque
from pathlib import Path

import requests
from dotenv import load_dotenv
from flask import Flask, jsonify, request, send_from_directory

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

app = Flask(__name__, static_folder=str(BASE_DIR / "static"), static_url_path="")

TIMEOUT_SEGUNDOS = 120
MAX_MENSAJES = 6
MAX_CARACTERES = 2000

MSG_DESPERTANDO = (
    "El cronista está despertando; la primera pregunta puede tardar 1 o 2 minutos. "
    "Intenta de nuevo."
)
MSG_AUTENTICACION = "Problema de autenticación con el endpoint."
MSG_GENERICO = "No pude consultar al cronista en este momento. Intenta de nuevo más tarde."
MSG_PETICION = "La pregunta no es válida. Escribe una pregunta e intenta de nuevo."

HERRAMIENTAS = {
    "buscar_historia_tunja": "buscar_historia_tunja",
    "workspace__historia_tunja__listar_lugares_historicos": "listar_lugares_historicos",
    "listar_lugares_historicos": "listar_lugares_historicos",
}

RE_CORCHETES = re.compile(r"\[([^\[\]\n]+)\](?!\()")
# Encabezado de la sección final «Fuentes:» (con o sin negritas o almohadillas).
RE_SECCION_FUENTES = re.compile(r"^[ \t#*_]*Fuentes[ \t]*:?[ \t*_]*$", re.IGNORECASE | re.MULTILINE)


# Límite sencillo por IP (en memoria) para que nadie gaste el endpoint de Databricks.
LIMITE_PETICIONES = 12
VENTANA_SEGUNDOS = 60
_peticiones = defaultdict(deque)
MSG_LIMITE = "Demasiadas preguntas seguidas. Espera un minuto e intenta de nuevo."


def excede_limite():
    ip = (request.headers.get("X-Forwarded-For") or request.remote_addr or "?").split(",")[0].strip()
    ahora = time.monotonic()
    cola = _peticiones[ip]
    while cola and ahora - cola[0] > VENTANA_SEGUNDOS:
        cola.popleft()
    if len(cola) >= LIMITE_PETICIONES:
        return True
    cola.append(ahora)
    if len(_peticiones) > 5000:  # evita que el diccionario crezca sin fin
        _peticiones.clear()
    return False


def error(mensaje, estado):
    return jsonify({"error": mensaje}), estado


def normalizar(titulo):
    """Minúsculas, sin tildes ni signos: «Casa del Fundador.pdf» ~ «casa del fundador pdf»."""
    t = unicodedata.normalize("NFKD", str(titulo).casefold())
    t = "".join(c for c in t if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", t).split())


def url_valida(url):
    return isinstance(url, str) and re.match(r"https?://\S+$", url.strip()) is not None


def limpiar_historial(datos):
    """Valida los mensajes y se queda con los últimos MAX_MENSAJES."""
    mensajes = datos.get("mensajes") if isinstance(datos, dict) else None
    if not isinstance(mensajes, list) or not mensajes:
        return None
    limpios = []
    for m in mensajes:
        if not isinstance(m, dict):
            return None
        rol, contenido = m.get("role"), m.get("content")
        if rol not in ("user", "assistant") or not isinstance(contenido, str):
            return None
        contenido = contenido.strip()[:MAX_CARACTERES]
        if contenido:
            limpios.append({"role": rol, "content": contenido})
    limpios = limpios[-MAX_MENSAJES:]
    if not limpios or limpios[-1]["role"] != "user":
        return None
    # El historial debe empezar con un mensaje del usuario.
    while limpios and limpios[0]["role"] != "user":
        limpios.pop(0)
    return limpios or None


def cargar_salida(salida):
    """Convierte el output de una herramienta (string estilo Python, o JSON) en objetos.

    El string usa comillas simples, por lo que no es JSON válido: se usa
    ast.literal_eval y, si falla, json.loads.
    """
    if not isinstance(salida, str):
        return salida
    for cargar in (ast.literal_eval, json.loads):
        try:
            return cargar(salida)
        except (ValueError, SyntaxError, MemoryError, RecursionError):
            continue
    return None


def recolectar_urls(valor, urls, profundidad=0):
    """Busca en cualquier estructura anidada pares título/archivo -> URL."""
    if profundidad > 6:
        return
    if isinstance(valor, dict):
        meta = valor.get("metadata") if isinstance(valor.get("metadata"), dict) else valor
        url = meta.get("url")
        if url_valida(url):
            for campo in ("titulo", "title", "file_name", "nombre"):
                nombre = meta.get(campo)
                if nombre:
                    urls.setdefault(normalizar(nombre), url.strip())
                    urls.setdefault(normalizar(re.sub(r"\.\w{2,4}$", "", str(nombre))), url.strip())
        for v in valor.values():
            if isinstance(v, (dict, list)):
                recolectar_urls(v, urls, profundidad + 1)
    elif isinstance(valor, list):
        for v in valor:
            recolectar_urls(v, urls, profundidad + 1)


def buscar_url(clave, urls):
    if clave in urls:
        return urls[clave]
    if len(clave) >= 8:  # coincidencia parcial: el modelo a veces acorta el título
        for k, u in urls.items():
            if len(k) >= 8 and (clave in k or k in clave):
                return u
    return None


def procesar_respuesta(datos):
    herramienta = None
    urls = {}  # título normalizado -> url
    texto = ""

    for item in datos.get("output") or []:
        if not isinstance(item, dict):
            continue
        tipo = item.get("type")

        if tipo == "function_call":
            herramienta = HERRAMIENTAS.get(item.get("name"), herramienta)

        elif tipo == "function_call_output":
            recolectar_urls(cargar_salida(item.get("output")), urls)

        elif tipo == "message":
            for parte in item.get("content") or []:
                if isinstance(parte, dict) and isinstance(parte.get("text"), str):
                    texto = parte["text"]
                    break

    fuentes, vistos, urls_usadas = [], set(), set()
    for titulo in RE_CORCHETES.findall(texto):
        titulo = titulo.strip()
        clave = normalizar(titulo)
        if clave in vistos:
            continue
        vistos.add(clave)
        fuente = {"titulo": titulo}
        url = buscar_url(clave, urls)
        if url:
            if url in urls_usadas:  # mismo documento citado con otro nombre
                continue
            urls_usadas.add(url)
            fuente["url"] = url
        else:
            print(f"Fuente sin URL en la metadata: «{titulo}» (títulos con URL: {len(urls)})")
        fuentes.append(fuente)

    # La lista de fuentes se muestra aparte: se quita la sección final del texto.
    secciones = list(RE_SECCION_FUENTES.finditer(texto))
    if secciones:
        recortado = texto[: secciones[-1].start()].rstrip()
        if recortado:
            texto = recortado

    # En la lista de lugares históricos las citas entre corchetes estorban: se quitan del
    # texto y las fuentes quedan solo en la lista de enlaces.
    if herramienta == "listar_lugares_historicos":
        sin_citas = RE_CORCHETES.sub("", texto)
        sin_citas = re.sub(r"[ \t]+([.,;:])", r"\1", sin_citas)
        sin_citas = re.sub(r"[ \t]{2,}", " ", sin_citas)
        texto = sin_citas.strip() or texto

    return texto, herramienta, fuentes


@app.post("/api/chat")
def chat():
    token = os.getenv("DATABRICKS_TOKEN", "").strip()
    endpoint = os.getenv("DATABRICKS_ENDPOINT_URL", "").strip()
    if not token or token == "pega_aqui_tu_token" or not endpoint:
        print("Configuración incompleta: falta DATABRICKS_TOKEN o DATABRICKS_ENDPOINT_URL en web/.env")
        return error(
            MSG_AUTENTICACION + " Falta configurar el token en el servidor (web/.env).", 401
        )

    if excede_limite():
        return error(MSG_LIMITE, 429)

    historial = limpiar_historial(request.get_json(silent=True))
    if historial is None:
        return error(MSG_PETICION, 400)

    inicio = time.monotonic()
    try:
        r = requests.post(
            endpoint,
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            json={"input": historial},
            timeout=TIMEOUT_SEGUNDOS,
        )
    except requests.Timeout:
        print("Timeout consultando el endpoint de Databricks")
        return error(MSG_DESPERTANDO, 503)
    except requests.RequestException as exc:
        print(f"Error de red consultando el endpoint: {type(exc).__name__}")
        return error(MSG_GENERICO, 502)

    if r.status_code == 503:
        return error(MSG_DESPERTANDO, 503)
    if r.status_code in (401, 403):
        print(f"El endpoint respondió {r.status_code}")
        return error(MSG_AUTENTICACION, 401)
    if not r.ok:
        print(f"El endpoint respondió {r.status_code}: {r.text[:300]}")
        return error(MSG_GENERICO, 502)

    try:
        texto, herramienta, fuentes = procesar_respuesta(r.json())
    except Exception as exc:  # respuesta con forma inesperada
        print(f"No se pudo interpretar la respuesta: {type(exc).__name__}: {exc}")
        return error(MSG_GENERICO, 502)

    if not texto:
        print("La respuesta del endpoint no trae un mensaje final")
        return error(MSG_GENERICO, 502)

    return jsonify(
        {
            "respuesta": texto,
            "herramienta": herramienta,
            "fuentes": fuentes,
            "segundos": round(time.monotonic() - inicio, 1),
        }
    )


@app.get("/fuentes")
def lista_fuentes():
    """Muestra fuentes/fuentes.csv del repositorio, si existe."""
    carpeta = BASE_DIR.parent / "fuentes"
    if (carpeta / "fuentes.csv").is_file():
        return send_from_directory(
            carpeta, "fuentes.csv", mimetype="text/plain", max_age=0
        )
    return (
        "<!DOCTYPE html><html lang='es'><meta charset='utf-8'><title>Fuentes</title>"
        "<p>La lista de fuentes (fuentes/fuentes.csv) todavía no está en este proyecto.</p>",
        404,
    )


@app.get("/")
def inicio():
    return send_from_directory(app.static_folder, "index.html")


if __name__ == "__main__":
    app.run(
        host=os.getenv("HOST", "127.0.0.1"),
        port=int(os.getenv("PORT", "5000")),
        debug=False,
    )
