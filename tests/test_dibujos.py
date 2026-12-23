"""Lo que enseñaron los dibujos reales del 23/12/2026, con trazos de juguete (los reales no van a git)."""
import unittest

import numpy as np

from codesign2.contornos import leer_contorno
from codesign2.programa import Circ, Rect
from codesign2.tableta import CAMARA, Sesion


def ovalo(a, b, giro=0.0, vuelta=1.12, n=24, centro=(0, 0), paso=0.0):
    """Un óvalo rápido: pocos puntos y la punta pasada; `paso` abre la espiral para que la cola no coincida."""
    t = np.linspace(0, 2 * np.pi * vuelta, n)
    r = 1 + paso * t / t[-1]
    x, y, g = a * r * np.cos(t), b * r * np.sin(t), np.radians(giro)
    return np.c_[x * np.cos(g) - y * np.sin(g), x * np.sin(g) + y * np.cos(g)] + centro


def caja(a, b, h, desvio=0.0):
    """Las doce aristas de una caja en la pantalla; `desvio` mm hacia fuera en las de abajo."""
    v = np.array([(x, y, z) for z in (0, h) for x, y in ((0, 0), (a, 0), (a, b), (0, b))], float)
    p = CAMARA.proyectar(v)
    p[:4] += (0, -desvio)
    return [np.linspace(p[i], p[j], 20) for i, j in ((4, 5), (5, 6), (6, 7), (7, 4), (0, 1), (1, 2), (0, 4), (1, 5), (2, 6), (2, 3), (3, 0), (3, 7))]


def leer_todo(trazos):
    s = Sesion()
    for k, t in enumerate(trazos):
        s.trazo(str(k), t)
    while (f := s.foto()) is not None:
        s.recibir_lectura(f, Sesion.leer(f))
        if not (s.candidatas and s.candidatas[0].fiable):
            break
        s.confirmar()
    return s


class Cara(unittest.TestCase):
    def test_circulo_pequeno_con_cola(self):
        p = leer_contorno([ovalo(3.6, 3.3, paso=0.12)])
        self.assertIsInstance(p, Circ)
        self.assertAlmostEqual(p.r, 3.6, delta=0.35)

    def test_ovalo_con_cola_es_elipse(self):
        for giro in (0, 35, 80):
            self.assertEqual(leer_contorno([ovalo(8, 5, giro, paso=0.1)]).nombre(), "Elipse", giro)

    def test_lado_combado_sigue_siendo_rectangulo(self):
        x = np.linspace(0, 1, 12)
        lados = [np.c_[12 * x, 1.2 * (1 - np.abs(2 * x - 1))], np.c_[np.full(12, 12.0), 12 * x], np.c_[12 - 12 * x, np.full(12, 12.0)], np.c_[np.zeros(12), 12 - 12 * x]]
        self.assertIsInstance(leer_contorno([np.vstack(lados)]), Rect)

    def test_una_casa_sigue_teniendo_cinco_lados(self):
        v = np.array([(0, 0), (20, 0), (20, 14), (10, 22), (0, 14), (0, 0)], float)
        p = leer_contorno([np.vstack([np.linspace(a, b, 15) for a, b in zip(v, v[1:])])])
        self.assertEqual(p.nombre(), "Pentágono")


class Isometrica(unittest.TestCase):
    def test_caja_en_alambre_es_una_operacion(self):
        s = leer_todo(caja(60, 40, 25))
        self.assertEqual(len(s.programa.operaciones), 1)
        self.assertIsNone(s.candidatas[0] if s.candidatas and s.candidatas[0].fiable else None)

    def test_cilindro_a_mano(self):
        izq, der = np.array([-7.0, 0]), np.array([7.0, 0])
        largo = np.array([0, -40.0])
        s = leer_todo([ovalo(7, 5, centro=(0, 0), paso=0.05), np.linspace(izq, izq + largo, 20),
                       np.linspace(der, der + largo, 20), ovalo(7, 5, centro=largo, paso=0.05)])
        self.assertEqual([type(o.perfil) for o in s.programa.operaciones], [Circ])

    def test_la_aceptacion_da_por_bueno_lo_torcido_y_deshacer_lo_devuelve(self):
        s = Sesion()
        for k, t in enumerate(caja(60, 40, 40, desvio=3.0)[:9]):
            s.trazo(str(k), t)
        f = s.foto()
        s.recibir_lectura(f, Sesion.leer(f))
        s.confirmar()
        self.assertIsNone(s.foto())
        s.trazo("nuevo", ovalo(5, 5, centro=(40, 20)))       # lo que se dibuje después sí se lee
        self.assertEqual(len(s.foto().trazos), 1)
        s.deshacer_operacion()
        self.assertEqual(len(s.foto().trazos), 10)


if __name__ == "__main__":
    unittest.main()
