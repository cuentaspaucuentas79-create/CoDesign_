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
**Paso 4, ensamblaje en SolidWorks (20/12):** `ensamblaje.py` (plan, sin SolidWorks) y `ensamblaje_com.py`
(COM). Cada pieza se construye y se guarda (%TEMP%\codesign2_ensamblaje\<fecha>), se inserta desplazada y
las relaciones de posición la llevan a su sitio: apoyo → coincidente, taladros comunes → concéntrica con giro
bloqueado, tornillo → concéntrico + cabeza coincidente con la cara de entrada, tuerca igual en la de salida.
La primera pieza queda fija; una pieza sin apoyo y taladro común se fija donde está y se avisa. Probado en
SolidWorks 2020 SP5 (`python scripts/probar_ensamblaje.py`): 3 piezas + 4 × ISO 4762 M6x45 + 4 × ISO 4032 M6,
20 relaciones, volúmenes y posiciones exactos, 0 interferencias (y 1 en un caso con piezas solapadas).
Toolbox está instalado, pero en SolidWorks 2020 sus piezas maestras solo traen «Default» y no hay API para
generar una medida: tornillo y tuerca se construyen con sus cotas ISO (sin rosca ni chaflanes) y se pueden
cambiar por Toolbox con «Reemplazar componente». Arandelas ISO 7089 todavía no: con ellas el M6x45 no
llega (36 + 2 × 1,6 + 5,2 + 2 hilos > 45); el largo se tendrá que calcular con arandelas.
Detalles COM probados: AddComponent5 pone el centro de la caja de la pieza (no su origen) en el punto dado;
la normal de una cara plana es `IFace2.Normal` (la de `PlaneParams` puede ir al revés); `CreatePolygon`
recibe un vértice, no el punto medio de un lado.
**Tableta (20/12):** `python -m codesign2.servidor` sirve la app (`tableta/web/`, captura del lápiz heredada
de la app antigua) y la abre Safari del iPad por la Wi-Fi (URL con token que imprime el servidor). Rejilla
isométrica (cuadro = 10 mm de pieza, la misma proyección que `Camara`), lectura de UNA operación tras 0,7 s sin
lápiz (`tableta.py`), fantasma naranja con ✓/✗; ✗ no vuelve a proponer esa lectura ni una parecida (±2 mm);
↶ Trazo, ↶ Operación (también en SolidWorks) y Pieza nueva. Cada ✓ añade su operación al árbol de SolidWorks
en ese momento (hilo COM propio, sin parar la lectura). Graba en `sesiones/` (fuera de git).
Probado en el PC: `scripts/reproducir_sesion.py` reproduce una sesión grabada con sus tiempos contra el
servidor: 110759 y 110820 llegan a SolidWorks con volumen igual al del núcleo, y ↶ quita la operación.
Arreglado: SolidWorks «enganchaba» esquinas a < 0,5 mm de ejes o aristas (+0,9 % / −0,6 % de volumen) aunque
AddToDB esté activo; ahora se apagan los enganches mientras se croquiza y se dejan como estaban.
Lento: SolidWorks tarda 6–9 s por operación (≈ 0,15 s por llamada COM con el PC bloqueado; sin medir desbloqueado).
**Eval de dibujos reales (`evals/eval_reales.py`, casos en `casos_reales.json`, sesiones en sesiones/antiguas):**
0/4 piezas bien, primera operación bien 4/4. Las 4 son cajas dibujadas en alambre: las aristas ocultas se leen
como cajeras o salientes de más. Lectura más lenta 0,95 s.
**Prueba real con la Samsung (23/12):** conecta por la Wi-Fi (regla de firewall «codesign tableta 8765» creada;
URL `http://<IP del PC>:8765/?k=<token>`). Arreglado tras la prueba: mover y acercar con dos dedos (solo la vista);
al reconectar, la hoja se toma del servidor (antes volvían trazos de un servidor anterior); SolidWorks con Y arriba
(`plan(..., y_arriba=True)`: giro (x, y, z) ↦ (x, z, −y), probado en las seis caras) y vista isométrica, para que se
vea como se dibujó (antes la cara larga salía en otro eje); si SolidWorks rechaza una operación, se quita del
programa y se avisa (antes las dos piezas dejaban de coincidir). El ensamblaje (paso 4) sigue con Z arriba.
Sesiones de la prueba en sesiones/sesion_20261223_*.jsonl (casos de fallo para la lectura).
**Ejes comunes (23/12, probado por Pau):** la tableta dibuja los X, Y, Z y el 0,0,0 de SolidWorks y todos los textos
van en esas coordenadas (`a_solidworks`, `describir`); por dentro el núcleo sigue con Z arriba. La pieza de SolidWorks
lleva un sistema de coordenadas «CoDesign 0,0,0». Un lado de la base a menos de 2 mm de un eje va al eje.
`scripts/probar_ejes.py`: 22 vértices iguales en los dos sitios.
**Gestos (los fija Pau, 23/12):** un dedo en una cara = dibujar en ella; dos dedos = mover y acercar; tres dedos = girar,
como la rueda pulsada en SolidWorks. En el PC, rueda o botón derecho giran y un clic elige cara.
**Modo 2D (`croquis.py`):** la cara elegida (también las ocultas, girando antes) se pone de frente, orientada como en
SolidWorks; se lee cualquier contorno cerrado (redondeo 0,5 mm, imán de 1,5 mm al borde de la cara). Al salir, el dibujo se
queda sobre la cara y se arrastra: hacia fuera saliente, hacia dentro corte, y pasante si llega al otro lado. Los
trazos isométricos cuyas aristas quita una operación 2D quedan «resueltos» y no se vuelven a leer.
`scripts/probar_caras_2d.py [--solidworks]`: las seis caras, 12/12 operaciones en su sitio.
**Cualquier forma (`contornos.py`, perfil `Contorno` en `programa.py`):** los trazos se encadenan, se parten en rectas y
arcos por programación dinámica y se ordenan (escuadra, polígono regular, ranura, esquinas redondeadas tangentes); lo que
no encaja es curva libre; un contorno dentro de otro es un agujero. Sin aprendizaje, ~10 ms.
`evals/eval_contornos.py`: 492/528 dibujos sintéticos a mano (491/528 con semillas nuevas), 11 formas, tres temblores; falta
medirlo con dibujos reales de Pau. `scripts/probar_contornos.py`: 9 formas como saliente y corte en SolidWorks real, mismo
volumen (curva libre ±0,04 %). El modo 2D es solo para caras de una pieza ya empezada: la base sale de la isométrica.
Arreglado: la caché de planos base de SolidWorks (`_PLANOS`) podía devolver los de una pieza anterior.
**Botón Centrar (23/12):** encuadra la pieza (en 2D, la cara; sin nada, el 0,0,0) y conserva el giro; «Isométrica» es la que
deshace el giro. Solo cambia la vista.
**Verificado por Pau en la Samsung (23/12):** el giro con tres dedos y las formas del modo 2D van bien.
**Detalle de esa prueba (sesion_20261223_183043.jsonl):** el giro con tres dedos llega desde la Samsung (seis gestos
grabados) y las operaciones 2D confirmadas llegaron todas a SolidWorks. Por revisar con esa sesión: varios contornos
pequeños se leyeron como «contorno de 2, 3 o 9 tramos» o curva libre y no sabemos qué quería dibujar; un saliente de curva
libre dio 95.160 mm³ en SolidWorks y 95.050 en el núcleo (0,12 %); en 2D hubo dibujos que no se leyeron por no estar cerrados.
**Siguiente (pedido por Pau, en este orden):** 1) apartados de Piezas y Ensamblaje: editar una pieza o un ensamblaje completo,
y elegir piezas diseñadas para ponerlas en él (sin empezar; hay base en `conjunto.py` y `ensamblaje.py`, que usan Z arriba);
2) tocar una operación ya hecha, en la pieza o en un árbol en la tableta, y cambiar con el lápiz su medida, posición o
croquis, modificando esa misma operación en SolidWorks (sin empezar). Después: leer las aristas ocultas; acelerar SolidWorks.
**Para trabajar sin molestar a Pau:** el servidor lee `tableta/web` del disco en cada recarga, así que se desarrolla en un
clon aparte (otro puerto, `--sin-solidworks --sin-grabar`). Reiniciar el servidor borra la hoja: pedir permiso antes.
**No hace todavía:** caras no planas, revolución, patrones,
redondeos, dibujos reales, tornillería de Toolbox o BiblioteCadia, arandelas.
**Decisiones (Pau, 18/12):** OpenCASCADE como núcleo en la sombra; repositorio nuevo; isométrica con
rejilla como entrada inicial; verificador y búsqueda antes que entrenar modelos.
