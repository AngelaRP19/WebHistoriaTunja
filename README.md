# Cronista de Tunja

Página web del chat RAG sobre la historia de Tunja (Colombia), desplegado en Databricks Model Serving.

## Página web

La página es estática (HTML, CSS y JavaScript puro) y un servidor Flask mínimo la sirve y reenvía las preguntas al endpoint de Databricks. El navegador nunca ve el token.

1. Instala las dependencias:

   ```powershell
   pip install -r web/requirements.txt
   ```

2. Copia `web/.env.example` a `web/.env` y pon tu token en `DATABRICKS_TOKEN`:

   ```powershell
   Copy-Item web/.env.example web/.env
   ```

3. Arranca el servidor:

   ```powershell
   python web/server.py
   ```

4. Abre <http://localhost:5000>.

> **El token va solo en `web/.env`.** Ese archivo está en `.gitignore`: no lo subas al repositorio, no lo pegues en el código ni en el frontend.

La primera pregunta puede tardar 1 o 2 minutos si el endpoint está dormido.

### Estructura

- `web/server.py`: Flask. Sirve `web/static/` y expone `POST /api/chat`.
- `web/static/`: `index.html`, `styles.css`, `app.js`.
- `web/.env.example`: plantilla de variables de entorno.

## Despliegue

El proyecto está listo para un servicio web de Python (Render, Railway, Heroku u otro que use `Procfile`).

- **Comando de arranque:** el del `Procfile`: `gunicorn --chdir web server:app --bind 0.0.0.0:$PORT --workers 2 --timeout 130`.
- **Instalación:** `pip install -r web/requirements.txt`.
- **Variables de entorno** (se configuran en el panel de la plataforma, no en el repositorio):
  - `DATABRICKS_TOKEN`: tu token.
  - `DATABRICKS_ENDPOINT_URL`: la URL del endpoint (ver `web/.env.example`).
- **Verificación:** abre la URL pública y haz una pregunta. La primera puede tardar 1 o 2 minutos si el endpoint está dormido.
- El servidor limita cada IP a 12 preguntas por minuto.

> `web/.env` nunca se sube al repositorio: en producción el token vive solo en las variables de entorno de la plataforma.
