# Buscador Inmobiliario Chile (TOCTOC + Portal Inmobiliario)

Aplicativo local en **Python + Playwright + FastAPI + SQLite** diseñado para comparar ofertas de **compra (usado o proyecto nuevo)** en **TOCTOC** y **Portal Inmobiliario**, calcular automáticamente su potencial (**UF/m² vs la zona** y **rentabilidad bruta / Cap Rate** comparando con los arriendos de la misma comuna), guardar favoritos y rastrear **bajas de precio** en el tiempo.

## Cómo iniciar

1. Haz doble clic en **`Iniciar_Buscador.bat`** dentro de esta carpeta (`Desktop\BuscadorInmobiliario`).
2. Se abrirá automáticamente tu navegador en `http://127.0.0.1:8765`.
3. Selecciona una o más comunas (por defecto viene configurado para **Compra · Usado · Departamento** + **Comparar con arriendos de la zona**) y presiona **Buscar ahora en portales**.

## Funciones principales

- **Doble portal con Playwright real**:
  - **TOCTOC**: extrae ~260 publicaciones estructuradas por carga (distinguiendo `Venta Usado` vs `Venta Nuevo` y `Arriendo`).
  - **Portal Inmobiliario**: recorre las páginas con pausas corteses y perfil de navegador persistente (`data/browser_profile`).
  - **Manejo transparente de verificaciones**: si algún portal muestra una verificación de seguridad, el aplicativo **pausa automáticamente** y te avisa para que la completes en la ventana visible de Chromium y luego presiones *Continuar búsqueda*.
- **Análisis de potencial por oferta**:
  - **UF/m² vs mediana de la zona**: destaca en verde cuánto más barata está cada propiedad frente a la mediana de su comuna.
  - **Comparativa con arriendo de la zona**: descarga arriendos de la misma comuna/tipología para estimar arriendo mensual, **Rentabilidad Bruta anual (Cap Rate %)** y años de recuperación.
  - **Puntaje de oportunidad (0–100)** con etiquetas explicativas.
- **Base de datos SQLite local (`data/inmobiliaria.db`)**:
  - Guarda todas las propiedades, favoritos, notas personales, perfiles de búsqueda e **historial de cambios de precio** cada vez que vuelves a ejecutar una búsqueda.
- **Exportación a Excel (`.xlsx`)**: descarga las ofertas filtradas con todas sus métricas calculadas.
