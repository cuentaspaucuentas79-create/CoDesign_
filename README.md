# CoDesign 2

Del boceto a mano alzada al ensamblaje CAD con árbol de operaciones.

El dibujante dibuja en isométrica sobre una rejilla. En cada pausa, los trazos que la pieza
confirmada aún no explica se leen como **la siguiente operación** (saliente, cajera, taladro)
sobre una cara visible. Un núcleo geométrico propio (OpenCASCADE, vía build123d) compila cada
hipótesis, proyecta sus aristas con la cámara de la tableta y mide cuántos trazos explica.
Solo la mejor lectura fiable se propone; SolidWorks recibe únicamente lo confirmado.

Es la idea de Free2CAD (Li et al., SIGGRAPH 2022) llevada a la lectura incremental mientras se
dibuja, sin aprendizaje todavía: el modelo entrenado llegará después para ordenar hipótesis.

## Estructura

| Módulo | Qué hace |
| --- | --- |
| `programa.py` | Programa de diseño: operaciones legibles (extrusión ± de un perfil sobre una cara identificada por geometría). Compila a un sólido de OpenCASCADE |
| `vista.py` | Cámara ortográfica (isométrica por defecto): proyectar, retroproyectar sobre un plano, aristas visibles con eliminación de líneas ocultas |
| `verificador.py` | Trazos explicados, aristas sin trazo, Chamfer y la regla de la mitad de Free2CAD |
| `busqueda.py` | Hipótesis de la siguiente operación (cara × perfil × suma/resta × altura), filtro 2D barato y verificación con el núcleo |
| `conjunto.py` | Varias piezas en el mismo espacio; uniones leídas de la geometría (atornillada con tornillo ISO, eje, apoyo), interferencias y lista de materiales |
| `solidworks.py` | Plan del árbol de SolidWorks: un croquis en un plano base desplazado hasta la cara y una extrusión o corte por operación (sin SolidWorks) |
| `solidworks_com.py` | Ejecuta ese plan en un SolidWorks abierto por COM (Windows, pywin32) |
| `sintetico.py` | Dibujos sintéticos etiquetados por operación a partir de un programa |

## Uso

```bash
python -m venv .venv && . .venv/bin/activate   # en Windows: .venv\Scripts\activate
pip install -e ".[dev]"
python -m pytest
python evals/eval_sintetico.py 10 4             # piezas aleatorias de 1 a 4 operaciones
```

## Probar en SolidWorks (Windows)

```bash
pip install -e . pywin32
python scripts/probar_solidworks.py   # con SolidWorks abierto y sin el panel del MCP
```

Crea una pieza nueva sin guardar y compara su volumen con el del núcleo.

## Reglas del repositorio

- Los datos del usuario (`sesiones/`, `datos/`, `*.jsonl`) nunca entran en git.
- Finales de línea LF en todo (`.gitattributes`).
- Cada commit dice qué hace, cómo se comprobó y qué no hace.
