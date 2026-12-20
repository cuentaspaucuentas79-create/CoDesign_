"""codesign2: del boceto a mano alzada al árbol de operaciones, verificado por geometría."""
from .programa import SUELO, Cara, Circ, Extrusion, Programa, Rect
from .vista import Camara
from .verificador import evaluar, Evaluacion
from .busqueda import siguiente_operacion, leer_pieza
from .conjunto import Conjunto, Pieza, leer_siguiente

__all__ = ["SUELO", "Cara", "Circ", "Extrusion", "Programa", "Rect", "Camara",
           "evaluar", "Evaluacion", "siguiente_operacion", "leer_pieza", "Conjunto", "Pieza", "leer_siguiente"]
