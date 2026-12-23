"""Piezas y ensamblaje, de la tableta a SolidWorks real, como lo usa el dibujante. Imprime una línea por paso.

    python scripts/probar_montaje.py                 # con SolidWorks abierto; usa una carpeta temporal y cierra lo suyo

Dos piezas; se «reinicia» el servidor; ensamblaje con una de ellas repetida, movidas y giradas; se edita una desde el
ensamblaje y se vuelve. En cada paso, posiciones y volúmenes de SolidWorks frente a los de la tableta, sin interferencias.
"""
import asyncio
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from test_montaje import ARRIBA, placa  # noqa: E402

from codesign2 import Circ, Extrusion, Rect  # noqa: E402
from codesign2.servidor import Servidor  # noqa: E402


async def main() -> int:
    carpeta, mal = Path(tempfile.mkdtemp(prefix="codesign_montaje_")), 0

    def arrancar():
        srv = Servidor("t", solidworks=True, grabar=False, datos=carpeta)
        srv.dicho = []

        async def enviar(m): srv.dicho.append(m)
        srv.enviar = enviar
        return srv

    async def sw(srv, que, empieza):
        nonlocal mal
        t0, n = time.time(), len(srv.dicho)
        while time.time() - t0 < 90:
            await asyncio.sleep(0.05)
            for m in srv.dicho[n:]:
                if m["t"] == "sw" and (not m["ok"] or m["texto"].startswith(empieza)):
                    bien = m["ok"] and ("coincide" in m["texto"] or "listo" in m["texto"])
                    mal += not bien
                    print(f"  {'bien' if bien else 'MAL '} {que}: {m['texto']} ({time.time() - t0:.1f} s)", flush=True)
                    return
        mal += 1
        print("  MAL ", que, ": SolidWorks no contesta")

    async def pieza(srv, op):                      # como una ✓: una operación más, y a SolidWorks
        srv.sesion.programa = srv.sesion.programa.con(op)
        srv._pieza_a_sw()
        srv.bib.guardar()

    srv = arrancar()
    una = srv.bib.id
    for op in placa().operaciones:
        await pieza(srv, op)
        await sw(srv, "placa", ("Base", "Taladro"))
    await srv.recibir({"t": "pieza_nueva"})
    otra = srv.bib.id
    await sw(srv, "pieza nueva", "SolidWorks listo")
    for op in placa(6, 60).operaciones:
        await pieza(srv, op)
        await sw(srv, "tapa", ("Base", "Taladro"))
    await srv.recibir({"t": "renombrar", "tipo": "pieza", "id": otra, "nombre": "Tapa"})
    await asyncio.sleep(1.5)

    srv = arrancar()                               # reinicio
    print(f"  {'bien' if len(srv.bib.piezas) == 2 else 'MAL '} tras reiniciar: {list(srv.bib.nombres().values())}")
    await srv.recibir({"t": "montaje_nuevo"})
    for p in (una, una, otra):
        await srv.recibir({"t": "poner", "pieza": p})
    await sw(srv, "tres piezas sueltas", "Ensamblaje")
    a, b, c = (i.id for i in srv.bib.montaje.instancias)
    await srv.recibir({"t": "mover", "id": b, "a": [1, 1, 11]})
    await srv.recibir({"t": "mover", "id": c, "a": [0, 1, 21]})
    await sw(srv, "apiladas y atornilladas", "Ensamblaje")
    await srv.recibir({"t": "girar", "id": c, "eje": "Y", "grados": 90})
    await sw(srv, "la tapa girada 90°", "Ensamblaje")
    await srv.recibir({"t": "girar", "id": c, "eje": "X", "grados": 15})
    await srv.recibir({"t": "mover", "id": c, "a": [70, 1, 60]})
    await sw(srv, "la tapa aparte e inclinada 15°", "Ensamblaje")

    mid = srv.bib.id
    await srv.recibir({"t": "pieza_abrir", "id": una, "desde_montaje": True})
    await sw(srv, "abrir la placa desde el ensamblaje", "Taladro")
    await pieza(srv, Extrusion(ARRIBA, Circ(0, 0, 8), 10, "resta"))
    await sw(srv, "un taladro más en la placa", "Taladro")
    await srv.recibir({"t": "montaje_abrir", "id": mid})
    await sw(srv, "de vuelta: el cambio en las dos copias", "Ensamblaje")
    await srv.recibir({"t": "pieza_abrir", "id": una, "desde_montaje": True})
    await sw(srv, "la placa otra vez", "Taladro")
    await srv.recibir({"t": "deshacer_operacion"})
    await sw(srv, "↶ en la placa", "Taladro")
    await pieza(srv, Extrusion(ARRIBA, Rect(0, 0, 20, 12), 4, "resta"))
    await sw(srv, "una cajera", "Cajera")
    await srv.recibir({"t": "montaje_abrir", "id": mid})
    await sw(srv, "de vuelta otra vez", "Ensamblaje")
    await srv.recibir({"t": "quitar", "id": c})
    await sw(srv, "sin la tapa", "Ensamblaje")

    def cerrar():
        from codesign2 import ensamblaje_com as asm
        from codesign2 import solidworks_com as com
        app = srv.sw._conectar()
        n = asm.interferencias(srv.sw._abrir(srv.sw.ruta("Ensamblaje 1", ".SLDASM")))
        docs = [com._t(d, "IModelDoc2") for d in app.GetDocuments() or ()]
        nuestros = [d.GetTitle() for d in docs if os.path.normcase(d.GetPathName()).startswith(os.path.normcase(str(carpeta)))]
        for t in sorted(nuestros, key=lambda t: not t.lower().startswith("ensamblaje")):
            app.CloseDoc(t)
        return n
    n = await srv.sw._en_hilo(cerrar)
    print(f"  {'bien' if not n else 'MAL '} interferencias en SolidWorks: {n}")
    mal += bool(n)
    print("OK" if not mal else f"{mal} fallos", carpeta)
    return mal


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    codigo = asyncio.run(main())
    sys.stdout.flush()
    os._exit(1 if codigo else 0)                   # sin esperar a los hilos de COM
