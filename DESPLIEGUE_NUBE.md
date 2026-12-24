# Cómo subir tu Buscador Inmobiliario DS1 **100% GRATIS ($0 para siempre, sin tarjeta)**

Esta guía usa **GitHub + Render Free**:
- **Costo:** `$0` para siempre (**no pide tarjeta de crédito**).
- **24/7 con tu PC apagado**, accesible desde tu celular con tu contraseña privada (`KimiLuis1590`).
- **Actualiza TOCTOC en vivo** desde el teléfono.
- **No pierde nunca tus favoritos, notas ni simulador DS1:** opcionalmente los respalda automáticamente en un **GitHub Gist privado** tuyo (también `$0`).

---

## Paso 1: Sube la carpeta a un repositorio privado en GitHub (2 min)

1. Crea una cuenta gratis en [github.com](https://github.com) (si no tienes) y crea un repositorio **Privado** nuevo en [github.com/new](https://github.com/new) llamado `buscador-ds1` *(no marques README ni .gitignore)*.
2. Abre PowerShell dentro de `C:\Users\MeepK\OneDrive\Desktop\BuscadorInmobiliario` y pega (cambiando `TU_USUARIO`):
   ```powershell
   git remote add origin https://github.com/TU_USUARIO/buscador-ds1.git
   git push -u origin main
   ```

---

## Paso 2: (Opcional recomendado, 1 min) Crea un Gist privado para que tus favoritos NUNCA se borren

Como Render Free reinicia el disco si no entras en un rato, este truco gratis guarda tus favoritos, notas y configuración DS1 en un archivo privado de tu mismo GitHub:

1. Entra a [gist.github.com](https://gist.github.com):
   - Filename: `buscador_ds1_user_state.json`
   - Content: `{}`
   - Haz clic en **Create secret gist**.
   - Copia el **ID largo** que sale al final de la URL (ej. `https://gist.github.com/tuusuario/ESTE_ES_EL_GIST_ID`).
2. Entra a [github.com/settings/tokens/new](https://github.com/settings/tokens/new):
   - Note: `Buscador DS1`
   - Expiration: `No expiration`
   - Marca **SOLO** la casilla **`gist`**.
   - Haz clic en **Generate token** y copia el token (`ghp_...`).

---

## Paso 3: Publícalo gratis en Render (2 min, sin tarjeta)

1. Entra a [render.com](https://render.com) → **Get Started for Free** → inicia sesión con **GitHub**.
2. Arriba a la derecha haz clic en **New + → Web Service** (o **Blueprint** para que lea `render.yaml` solo).
3. Selecciona tu repositorio privado `buscador-ds1`:
   - **Language / Runtime:** `Docker`
   - **Instance Type:** **`Free` ($0/month)**
4. En **Environment Variables** agrega:
   - `APP_PASSWORD` = `KimiLuis1590`
   - `CLOUD_MODE` = `true`
   - `DATA_DIR` = `/data`
   - *(Si hiciste el Paso 2)* `GITHUB_GIST_ID` = *(tu Gist ID)* y `GITHUB_TOKEN` = *(tu token `ghp_...`)*
5. Haz clic en **Deploy Web Service**. En ~2 minutos te dará tu link `https://buscador-inmobiliario-ds1.onrender.com`.

---

## Listo para usar en tu celular
- Abre tu link en Chrome (Android) o Safari (iPhone), inicia sesión con `KimiLuis1590` (te recuerda por 30 días) y toca **Agregar a pantalla de inicio** para tenerlo como una app más.
- *(Nota del plan gratis de Render: si pasan 15 min sin que nadie entre, se "duerme" y al volver a abrirlo tarda ~30 segundos en despertar. Tus 10.500 propiedades base y todos tus favoritos/notas se cargan solos al despertar).*
