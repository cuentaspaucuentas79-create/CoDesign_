# Estado · 23/12/2026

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
**Formal o literal (23/12, pedido por Pau):** selector en la barra mientras se dibuja en una cara. Formal corrige (un casi
cuadrado queda cuadrado exacto: lados con proporción ≥ 0,92, `croquis.CUADRADO`). Literal (`literal.py`) solo cierra el trazo:
quita cruces, parte en las esquinas y deja cada lado como recta o curva a ≤ 0,25 mm de lo dibujado; ≤ 170 ms. Cambiar de modo
relee lo que ya está dibujado. `scripts/probar_literal.py` en SolidWorks real: 5 operaciones, volumen a 0,0001 %.
**Piezas y ensamblajes (23/12, pedido por Pau):**
- `biblioteca.py`: cada pieza y ensamblaje es un JSON en `datos/` (fuera de git; `--datos` lo cambia) y se guarda en cada
  cambio: reiniciar el servidor ya no borra nada. Borrar lo lleva a `datos/papelera/`. Los archivos de SolidWorks van en
  `datos/solidworks/`; renombrar guarda con el nombre nuevo y deja el archivo viejo.
- `montaje.py`: el ensamblaje guarda qué pieza y dónde (giro y posición), no copias: editar una pieza cambia todas las veces que
  está puesta. Mover por una cara o por flechas, imán que junta caras y alinea taladros, giros de 90° o 15°. No hay
  restricciones guardadas: el hilo «Poner restricciones rápido con el lápiz» estudia cómo; `Montaje` es donde entrarían.
- `puente_sw.py` y `ensamblaje_com.sincronizar`: llevan a SolidWorks solo lo que cambia (compara con la propiedad «CoDesign» del
  archivo). Las piezas quedan colocadas por posición y fijas; tornillos y tuercas se recalculan de los taladros comunes. Si la
  última operación se cambió a mano en SolidWorks, no la borra y avisa.
- `scripts/probar_montaje.py` en SolidWorks real: dos piezas, una puesta dos veces, giro de 15°, editar la pieza repetida,
  deshacer y quitar: mismas posiciones y volúmenes que en la tableta, 0 interferencias.
- Tiempo por cambio en SolidWorks: 7–15 s con pocas piezas; 20–27 s la primera vez que aparece una medida de tornillo.
- COM: `CreateTransform` con una lista de Python da la identidad sin avisar; hay que pasar VARIANT(VT_ARRAY | VT_R8).
- Falta probarlo con la Samsung: solo se ha usado con ratón en el navegador del PC.
**Sin empeorar (23/12):** 90 tests; contornos 492/528; sintético, trazos (12 piezas) y reales iguales que antes; caras 2D 12/12.
**Interpretación con los dibujos reales de hoy (23/12):** `evals/eval_dibujos.py` (casos en `casos_dibujos.json`; las sesiones siguen fuera
de git): trazos de Pau de intención clara, deducida de lo dibujado y de sus ✓/✗ y repeticiones, no confirmada de palabra; 6 casos dudosos
no puntúan. Antes → ahora: en una cara 5/12 → 12/12, isométrica 7/17 → 14/17 (fallan `caja_3`, `caja_alambre`, `cilindro_3`: muy torcidos).
Es poca muestra (una persona, un día) y los ajustes se han hecho mirando estos mismos dibujos: falta medir con dibujos nuevos.
- Formas pequeñas «de 2, 3 o 9 tramos»: eran sobre todo óvalos rápidos (20–35 puntos) con la punta pasada; la cola no se recortaba.
  Ahora se recorta sobre el trazo remuestreado y un óvalo es un círculo (ejes ≥ 0,8) o una «Elipse» (curva cerrada, como la curva libre).
  La elipse no se ha probado todavía en SolidWorks real. Un lado combado ya no parte un rectángulo en pentágono, y si ordenar la forma la
  separa más de un 7 % del trazo, se deja como curva libre.
- Isométrica: óvalos a mano como círculos de una cara (cilindros, taladros) y recta + óvalo sin levantar el lápiz, por separado.
- Aristas ocultas (`sobre_ocultas`): cuentan como explicadas si el dibujo es en alambre (> 80 % de las ocultas dibujadas) o si con ellas ya
  no queda nada. Al aceptar (`todo_dibujado`), si cada trazo va a lo largo de una arista, aunque algo lejos, no se busca otra operación;
  esos trazos quedan «resueltos» (la tableta ya no los pinta) y vuelven al deshacer.
- Descartado: dar por explicada cualquier arista oculta suelta (246 → 237 de 288 sintéticos) y dar trazos por buenos de uno en uno (234).
- Sin empeorar: 97 tests; contornos 492 → 493 de 528 (con cuatro semillas, 1950 → 1962 de 2112); sintético y trazos iguales; lectura isométrica media
  0,099 → 0,086 s, la más lenta 0,35 → 0,36 s; contorno 2D, la más lenta de 17 a unos 35 ms.
- `eval_reales.py` (acepta en cuanto puede, a medio dibujar): 0/4 → 1/4. Con el dibujo entero, las cuatro cajas salen bien (antes 3).
- Sigue sin leerse: prismas de base poligonal, conos, tubos curvos, y saliente frente a cajera cuando solo se dibuja el círculo.
**Relevo (24/12):** todo lo del 23 está subido a la rama `claude/project-thread-p2by7p`; `main` de GitHub sigue sin ello. El programa de la
tableta en marcha (puerto 8765, arrancado el 23/12 a las 19:18) es anterior a la lectura nueva: hay que reiniciarlo con el mismo token, y
Pau todavía no ha contestado si se puede. La versión nueva abre bien una copia de sus datos (Pieza 1, 2 operaciones). La IP del PC cambia
con la Wi-Fi: mirarla antes de darle la dirección. Falta que Pau pruebe piezas, ensamblaje, formal o literal y la lectura nueva.
**Recuperar una hoja:** `scripts/importar_sesion.py sesiones/<sesión>.jsonl --datos datos` rehace la última hoja grabada.
**Siguiente (pedido por Pau):** tocar una operación ya hecha, en la pieza o en un árbol en la tableta, y cambiar con el lápiz su
medida, posición o croquis, modificando esa misma operación en SolidWorks (sin empezar). Después: acelerar SolidWorks.
**Para trabajar sin molestar a Pau:** el servidor lee `tableta/web` del disco en cada recarga, así que se desarrolla en un
clon aparte (otro puerto, `--sin-solidworks --sin-grabar --datos <otra carpeta>`). La tableta se recarga sola si cambia la web.
**No hace todavía:** caras no planas, revolución, patrones,
redondeos, dibujos reales, tornillería de Toolbox o BiblioteCadia, arandelas.
**Decisiones (Pau, 18/12):** OpenCASCADE como núcleo en la sombra; repositorio nuevo; isométrica con
rejilla como entrada inicial; verificador y búsqueda antes que entrenar modelos.
