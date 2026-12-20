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
**Lectura de trazos «a mano» (20/12):** `evals/eval_trazos.py` dibuja 24 piezas con seis imperfecciones de
una mano real (puntas que se pasan o se quedan cortas, rectas torcidas, aristas en dos trazos, varias
aristas sin levantar el lápiz, elipses abiertas o que se pasan, repasos), por separado y juntas. Antes →
ahora: limpio 21 → 22, puntas 16 → 20, torcidas 20 → 21, partidos 21 → 21, sin levantar el lápiz 10 → 21,
elipses 21 → 22, repasos 21 → 20, todas juntas 6 → 15 (de 24). Cambios: los trazos se parten por las
esquinas antes de leerlos (`trazos.py`) y la altura de un trazo vertical se corrige con la distancia entre
rectas paralelas. Probado y descartado: contar lo explicado por longitud; añadir las alturas de paralelas
como candidatas (168 frente a 162 aciertos, pero pierde 2 piezas limpias y es más lento).
**Paso 4, núcleo (20/12):** `conjunto.py` lee uniones de la geometría: taladros coaxiales que cruzan
piezas en contacto → tornillo ISO 4762 + tuerca ISO 4032 (métrica por ISO 273, largo normalizado); cilindro
en taladro de otra pieza → eje; caras enfrentadas en contacto → apoyo. Interferencias y lista de materiales.
La máquina del plan (dos placas, separador, 4 taladros Ø6,6) sale con 4 × ISO 4762 M6x45 y 2 apoyos. Al leer,
una suma sobre otra pieza se propone dos veces: crece esa pieza o empieza una nueva (decide el dibujante).
**Siguiente:** reproducir sesiones reales grabadas en la tableta (isométrica con rejilla); recortar los
pasos lentos (máx ≈ 1,9 s); llevar a SolidWorks cada operación al confirmarse (hoy se construye la pieza entera).
**No hace todavía:** caras no planas, revolución, patrones,
redondeos, dibujos reales, ensamblaje en SolidWorks con relaciones de posición, BiblioteCadia.
**Decisiones (Pau, 18/12):** OpenCASCADE como núcleo en la sombra; repositorio nuevo; isométrica con
rejilla como entrada inicial; verificador y búsqueda antes que entrenar modelos.
