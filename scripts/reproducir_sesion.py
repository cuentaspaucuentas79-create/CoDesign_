"""Reproduce una sesión grabada en la tableta contra el servidor en marcha, con sus tiempos.

    python -m codesign2.servidor --token prueba            # en otra consola (con SolidWorks abierto)
    python scripts/reproducir_sesion.py sesiones/sesion_20261213_110759.jsonl --token prueba

Hace de dibujante: envía los trazos con las pausas que hubo de verdad (las largas, recortadas con
--max-pausa) y contesta a cada propuesta: ✓ si es fiable, ✗ si es dudosa. Sirve para las sesiones
de la app antigua y para las nuevas (mismo formato). Solo se usan los trazos hechos con la rejilla
isométrica puesta.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import time

from websockets.asyncio.client import connect


def trazos_de(ruta: str) -> list[tuple[float, dict]]:
    """[(ts, mensaje)] de lo que mandó la tableta con la rejilla isométrica: trazos y deshacer."""
    iso, salida = False, []
    for linea in open(ruta, encoding="utf8"):
        m = json.loads(linea)
        if m.get("dir") != "in":
            continue
        t = m.get("t")
        if t == "rejilla":
            iso = bool(m.get("iso"))
        elif iso and t == "stroke" and not m.get("croquis") and m.get("tipo") in ("pen", "mouse", "touch"):
            salida.append((m["ts"], {k: m[k] for k in ("t", "id", "points") if k in m}))
        elif iso and t in ("atras", "deshacer_trazo"):
            salida.append((m["ts"], {"t": "deshacer_trazo"}))
    return salida


async def reproducir(ruta: str, url: str, max_pausa: float, espera_final: float, deshacer: bool = False) -> dict:
    mensajes = trazos_de(ruta)
    res = {"trazos": sum(m["t"] == "stroke" for _, m in mensajes), "si": [], "no": [], "sw": [], "lecturas_ms": []}
    async with connect(url, max_size=2 ** 22) as ws:
        ultimo = [time.monotonic()]

        async def escuchar():
            async for crudo in ws:
                m = json.loads(crudo)
                ultimo[0] = time.monotonic()
                if m["t"] == "propuesta" and m.get("id"):
                    if m["dudosa"]:
                        res["no"].append(m["texto"])
                        await ws.send(json.dumps({"t": "no", "id": m["id"]}))
                    else:
                        res["si"].append(m["texto"])
                        await ws.send(json.dumps({"t": "si", "id": m["id"]}))
                elif m["t"] == "sw":
                    res["sw"].append(("ok " if m["ok"] else "ERROR ") + m["texto"])
                elif m["t"] == "estado" and m["texto"].startswith("Lectura en"):
                    res["lecturas_ms"].append(int(m["texto"].split()[2]))
                elif m["t"] == "pieza":
                    res["operaciones"] = m["operaciones"]

        oyente = asyncio.create_task(escuchar())
        await ws.send(json.dumps({"t": "nueva"}))
        previo = None
        for ts, m in mensajes:
            if previo is not None:
                await asyncio.sleep(min(max_pausa, max(0.0, ts - previo)))
            previo = ts
            await ws.send(json.dumps(m))
        for paso in ("final", "deshacer") if deshacer else ("final",):
            if paso == "deshacer":                             # prueba el ↶ Operación (también en SolidWorks)
                await ws.send(json.dumps({"t": "deshacer_operacion"}))
                ultimo[0] = time.monotonic()
            while time.monotonic() - ultimo[0] < espera_final:    # hasta que el servidor deje de contestar
                await asyncio.sleep(0.2)
        oyente.cancel()
    return res


def main() -> None:
    import sys
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("sesion")
    ap.add_argument("--token", required=True)
    ap.add_argument("--puerto", type=int, default=8765)
    ap.add_argument("--max-pausa", type=float, default=3.0, help="s; las pausas más largas se recortan")
    ap.add_argument("--espera-final", type=float, default=6.0)
    ap.add_argument("--deshacer-ultima", action="store_true", help="al final, ↶ la última operación")
    a = ap.parse_args()
    r = asyncio.run(reproducir(a.sesion, f"ws://localhost:{a.puerto}/ws?k={a.token}", a.max_pausa, a.espera_final, a.deshacer_ultima))
    print(f"trazos {r['trazos']} · ✓ {len(r['si'])} · ✗ {len(r['no'])} · lecturas {len(r['lecturas_ms'])}"
          f" (máx {max(r['lecturas_ms'], default=0)} ms)")
    for o in r.get("operaciones", []):
        print("  ", o)
    for s in r["sw"]:
        print("   SW:", s)


if __name__ == "__main__":
    main()
