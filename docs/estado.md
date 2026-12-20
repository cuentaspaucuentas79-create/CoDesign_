# Estado · 20/12/2026

**Objetivo:** del boceto a mano alzada al ensamblaje con árbol de operaciones en SolidWorks.
**Hecho (paso 1 del plan):** programa de diseño, núcleo en la sombra (build123d), verificador y búsqueda
de la siguiente operación sobre caras planas: saliente y cajera rectangulares, taladro pasante.
**Medido (solo sintético, 10 piezas por longitud, temblor 0,4 mm):**

| Operaciones | Piezas bien (desviación media < 1 mm) | Segundos por pieza |
| --- | --- | --- |
| 1 | 10/10 | 0,7 |
| 2 | 8/10 | 2,1 |
| 3 | 9/10 | 4,2 |
| 4 | 8/10 | 5,1 |

**Paso 3 (hecho, 20/12):** el programa confirmado se traduce a un árbol de SolidWorks (un croquis en plano
base desplazado + extrusión o corte por operación) y se construye por COM. Probado en SolidWorks 2020 SP5:
la pieza de ejemplo y saliente y corte en las seis caras coinciden en volumen y centro de masas
(`python scripts/probar_solidworks.py --caras`).
**Latencia (20/12):** por paso, media 0,34 s, mediana 0,36 s, p90 0,63 s (antes 1,57 / 1,65 / 3,14 s en
este PC; 81 pasos de piezas de 1 a 4 operaciones). Mismos aciertos en el eval. Lo que quedaba: HLR de
OpenCASCADE directo sin la limpieza de build123d, distancias con árbol k-d, y caché de marcos, prefijos
compilados y trazos remuestreados.
**Siguiente:** reproducir sesiones reales grabadas en la tableta (isométrica con rejilla); recortar los
pasos lentos (máx ≈ 1,9 s); llevar a SolidWorks cada operación al confirmarse (hoy se construye la pieza entera).
**No hace todavía:** caras no planas, revolución, patrones,
redondeos, uniones entre piezas, dibujos reales.
**Decisiones (Pau, 18/12):** OpenCASCADE como núcleo en la sombra; repositorio nuevo; isométrica con
rejilla como entrada inicial; verificador y búsqueda antes que entrenar modelos.
