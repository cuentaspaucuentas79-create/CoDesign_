"""Eval de los dibujos reales de Pau del 23/12/2026: modo 2D sobre una cara y piezas en isométrica.

    python evals/eval_dibujos.py [--sesiones sesiones] [-v]

Cada caso (`casos_dibujos.json`) son unos trazos de una sesión grabada y lo que tenía que salir. En isométrica se da
el dibujo entero de una vez en una hoja nueva y se acepta cada lectura fiable: tiene que salir justo la secuencia
esperada, sin operaciones de más. Solo puntúan los casos de intención clara. Salida resumida: aciertos, ids de los
fallos y la lectura más lenta.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

from codesign2.contornos import leer_contorno
from codesign2.croquis import leer_perfil
from codesign2.programa import Circ, Contorno, Rect
from codesign2.tableta import Sesion

RAIZ = Path(__file__).resolve().parents[1]


def cargar(ruta: Path) -> tuple[dict, dict]:
    """Trazos por id (los cuatro últimos caracteres) y, en los de una cara, la caja de esa cara."""
    trazos, cajas, caja = {}, {}, None
    for linea in open(ruta, encoding="utf8"):
        m = json.loads(linea)
        if m["t"] == "croquis":
            caja = m.get("caja") if m["abierto"] else None
        elif m["t"] == "stroke":
            i = m["id"][-4:]
            trazos[i], cajas[i] = np.array([p[:2] for p in m["points"]], float), caja
    return trazos, cajas


def leer_en_cara(trazos, caja) -> str:
    lim = (caja[0], caja[2], caja[1], caja[3])
    p = leer_contorno(trazos, lim)
    p = p if p is not None else leer_perfil(trazos, lim)
    if p is None:
        return "nada"
    if isinstance(p, Circ) or isinstance(p, Contorno) and p.nombre() == "Elipse":
        return "redondo"
    return "rectangulo" if isinstance(p, Rect) or p.nombre() == "Rectángulo" else p.nombre()


def leer_en_iso(trazos) -> tuple[list[str], float]:
    s, peor = Sesion(), 0.0
    for k, t in enumerate(trazos):
        s.trazo(str(k), t)
    while len(s.programa.operaciones) < 6:
        f = s.foto()
        if f is None:
            break
        t0 = time.perf_counter()
        s.recibir_lectura(f, Sesion.leer(f))
        peor = max(peor, time.perf_counter() - t0)
        if not (s.candidatas and s.candidatas[0].fiable):
            break
        s.confirmar()
    return [f"{'saliente' if o.modo == 'suma' else 'corte'} {type(o.perfil).__name__.lower()}" for o in s.programa.operaciones], peor


def coincide(sale, espera) -> bool:
    if isinstance(espera, str):
        return sale == espera
    return len(sale) == len(espera) and all(a == b or b[0] == "*" and a.split()[1] == b.split()[1] for a, b in zip(sale, espera))


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--sesiones", default=str(RAIZ / "sesiones"))
    ap.add_argument("-v", action="store_true")
    a = ap.parse_args()
    casos = json.loads((RAIZ / "evals" / "casos_dibujos.json").read_text(encoding="utf8"))["casos"]
    sesiones, cuenta, fallos, lento, faltan = {}, {}, [], {"cara": 0.0, "iso": 0.0}, 0
    for c in casos:
        nombre = c["sesion"]
        if nombre not in sesiones:
            ruta = next((r for r in (Path(a.sesiones) / f"{nombre}.jsonl", Path(a.sesiones) / "antiguas" / f"{nombre}.jsonl") if r.exists()), None)
            sesiones[nombre] = ruta and cargar(ruta)
        if not sesiones[nombre]:
            faltan += 1
            continue
        trazos, cajas = sesiones[nombre]
        ids = list(trazos) if c["trazos"] == "todos" else c["trazos"]
        if c["modo"] == "cara":
            t0 = time.perf_counter()
            sale = leer_en_cara([trazos[i] for i in ids], cajas[ids[0]])
            t = time.perf_counter() - t0
        else:
            sale, t = leer_en_iso([trazos[i] for i in ids])
        lento[c["modo"]] = max(lento[c["modo"]], t)
        if c["claro"]:
            ok = coincide(sale, c["espera"])
            n = cuenta.setdefault(c["modo"], [0, 0])
            n[0] += ok
            n[1] += 1
            if not ok:
                fallos.append(c["id"])
        if a.v:
            print(f"{c['id']:>18} {'—' if not c['claro'] else 'bien' if ok else 'MAL':>4}  {sale}")
    print("dibujos reales: " + " · ".join(f"{k} {b}/{n}" for k, (b, n) in cuenta.items())
          + f" · más lenta: cara {1000 * lento['cara']:.0f} ms, iso {lento['iso']:.2f} s" + (f" · sin sesión: {faltan}" if faltan else ""))
    if fallos:
        print("  fallan:", " ".join(fallos))


if __name__ == "__main__":
    main()
