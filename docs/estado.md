# Estado · 18/12/2026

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

**Paso 3 (en curso):** el programa confirmado ya se traduce a un plan de árbol de SolidWorks (un croquis
en plano base desplazado + extrusión o corte por operación), probado contra el núcleo en las tres
orientaciones. Falta la prueba en SolidWorks real: `python scripts/probar_solidworks.py`.
**Siguiente:** reproducir sesiones reales grabadas en la tableta (isométrica con rejilla); bajar la latencia
por paso (hoy ≈ 1,3 s, objetivo < 0,5 s); traducir el programa confirmado a SolidWorks por el MCP.
**No hace todavía:** caras no planas, operaciones en caras laterales probadas, revolución, patrones,
redondeos, uniones entre piezas, dibujos reales.
**Decisiones (Pau, 18/12):** OpenCASCADE como núcleo en la sombra; repositorio nuevo; isométrica con
rejilla como entrada inicial; verificador y búsqueda antes que entrenar modelos.
