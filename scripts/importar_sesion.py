"""Recupera la última hoja de una sesión grabada como pieza de la biblioteca (para no perder lo de un servidor sin memoria).

    python scripts/importar_sesion.py sesiones/sesion_X.jsonl [--datos datos]     # sin --datos, solo enseña lo que sale

Repite lo que mandó la tableta y lee otra vez cada propuesta. Comprueba que cada ✓ da la misma operación que entonces;
si alguna de la última hoja no coincide, lo dice y no guarda nada.
"""
import argparse
import asyncio
import json
import sys
from pathlib import Path

from codesign2.biblioteca import Biblioteca
from codesign2.servidor import Servidor
from codesign2.tableta import Sesion


async def repetir(ruta: str):
    """Devuelve [(sesión, líneas que no coinciden)] de cada pieza que hubo: «Pieza nueva» empieza otra."""
    srv, dicho = Servidor("t", solidworks=False, grabar=False), []
    srv._programar_lectura = lambda *a: None           # las lecturas, cuando las hubo
    async def enviar(m): dicho.append(m)
    srv.enviar = enviar
    hojas, mal = [], []
    for linea in open(ruta, encoding="utf8"):
        m = json.loads(linea)
        s, t = srv.sesion, m.get("t")
        if m["dir"] == "out":
            if t == "propuesta" and m.get("id") and not s.candidatas and not s.croquis and (f := s.foto()):
                s.recibir_lectura(f, Sesion.leer(f))
            elif t == "estado" and m["texto"].startswith("✓ "):
                nuestro = next((d["texto"] for d in reversed(dicho) if d["t"] == "estado" and d["texto"].startswith("✓ ")), "nada")
                if nuestro != m["texto"]:
                    mal.append(f"{m['texto']}  ≠  {nuestro}")
            elif t == "sw" and not m["ok"] and "la he quitado" in m["texto"]:
                s.deshacer_operacion()
            continue
        if t == "nueva":
            hojas.append((s, mal))
            mal, srv.sesion = [], Sesion()
            continue
        if t == "cara":
            m["version"] = s.version
        if t == "si_perfil":
            m["id"] = s.mensaje_perfil()["id"]
        if t not in ("hello", "rejilla", "gesto"):
            await srv.recibir(m)
    return [*hojas, (srv.sesion, mal)]


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("sesion")
    ap.add_argument("--datos", type=Path)
    a = ap.parse_args()
    hojas = [h for h in asyncio.run(repetir(a.sesion)) if h[0].programa.operaciones or h[0].trazos]
    for k, (s, mal) in enumerate(hojas, 1):
        print(f"Hoja {k}: {len(s.trazos)} trazos, {'croquis abierto, ' if s.croquis else ''}volumen "
              f"{s.programa.compilar().volume if s.programa.operaciones else 0:.0f} mm³")
        print(*(f"   {o}" for o in s.mensaje_pieza()["operaciones"]), *(f"   NO COINCIDE {x}" for x in mal), sep="\n")
    if a.datos and hojas and not hojas[-1][1]:           # solo la última: las otras las cerró él con «Pieza nueva»
        b, s = Biblioteca(a.datos), hojas[-1][0]
        f = b.ficha if not (b.ficha.sesion.programa.operaciones or b.ficha.sesion.trazos) else b.nueva_pieza()
        b._numerar(s)
        f.sesion = s
        b.guardar()
        print("Guardada en", a.datos, list(b.nombres().values()))


if __name__ == "__main__":
    main()
