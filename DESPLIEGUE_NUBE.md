# Guía Rápida: Subir tu Buscador Inmobiliario DS1 a la Nube (24/7 con Contraseña Privada)

Tu aplicativo ya quedó preparado para funcionar **24/7 en la nube** (con tu PC apagado), protegido con **contraseña privada**, vista optimizada para **celular** (iPhone / Android), base inicial ya cargada (`seed_data/inmobiliaria.db`) y actualización de **TOCTOC en vivo** consumiendo muy poca memoria (~80 MB RAM).

---

## Opción A — Railway (la más simple con botón web, ~5 min)

1. Crea una cuenta en [railway.app](https://railway.app) (puedes entrar con GitHub).
2. Sube esta carpeta `BuscadorInmobiliario` a un repositorio **privado** en GitHub (incluyendo la carpeta `seed_data/inmobiliaria.db`, excluyendo `.venv/` y `data/` — ya hay un `.gitignore` listo).
3. En Railway haz clic en **New Project → Deploy from GitHub repo** y selecciona tu repo. Railway detectará automáticamente el `Dockerfile` y `railway.toml`.
4. **Agrega un Volumen persistente** (para que tus favoritos y notas nunca se borren al reiniciar):
   - Entra a tu servicio → pestaña **Volumes** → **Add Volume** → Mount Path: `/data`.
5. **Configura tu contraseña privada:**
   - Pestaña **Variables** → agrega:
     - `APP_PASSWORD` = *(la clave que tú elijas, ej. `MiClaveSecreta2026!`)*
     - `DATA_DIR` = `/data`
     - `CLOUD_MODE` = `true`
6. Pestaña **Settings → Networking → Generate Domain**.
7. ¡Listo! Abre esa URL en tu celular, ingresa tu clave y agrega el acceso directo a la pantalla de inicio (*"Agregar a pantalla de inicio"* en Chrome/Safari) para usarlo como app nativa.

---

## Opción B — Fly.io (servidor en Santiago de Chile `scl`, ultra rápido y económico)

1. Instala `flyctl` y crea tu cuenta en [fly.io](https://fly.io).
2. Abre PowerShell dentro de `BuscadorInmobiliario` y ejecuta:
   ```powershell
   fly auth login
   fly apps create mi-buscador-ds1
   fly volumes create inmobiliaria_data --region scl --size 1
   fly secrets set APP_PASSWORD="TuPasswordPrivada123"
   fly deploy
   ```
   *(Cambia `app = "mi-buscador-ds1"` en `fly.toml` si ese nombre ya está tomado).*
3. Entra a `https://mi-buscador-ds1.fly.dev` desde tu celular o cualquier PC.

---

## Opción C — Render.com

1. Sube la carpeta a un repo privado en GitHub.
2. En [render.com](https://render.com) → **New → Blueprint** → selecciona tu repo (`render.yaml` configura el Docker y el disco persistente `/data` automáticamente).
3. Te pedirá el valor de `APP_PASSWORD` → escribe tu contraseña privada y presiona **Apply**.

---

## Cómo sincronizar con tu PC cuando quieras

- En el menú superior tienes el botón **💾 Respaldo BD**:
  - **⬇️ Descargar `inmobiliaria.db`:** baja a tu PC una copia exacta con todos tus favoritos y notas guardadas desde el teléfono.
  - **⬆️ Subir `inmobiliaria.db`:** si corriste una búsqueda de **Portal Inmobiliario** desde tu PC en casa, subes tu `data/inmobiliaria.db` a la nube en 1 clic.
- **TOCTOC funciona directo en la nube** (modo HTTP ultrarrápido sin Chromium), así que puedes actualizar las 13 comunas desde tu celular cuando quieras.
