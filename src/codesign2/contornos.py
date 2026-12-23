"""Leer cualquier contorno cerrado dibujado a mano sobre una cara: rectas, arcos y, si no encaja, curva libre.

1. Los trazos del contorno se encadenan por sus puntas en una sola línea cerrada.
2. Se parte en tramos por programación dinámica: cada tramo es la recta o el arco que mejor lo explica y cada
   tramo de más cuesta, así que el temblor no inventa lados. Una sucesión de arcos sin esquinas es curva libre.
3. Se ordena la geometría como la dejaría un delineante: rectas casi a escuadra, a escuadra; polígonos casi
   regulares, regulares; ranuras y esquinas redondeadas, con arcos tangentes.
Todo en coordenadas (u, v) de la cara, en mm. Sin aprendizaje: se puede explicar y probar.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .programa import Circ, Contorno, Perfil, Rect
from .verificador import distancias, remuestrear

N = 96                    # puntos en los que se muestrea el contorno
SIGMA = 0.013             # temblor esperado, relativo al tamaño del dibujo
PESO = 130.0              # observaciones independientes en un contorno (el temblor está correlacionado)
C_RECTA, C_ARCO = 3.0, 4.6
GIRO_ARCO = 55.0          # un arco más tendido que esto se toma por una recta torcida
GANCHO, GANCHO_A = 0.06, 0.055   # tramos más cortos que esto (parte del contorno): la mano al doblar la esquina
TOL_R, CORTO = 0.05, 0.07  # al unir tramos en un solo arco: desviación relativa al radio y recta que puede absorber
QUIEBRO = 32.0            # grados: un lado de rectángulo más quebrado que esto son dos lados
CIERRE = 0.18             # hueco máximo entre puntas, relativo al tamaño
COLA = 0.3                # parte del trazo, en cada punta, donde se busca el cruce con la otra
ELIPSE, OVALO = 0.03, 0.35   # un óvalo: desviación máxima a su elipse (relativa al tamaño) y proporción mínima
REDONDO = 0.8             # un óvalo con los ejes más parecidos que esto quería ser un círculo
LEJOS = 0.07              # la forma ordenada no puede separarse del trazo más que esto (relativo al tamaño)
CIRCULO = 0.075           # desviación media cuadrática de un círculo de mano, relativa al radio


# ---------------------------------------------------------------- 1. una sola línea cerrada
def _largo(p) -> float:
    return float(np.linalg.norm(np.diff(p, axis=0), axis=1).sum())


def _muestrear(p, n: int, cerrado: bool = True) -> np.ndarray:
    """n puntos a igual distancia. Cerrado: sin repetir el primero."""
    p = np.asarray(p, float)
    if cerrado:
        p = np.vstack([p, p[:1]])
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
    si = np.linspace(0, s[-1], n + 1)[:-1] if cerrado else np.linspace(0, s[-1], n)
    return np.c_[np.interp(si, s, p[:, 0]), np.interp(si, s, p[:, 1])]


def _recortar_solape(p: np.ndarray, tam: float) -> np.ndarray:
    """Un trazo que se pasa del punto de partida: se quitan las colas, a partir de donde vuelve a él.

    Se mide sobre el trazo remuestreado: un óvalo rápido y pequeño llega con 20 o 30 puntos, y mirando solo los
    puntos que manda la tableta la cola se quedaba dentro del contorno (y salía de 2, 3 o 9 tramos)."""
    n = 160
    q = _muestrear(p, n, cerrado=False)
    k = int(COLA * n)
    d = np.linalg.norm(q[-k:, None] - q[None, :k], axis=2)
    cerca = np.argwhere(d < max(0.02 * tam, d.min() * 1.05))
    i, j = min(cerca, key=lambda c: (k - 1 - c[0]) + c[1])      # poco recorte en las dos puntas
    if d[i, j] > CIERRE * tam:
        return p
    return q[j: n - k + i + 1]


def cerrar(trazos: list[np.ndarray], limites=None, cierre: float = CIERRE) -> np.ndarray | None:
    """Los trazos encadenados por sus puntas en una línea cerrada; None si queda abierta. Las puntas pueden
    apoyarse en un borde de la cara: entonces ese borde cierra el contorno."""
    resto = [np.asarray(t, float) for t in trazos if len(t) >= 2]
    if not resto:
        return None
    tam = float(np.ptp(np.vstack(resto), axis=0).max())
    resto = [t for t in resto if _largo(t) > 0.04 * tam] or resto
    resto.sort(key=_largo, reverse=True)
    cadena = resto.pop(0)
    if resto:
        while resto:
            op = []
            for i, t in enumerate(resto):
                for rev in (False, True):
                    q = t[::-1] if rev else t
                    op.append((float(np.linalg.norm(cadena[-1] - q[0])), i, rev, "fin"))
                    op.append((float(np.linalg.norm(cadena[0] - q[-1])), i, rev, "ini"))
            d, i, rev, donde = min(op, key=lambda x: x[0])
            if d > CIERRE * tam:
                return None
            q = resto.pop(i)
            q = q[::-1] if rev else q
            cadena = np.vstack([cadena, q]) if donde == "fin" else np.vstack([q, cadena])
    else:
        cadena = _recortar_solape(cadena, tam)
    hueco = float(np.linalg.norm(cadena[0] - cadena[-1]))
    if hueco > CIERRE * tam:
        if limites is None:
            return cadena if hueco <= cierre * tam else None
        u0, u1, v0, v1 = limites
        a, b, tol = cadena[0], cadena[-1], max(1.5, 0.12 * tam)
        for eje, x in ((0, u0), (0, u1), (1, v0), (1, v1)):
            if abs(a[eje] - x) < tol and abs(b[eje] - x) < tol:
                pa, pb = a.copy(), b.copy()
                pa[eje] = pb[eje] = x
                return np.vstack([cadena, pb, pa])
        return cadena if hueco <= cierre * tam else None
    return cadena


# ---------------------------------------------------------------- 2. rectas y arcos
@dataclass
class Tramo:
    tipo: str                 # "L" o "A"
    i: int                    # primer y último punto (j puede pasar de N: el contorno es cerrado)
    j: int


def _costes(p: np.ndarray, tam: float) -> tuple[np.ndarray, np.ndarray]:
    """Coste de explicar los puntos i..j (j > i) con una recta o con un arco, para todos los pares."""
    n = len(p)
    q = p - p.mean(0)
    x, y = q.T
    z = x * x + y * y
    cols = np.c_[np.ones(n), x, y, x * x, x * y, y * y, x * z, y * z, z, z * z]
    ac = np.vstack([np.zeros(10), np.cumsum(cols, axis=0)])
    i, j = np.triu_indices(n, 3)
    m = ac[j + 1] - ac[i]
    c, sx, sy, sxx, sxy, syy, sxz, syz, sz, szz = m.T
    a, b, d = sxx - sx * sx / c, sxy - sx * sy / c, syy - sy * sy / c
    recta = np.maximum(0, (a + d) / 2 - np.sqrt(((a - d) / 2) ** 2 + b * b))
    A = np.stack([np.stack([sxx, sxy, sx], 1), np.stack([sxy, syy, sy], 1), np.stack([sx, sy, c], 1)], 1)
    rhs = np.stack([sxz, syz, sz], 1)
    s = np.linalg.solve(A + 1e-9 * np.eye(3), rhs[..., None])[..., 0]
    r2 = s[:, 2] + (s[:, 0] ** 2 + s[:, 1] ** 2) / 4
    alg = np.maximum(0, szz - (s * rhs).sum(1))
    arco = alg / np.maximum(4 * r2, 1e-9)
    paso = float(np.linalg.norm(np.diff(p, axis=0), axis=1).mean())
    giro = (j - i) * paso / np.sqrt(np.maximum(r2, 1e-9))
    malo = (r2 <= 0) | (giro < np.radians(GIRO_ARCO)) | (giro > np.radians(345)) | (r2 > (3 * tam) ** 2) | (j - i < 5)
    escala = PESO / n / (SIGMA * tam) ** 2
    cr, ca = np.full((n, n), np.inf), np.full((n, n), np.inf)
    cr[i, j] = recta * escala + C_RECTA
    ca[i, j] = np.where(malo, np.inf, arco * escala + C_ARCO)
    return cr, ca


def _partir(p: np.ndarray, tam: float) -> list[Tramo]:
    n = len(p)
    q = np.vstack([p, p[:1]])                         # abierto por el primer punto
    cr, ca = _costes(q, tam)
    mejor, de = np.full(n + 1, np.inf), [None] * (n + 1)
    mejor[0] = 0
    c = np.minimum(cr, ca)
    for j in range(3, n + 1):
        t = mejor[:j] + c[:j, j]
        i = int(np.argmin(t))
        mejor[j], de[j] = t[i], i
    tramos, j = [], n
    while j:
        i = de[j]
        tramos.append(Tramo("L" if cr[i, j] <= ca[i, j] else "A", i, j))
        j = i
    return tramos[::-1]


def _segmentar(p: np.ndarray, tam: float) -> tuple[np.ndarray, list[Tramo]]:
    """Dos pasadas: la primera empieza en la esquina más marcada; la segunda, en un corte de la primera, para
    que el punto de partida no parta un arco. Devuelve los puntos girados y los tramos."""
    k = 5
    v1, v2 = p - np.roll(p, k, 0), np.roll(p, -k, 0) - p
    giro = np.abs(np.arctan2(v1[:, 0] * v2[:, 1] - v1[:, 1] * v2[:, 0], (v1 * v2).sum(1)))
    p = np.roll(p, -int(np.argmax(giro)), 0)
    tr = _partir(p, tam)
    if len(tr) > 1:
        p = np.roll(p, -tr[len(tr) // 2].i, 0)
        tr = _partir(p, tam)
    return p, tr


def _pts(p: np.ndarray, t: Tramo) -> np.ndarray:
    return p[np.arange(t.i, t.j + 1) % len(p)]


def _recta(q: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(centro, dirección) sin las puntas, que es donde la mano redondea la esquina."""
    k = len(q) // 8
    q = q[k: len(q) - k] if k else q
    c = q.mean(0)
    d = np.linalg.svd(q - c, full_matrices=False)[2][0]
    return c, d if d @ (q[-1] - q[0]) >= 0 else -d


def _circulo(q: np.ndarray) -> tuple[np.ndarray, float, float]:
    A = np.c_[2 * q, np.ones(len(q))]
    s = np.linalg.lstsq(A, (q ** 2).sum(1), rcond=None)[0]
    r = float(np.sqrt(max(s[2] + s[0] ** 2 + s[1] ** 2, 1e-9)))
    return s[:2], r, float(np.sqrt(((np.linalg.norm(q - s[:2], axis=1) - r) ** 2).mean()))


def _elipse(p: np.ndarray) -> tuple[np.ndarray, np.ndarray, float] | None:
    """La elipse de un contorno cerrado: (centro, semiejes como filas de una matriz, desviación media cuadrática).
    Sale de los momentos del área encerrada, que el temblor casi no mueve."""
    x, y = (p - p.mean(0)).T
    x1, y1 = np.roll(x, -1), np.roll(y, -1)
    w = x * y1 - x1 * y
    area = w.sum() / 2
    if abs(area) < 1e-9:
        return None
    cx, cy = ((x + x1) * w).sum() / (6 * area), ((y + y1) * w).sum() / (6 * area)
    sxx = ((x * x + x * x1 + x1 * x1) * w).sum() / (12 * area) - cx * cx
    syy = ((y * y + y * y1 + y1 * y1) * w).sum() / (12 * area) - cy * cy
    sxy = ((x * y1 + 2 * x * y + 2 * x1 * y1 + x1 * y) * w).sum() / (24 * area) - cx * cy
    val, vec = np.linalg.eigh([[sxx, sxy], [sxy, syy]])
    if val[0] <= 0:
        return None
    semi = 2 * np.sqrt(val)                           # menor, mayor
    q = (np.c_[x, y] - (cx, cy)) @ vec
    rel = np.linalg.norm(q / semi, axis=1)
    e = float(np.sqrt(((np.linalg.norm(q, axis=1) * (1 - 1 / np.maximum(rel, 1e-9))) ** 2).mean()))
    return p.mean(0) + (cx, cy), (vec * semi).T, e


def _ovalo(p: np.ndarray, tam: float) -> Circ | Contorno | None:
    """Un óvalo a mano es una elipse limpia (o un círculo, si es casi redondo), no una curva libre ni una suma
    de arcos."""
    el = _elipse(p)
    if el is None or el[2] > ELIPSE * tam:
        return None
    c, (menor, mayor), _ = el
    if np.linalg.norm(menor) < OVALO * np.linalg.norm(mayor):
        return None                                    # tan alargado es una ranura o una lenteja
    a, b = np.linalg.norm(mayor), np.linalg.norm(menor)
    if b > REDONDO * a:
        return Circ(float(c[0]), float(c[1]), float(np.sqrt(a * b)))
    if min(abs(mayor)) < np.sin(np.radians(8)) * np.linalg.norm(mayor):        # casi derecha: derecha
        k = int(np.argmax(abs(mayor)))
        mayor, menor = np.eye(2)[k] * np.linalg.norm(mayor), np.eye(2)[1 - k] * np.linalg.norm(menor)
    t = np.arange(20) * 2 * np.pi / 20
    q = c + np.outer(np.cos(t), mayor) + np.outer(np.sin(t), menor)
    return Contorno((("S", *map(_t, q), _t(q[0])),))


def _casi_rectangulo(p: np.ndarray, tr: list[Tramo]) -> list[Tramo]:
    """Cinco rectas, dos de ellas casi seguidas, que sin ese quiebro son un rectángulo: era un lado combado."""
    if len(tr) != 5 or any(t.tipo != "L" for t in tr):
        return tr
    d = [_recta(_pts(p, t))[1] for t in tr]
    k = min(range(5), key=lambda k: _angulo(d[k - 1], d[k]))
    if _angulo(d[k - 1], d[k]) > QUIEBRO:
        return tr
    giro = tr[k:] + [Tramo("L", t.i + len(p), t.j + len(p)) for t in tr[:k]]    # el quiebro, entre el último y el primero
    giro = [Tramo("L", giro[-1].i - len(p), giro[0].j), *giro[1:-1]]
    r = [_recta(_pts(p, t))[1] for t in giro]
    return giro if all(abs(_angulo(r[k - 1], r[k]) - 90) < 14 for k in range(4)) else tr


def _curva_libre(p: np.ndarray, n: int) -> Contorno:
    q = _suavizar(p)[(np.arange(n) * N / n).astype(int)]
    return Contorno((("S", *map(_t, q), _t(q[0])),))


def _simplificar(p: np.ndarray, tr: list[Tramo]) -> list[Tramo]:
    """Quita lo que solo es mano: un lado partido en dos rectas casi alineadas y los ganchos de las esquinas."""
    tr = [Tramo(t.tipo, t.i, t.j) for t in tr]
    while len(tr) > 2:
        n = len(tr)
        gancho = next((k for k in range(n) if tr[k].j - tr[k].i < (GANCHO if tr[k].tipo == "L" else GANCHO_A) * len(p)), None)
        if gancho is not None:                        # su trozo se reparte entre los vecinos
            t, a, b = tr[gancho], tr[gancho - 1], tr[(gancho + 1) % n]
            medio = (t.i + t.j) // 2
            a.j = medio + (len(p) if gancho == 0 else 0)
            b.i = medio - (len(p) if gancho == n - 1 else 0)
            del tr[gancho]
            continue
        junta = next((k for k in range(n) if tr[k].tipo == tr[k - 1].tipo == "L"
                      and _angulo(_recta(_pts(p, tr[k - 1]))[1], _recta(_pts(p, tr[k]))[1]) < 20
                      or _un_arco(p, tr[k - 1], tr[k])), None)
        if junta is not None and "A" in (tr[junta].tipo, tr[junta - 1].tipo):
            tr[junta].tipo = tr[junta - 1].tipo = "A"
        if junta is None:
            break
        a, b = tr[junta - 1], tr[junta]
        if junta == 0:
            b.i = a.i - len(p)
            del tr[-1]
        else:
            a.j = b.j
            del tr[junta]
    return tr


def _un_arco(p: np.ndarray, a: Tramo, b: Tramo) -> bool:
    """¿Son los dos tramos (alguno, arco) un solo arco que el temblor ha partido?"""
    if a.tipo == b.tipo == "L" or (a.j - a.i) + (b.j - b.i) > 0.75 * len(p):
        return False
    q = _pts(p, Tramo("A", b.i - (a.j - a.i), b.j))
    _, r, e = _circulo(q)
    tam = float(np.ptp(p, axis=0).max())
    corto = min((t.j - t.i for t in (a, b) if t.tipo == "L"), default=0)
    return e < min(0.014 * tam, TOL_R * r) and r < 1.5 * tam and corto < CORTO * len(p) \
        and _angulo(_tangentes(_pts(p, a), a.tipo)[1], _tangentes(_pts(p, b), b.tipo)[0]) < 45


def _paso(p) -> float:
    return _largo(np.vstack([p, p[:1]])) / len(p)


def _tangentes(q: np.ndarray, tipo: str) -> tuple[np.ndarray, np.ndarray]:
    if tipo == "L":
        d = _recta(q)[1]
        return d, d
    c = _circulo(q)[0]
    salida = []
    for a, b in ((q[0], q[min(4, len(q) - 1)]), (q[-1], q[-min(5, len(q))])):
        r = a - c
        t = np.array([-r[1], r[0]]) / (np.linalg.norm(r) or 1)
        salida.append(t if t @ (b - a) >= 0 else -t)
    return salida[0], -salida[1]


def _angulo(a, b) -> float:
    return float(np.degrees(np.arccos(np.clip(a @ b / ((np.linalg.norm(a) * np.linalg.norm(b)) or 1), -1, 1))))


# ---------------------------------------------------------------- 3. geometría limpia
def _cruce(a, b) -> np.ndarray | None:
    (c1, d1), (c2, d2) = a, b
    den = d1[0] * d2[1] - d1[1] * d2[0]
    if abs(den) < np.sin(np.radians(12)):
        return None
    w = c2 - c1
    return c1 + (w[0] * d2[1] - w[1] * d2[0]) / den * d1


def _escuadrar(rectas: list, pesos: list[float]) -> list:
    """Direcciones: la recta más larga manda (a 0° o 90° si le falta poco); las demás, a múltiplos de 45° de ella
    si les falta poco, y también a la horizontal o la vertical."""
    ang = [np.degrees(np.arctan2(d[1], d[0])) for _, d in rectas]
    def iman(a, base, paso, tol):
        k = round((a - base) / paso) * paso + base
        return k if abs(a - k) <= tol else None
    jefe = int(np.argmax(pesos))
    base = iman(ang[jefe], 0, 90, 6.0)
    base = ang[jefe] if base is None else base
    salida = []
    for k, (c, _) in enumerate(rectas):
        a = base if k == jefe else next((x for x in (iman(ang[k], base, 90, 9.0), iman(ang[k], 0, 90, 5.0),
                                                     iman(ang[k], base, 45, 4.0)) if x is not None), ang[k])
        salida.append((c, np.array([np.cos(np.radians(a)), np.sin(np.radians(a))])))
    return salida


def _regular(v: np.ndarray) -> np.ndarray | None:
    """Un polígono casi regular (3 lados o más; 4 = cuadrado girado), regular del todo."""
    n = len(v)
    lados = np.linalg.norm(np.roll(v, -1, 0) - v, axis=1)
    d = np.roll(v, -1, 0) - v
    giros = np.array([_angulo(d[k], d[(k + 1) % n]) for k in range(n)])
    if lados.std() / lados.mean() > 0.11 or np.abs(giros - 360 / n).max() > (12 if n < 5 else 14):
        return None
    c = v.mean(0)
    w = v - c
    r = np.linalg.norm(w, axis=1).mean()
    a = np.unwrap(np.arctan2(w[:, 1], w[:, 0]))
    s = np.sign(a[-1] - a[0])
    fase = np.degrees((a - s * np.arange(n) * 2 * np.pi / n).mean())
    paso = 90 / n if n % 2 else 180 / n              # con un lado o un vértice sobre los ejes
    k = round((fase - 90) / paso) * paso + 90
    fase = k if abs(fase - k) <= 5 else fase
    t = np.radians(fase) + s * np.arange(n) * 2 * np.pi / n
    return c + r * np.c_[np.cos(t), np.sin(t)]


def _t(p) -> tuple[float, float]:
    return float(round(p[0], 4)), float(round(p[1], 4))


def _ranura(rs: list, qs: list[np.ndarray]) -> tuple | None:
    """Dos rectas paralelas unidas por dos semicírculos: tangentes y del mismo radio."""
    (c1, d1), (c2, d2) = rs
    if _angulo(d1, -d2) > 12:
        return None
    d = d1 - d2
    d /= np.linalg.norm(d)
    if min(abs(d)) < np.sin(np.radians(5)):          # casi horizontal o vertical
        d = np.round(d)
    n = np.array([-d[1], d[0]])
    h = float((c2 - c1) @ n)                          # ancho con signo
    r, medio = abs(h) / 2, (c1 + c2) / 2
    s1, s2 = (float(((q - medio) @ d)[np.argmax(np.abs((q - medio) @ d))]) for q in qs)     # las puntas de cada arco
    a, b = max(s1, s2) - r, min(s1, s2) + r           # centros
    if a - b < 0.1 * r:
        return None
    m = n * h / 2
    A, B, C, D = medio + b * d - m, medio + a * d - m, medio + a * d + m, medio + b * d + m
    return (("L", _t(A), _t(B)), ("A", _t(B), _t(medio + (a + r) * d), _t(C)),
            ("L", _t(C), _t(D)), ("A", _t(D), _t(medio + (b - r) * d), _t(A)))


def _suavizar(p: np.ndarray, k: int = 3) -> np.ndarray:
    w = np.exp(-0.5 * (np.arange(-k, k + 1) / (k / 2)) ** 2)
    w /= w.sum()
    return sum(wi * np.roll(p, s, 0) for wi, s in zip(w, range(-k, k + 1)))


def leer_contorno(trazos: list[np.ndarray], limites=None, origen=(0.0, 0.0), redondeo: float = 0.5,
                  iman: float = 1.5) -> Perfil | None:
    """El perfil que dibujan estos trazos: Rect y Circ si lo son; si no, un Contorno. None si no está cerrado.
    `origen`: coordenadas en la pieza del (0, 0) de la cara, para redondear las rectas a escuadra."""
    p = cerrar(trazos, limites)
    if p is None or _largo(p) < 4:
        return None
    p = _muestrear(p, N)
    tam = float(np.ptp(p, axis=0).max())
    x, y = p.T
    if abs(x @ np.roll(y, -1) - y @ np.roll(x, -1)) / 2 < 0.03 * tam * tam:      # una raya, no un área
        return None
    p, tr = _segmentar(p, tam)
    tr = _casi_rectangulo(p, _simplificar(p, tr))
    c, r, e = _circulo(p)
    curvas = sum(t.tipo == "A" for t in tr)
    caja = np.ptp(p, axis=0)
    redondo = caja.min() / caja.max() > 0.86 and e < CIRCULO * r
    largo_recto = sum(t.j - t.i for t in tr if t.tipo == "L") / N
    if redondo and (curvas == len(tr) or (e < 0.6 * CIRCULO * r and largo_recto < 0.35)):
        return Circ(float(c[0]), float(c[1]), r)
    if curvas and largo_recto < 0.5 and (oval := _ovalo(p, tam)):
        return oval

    # arcos seguidos sin esquina entre ellos = curva libre
    suave = [_angulo(_tangentes(_pts(p, tr[k - 1]), tr[k - 1].tipo)[1], _tangentes(_pts(p, tr[k]), tr[k].tipo)[0]) < 38
             for k in range(len(tr))]                 # suave[k]: unión del tramo k-1 con el k
    libre = [False] * len(tr)
    for k in range(len(tr)):
        if suave[k] and tr[k].tipo == tr[k - 1].tipo == "A" and len(tr) > 1:
            libre[k] = libre[k - 1] = True
    for _ in range(2):                                # y una recta corta entre curvas libres, también
        for k in range(len(tr)):
            s = (k + 1) % len(tr)
            if not libre[k] and suave[k] and suave[s] and (libre[k - 1] or libre[s]) and tr[k].j - tr[k].i < 0.25 * N:
                libre[k] = True
    if all(libre) and all(suave) or len(tr) > 14:
        return _curva_libre(p, 20)

    rectas = {k: _recta(_pts(p, t)) for k, t in enumerate(tr) if t.tipo == "L"}
    if len(tr) == 4 and curvas == 2 and tr[0].tipo != tr[1].tipo and tr[1].tipo != tr[2].tipo and not any(libre):
        ks = sorted(rectas)
        ran = _ranura([rectas[k] for k in ks], [_pts(p, tr[(k + 1) % 4]) for k in ks])
        if ran:
            return Contorno(ran)
    if rectas:
        orden = sorted(rectas)
        ajustadas = _escuadrar([rectas[k] for k in orden], [tr[k].j - tr[k].i for k in orden])
        for k, (c0, d) in zip(orden, ajustadas):      # las rectas a escuadra, a medida redonda y al borde de la cara
            for eje in (0, 1):
                if abs(d[eje]) < 1e-9:
                    v = c0[eje]
                    borde = None if limites is None else min(limites[2 * eje: 2 * eje + 2], key=lambda b: abs(b - v))
                    c0 = c0.copy()
                    c0[eje] = borde if borde is not None and abs(borde - v) <= iman and tam > 4 * iman \
                        else round((v + origen[eje]) / redondeo) * redondeo - origen[eje]
            rectas[k] = (c0, d)

    # vértices: cruce de rectas; con un arco, el punto de unión sobre la recta
    n, vert, quitar = len(tr), [None] * len(tr), set()        # vert[k]: unión del tramo k-1 con el k
    redondeos: dict[int, tuple] = {}
    for k in range(n):
        if tr[k].tipo == "A" and n > 2 and not libre[k] and (k - 1) % n in rectas and (k + 1) % n in rectas and (k - 1) % n != (k + 1) % n:
            a, b = rectas[(k - 1) % n], rectas[(k + 1) % n]
            x_ = _cruce(a, b)
            if x_ is None or not (suave[k] and suave[(k + 1) % n]):
                continue
            q = _pts(p, tr[k])
            mitad = np.radians(180 - _angulo(a[1], b[1])) / 2                     # medio ángulo interior
            rr = float(np.linalg.norm(q - x_, axis=1).min()) / (1 / np.sin(mitad) - 1)
            corte = rr / np.tan(mitad)
            hacia = b[1] - a[1]
            if (q.mean(0) - x_) @ hacia <= 0:         # el arco no redondea esa esquina: se queda como arco
                continue
            if rr < 0.05 * tam:
                quitar.add(k)                          # esquina hecha sin cuidado: viva
                vert[k] = vert[(k + 1) % n] = x_
            else:
                rr_ = max(redondeo, round(rr / redondeo) * redondeo)
                corte *= rr_ / rr
                redondeos[k] = (x_ - corte * a[1], x_ + hacia / np.linalg.norm(hacia) * (rr_ / np.sin(mitad) - rr_), x_ + corte * b[1])
                vert[k], vert[(k + 1) % n] = redondeos[k][0], redondeos[k][2]
    for k in range(n):
        if vert[k] is not None:
            continue
        a, b, q = rectas.get((k - 1) % n), rectas.get(k), p[tr[k].i % N]
        if a and b:
            x_ = _cruce(a, b)
            vert[k] = x_ if x_ is not None and np.linalg.norm(x_ - q) < 0.25 * tam else q
        elif a or b:
            c0, d = a or b
            vert[k] = c0 + ((q - c0) @ d) * d
        else:
            vert[k] = q
    if curvas == 0 or len(quitar) == curvas:
        v = np.array([vert[k] for k in range(n) if k not in quitar])
        if len(v) == 4:
            d = np.roll(v, -1, 0) - v
            if all(min(abs(w)) < 1e-6 * tam for w in d):
                (u0, v0), (u1, v1) = v.min(0), v.max(0)
                return Rect(float((u0 + u1) / 2), float((v0 + v1) / 2), float(u1 - u0), float(v1 - v0))
        if len(v) < 3:
            return None
        reg = _regular(v)
        v = v if reg is None else reg
        return Contorno(tuple(("L", _t(v[k]), _t(v[(k + 1) % len(v)])) for k in range(len(v))))
    tramos, k = [], 0
    ini = next((k for k in range(n) if not libre[k] or not libre[k - 1]), 0)        # no empezar a media curva libre
    while k < n:
        m = (ini + k) % n
        if m in quitar:
            k += 1
            continue
        if libre[m]:
            fin = k
            while fin + 1 < n and libre[(ini + fin + 1) % n] and suave[(ini + fin + 1) % n]:
                fin += 1
            i0, i1 = tr[m].i, tr[(ini + fin) % n].j
            i1 += N if i1 <= i0 else 0
            s = _suavizar(p)
            cuantos = max(3, round((i1 - i0) / N * 20))
            dentro = [s[int(round(i)) % N] for i in np.linspace(i0, i1, cuantos + 1)[1:-1]]
            tramos.append(("S", _t(vert[m]), *map(_t, dentro), _t(vert[(ini + fin + 1) % n])))
            k = fin + 1
            continue
        a, b = vert[m], vert[(m + 1) % n]
        if tr[m].tipo == "L":
            tramos.append(("L", _t(a), _t(b)))
        elif m in redondeos:
            tramos.append(("A", *map(_t, redondeos[m])))
        else:
            q = _pts(p, tr[m])
            tramos.append(("A", _t(a), _t(q[len(q) // 2]), _t(b)))
        k += 1
    tramos = [t for t in tramos if np.linalg.norm(np.subtract(t[1], t[-1])) > 1e-3 or t[0] == "S"]
    if len(tramos) < 2:
        return None
    forma = Contorno(tuple(tramos))
    if distancias(p, remuestrear(forma.contorno(), 0.01 * tam)).max() > LEJOS * tam:
        return _curva_libre(p, 32)                    # ordenarlo lo ha cambiado: mejor lo que se dibujó
    return forma
