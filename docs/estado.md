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
**Pendiente (20/12, noche):** el iPad no conectó con el servidor por la Wi-Fi. El servidor escucha en 0.0.0.0:8765 y
no hay reglas que lo bloqueen, pero la regla de Python va por programa (Python de la Store). Mañana: abrir el puerto
8765 como administrador (`New-NetFirewallRule -DisplayName "codesign tableta 8765" -Direction Inbound -Protocol TCP
-LocalPort 8765 -Action Allow -Profile Any`) o, si es aislamiento del router, usar la zona con cobertura del PC
(URL `http://192.168.137.1:8765/?k=…`).
**Siguiente:** prueba real de Pau en el iPad; leer las aristas ocultas (que no pidan otra operación); acelerar
SolidWorks (menos llamadas COM); recortar los pasos lentos de la lectura.
**No hace todavía:** caras no planas, revolución, patrones,
redondeos, dibujos reales, tornillería de Toolbox o BiblioteCadia, arandelas.
**Decisiones (Pau, 18/12):** OpenCASCADE como núcleo en la sombra; repositorio nuevo; isométrica con
rejilla como entrada inicial; verificador y búsqueda antes que entrenar modelos.
