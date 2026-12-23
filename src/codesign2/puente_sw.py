"""SolidWorks al lado de la tableta: cada pieza y cada ensamblaje de la biblioteca tiene su archivo, siempre al día.

No se mandan «añade» o «quita»: se manda el programa entero y aquí se compara con lo que el archivo ya tiene
construido (lo lleva apuntado en una propiedad suya). Así valen igual una ✓, un ↶, reabrir una pieza de ayer o haber
cerrado SolidWorks: se quitan del final las operaciones que sobran y se añaden las que faltan.
COM es de un solo hilo: todo corre en el suyo, en el orden en que se pide.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from pathlib import Path

from .programa import Programa
from .solidworks import PasoSW, plan

PROPIEDAD = "CoDesign"


class FalloOperacion(RuntimeError):
    """SolidWorks no pudo hacer la operación `i` del programa."""

    def __init__(self, i: int, causa: Exception) -> None:
        super().__init__(str(causa))
        self.i = i


def huella(paso: PasoSW) -> str:
    d = {k: v for k, v in asdict(paso).items() if k != "nombre"}
    return hashlib.sha1(json.dumps(d, sort_keys=True, default=float).encode()).hexdigest()[:12]


class PuenteSW:
    def __init__(self, carpeta: Path) -> None:
        self.hilo = ThreadPoolExecutor(1, thread_name_prefix="solidworks", initializer=self._iniciar)
        self.carpeta = Path(carpeta)
        self.app = None
        self.docs: dict[str, object] = {}            # ruta → documento (se guarda para no repetir la búsqueda de planos)
        self.hechos: dict[str, list] = {}            # ruta → [[huella, nombre en el árbol], ...]

    @staticmethod
    def _iniciar() -> None:
        import pythoncom
        pythoncom.CoInitialize()

    async def _en_hilo(self, f, *a, **k):
        return await asyncio.get_running_loop().run_in_executor(self.hilo, lambda: f(*a, **k))

    # ------------------------------------------------------------------ documentos
    def _conectar(self):
        from . import solidworks_com as sw
        if self.app is not None:
            try:
                self.app.GetProcessID()
            except Exception:  # noqa: BLE001 — se cerró SolidWorks: los documentos de antes ya no existen
                self.app = None
        if self.app is None:
            self.docs.clear()
            self.hechos.clear()
            self.app = sw.conectar()
        return self.app

    def _abrir(self, ruta: str):
        """El documento de ese archivo, abierto en SolidWorks; None si el archivo no existe todavía."""
        from . import solidworks_com as sw
        app = self._conectar()
        doc = sw._t(app.GetOpenDocumentByName(ruta), "IModelDoc2")
        if doc is None and os.path.exists(ruta):
            self.hechos.pop(ruta, None)
            doc = sw.abrir(app, ruta)
        if doc is None:
            self.docs.pop(ruta, None)
            self.hechos.pop(ruta, None)
            return None
        previo = self.docs.get(ruta)
        if previo is not None and previo._oleobj_ == doc._oleobj_:
            return previo
        sw._PLANOS.pop(id(doc), None)
        self.docs[ruta] = doc
        return doc

    def _apuntado(self, ruta: str, doc):
        from . import solidworks_com as sw
        if ruta not in self.hechos:
            try:
                self.hechos[ruta] = json.loads(sw.leer_propiedad(doc, PROPIEDAD) or "[]")
            except ValueError:
                self.hechos[ruta] = []
        return self.hechos[ruta]

    def _guardar(self, ruta: str, doc) -> None:
        from . import solidworks_com as sw
        sw.poner_propiedad(doc, PROPIEDAD, json.dumps(self.hechos[ruta]))
        sw.guardar(doc)

    def _pieza(self, ruta: str, pasos: list[PasoSW], ejes: bool = True) -> tuple[object, bool]:
        """Pone al día el archivo de una pieza. Devuelve (documento, ¿ha cambiado?)."""
        from . import solidworks_com as sw
        doc = self._abrir(ruta)
        nuevo = doc is None
        if nuevo:
            os.makedirs(os.path.dirname(ruta), exist_ok=True)
            doc = self.docs[ruta] = sw.nueva_pieza(self.app)
            self.hechos[ruta] = []
            if ejes:
                sw.poner_ejes(doc)
                sw.ver_isometrica(doc)
            sw.guardar_como(doc, ruta)
        hechos, quiero = self._apuntado(ruta, doc), [huella(p) for p in pasos]
        iguales = 0
        while iguales < min(len(hechos), len(quiero)) and hechos[iguales][0] == quiero[iguales]:
            iguales += 1
        if iguales == len(hechos) == len(quiero):
            if nuevo:
                self._guardar(ruta, doc)
            return doc, nuevo
        sw.activar(self.app, doc)
        try:
            while len(hechos) > iguales:
                if sw.nombre_ultima(doc) != hechos[-1][1]:
                    raise RuntimeError("la pieza tiene cambios hechos a mano en SolidWorks; no los borro. "
                                       "Quítalos allí para que la tableta pueda seguir cambiándola")
                sw.quitar_ultima(doc)
                hechos.pop()
            for i in range(iguales, len(pasos)):
                try:
                    sw.aplicar_paso(doc, pasos[i])
                except Exception as e:  # noqa: BLE001
                    raise FalloOperacion(i, e) from e
                hechos.append([quiero[i], sw.nombre_ultima(doc)])
            doc.ForceRebuild3(False)
        finally:
            self._guardar(ruta, doc)
        return doc, True

    # ------------------------------------------------------------------ encargos
    def _hacer_pieza(self, archivo: str, programa: Programa) -> str:
        from . import solidworks_com as sw
        pasos = plan(programa, y_arriba=True)            # Y arriba: se ve en SolidWorks como en la tableta
        doc, cambio = self._pieza(self.ruta(archivo), pasos)
        sw.activar(self.app, doc)
        if cambio:
            sw.ver_isometrica(doc)
        if not pasos:
            return f"SolidWorks listo: {archivo}"
        v_sw, v = sw.volumen_mm3(doc), programa.compilar().volume
        igual = abs(v_sw - v) <= 1e-3 * max(v, 1.0)
        return f"{pasos[-1].nombre} en SolidWorks · {v_sw:,.0f} mm³ ({'coincide' if igual else f'núcleo {v:,.0f}'})".replace(",", ".")

    def _hacer_montaje(self, archivo: str, plan_, piezas: dict[str, tuple[str, Programa]]) -> str:
        """`plan_`: PlanEnsamblaje con Y arriba. `piezas`: nombre del componente → (archivo, programa)."""
        from . import ensamblaje_com as asm
        from . import solidworks_com as sw
        app, ruta = self._conectar(), self.ruta(archivo, ".SLDASM")
        doc = self._abrir(ruta)
        if doc is None:
            os.makedirs(self.carpeta, exist_ok=True)
            doc = self.docs[ruta] = asm.nuevo(app)
            self.hechos[ruta] = []
            sw.guardar_como(doc, ruta)
        # huella de todo lo que decide el ensamblaje: si no ha cambiado, no se toca
        programas = {a: [huella(p) for p in plan(prog, y_arriba=True)] for a, prog in piezas.values()}
        todo = hashlib.sha1(json.dumps([[(c.nombre, c.designacion, c.origen, c.eje_z, c.r) for c in plan_.componentes],
                                        [(r.tipo, asdict(r.a[1]), asdict(r.b[1]), r.a[0], r.b[0]) for r in plan_.relaciones],
                                        programas, piezas and {k: v[0] for k, v in piezas.items()}],
                                       sort_keys=True, default=float).encode()).hexdigest()[:16]
        apuntado = self._apuntado(ruta, doc)
        mapa = apuntado[1] if apuntado and isinstance(apuntado[1], dict) else {}
        if not apuntado or apuntado[0] != todo:
            sw.activar(app, doc)
            asm.quitar_relaciones(doc)                   # antes de tocar las piezas: sus caras pueden desaparecer
            rutas = {}
            for c in plan_.componentes:
                if c.tipo == "pieza":
                    a, prog = piezas[c.nombre]
                    rutas[c.nombre] = self.ruta(a)
                    self._pieza(rutas[c.nombre], plan(prog, y_arriba=True))
                else:
                    rutas[c.nombre] = str(self.carpeta / "normalizadas" / f"{c.designacion}.SLDPRT")
                    self._pieza(rutas[c.nombre], c.pasos, ejes=False)
            sw.activar(app, doc)
            mapa = asm.sincronizar(app, doc, plan_, rutas, mapa)
            self.hechos[ruta] = [todo, mapa]
            self._guardar(ruta, doc)
        sw.activar(app, doc)
        sw.ver_isometrica(doc)
        peor_mm, peor_vol = asm.comparar(doc, plan_, mapa)
        bien = peor_mm < 0.01 and peor_vol < 1e-3
        texto = f"Ensamblaje en SolidWorks · {plan_.resumen()} · "
        return texto + ("posiciones y volúmenes coinciden" if bien
                        else f"diferencia de {peor_mm:.2f} mm y {100 * peor_vol:.2f} % de volumen")

    def _renombrar(self, viejo: str, nuevo: str, ext: str) -> str:
        """El archivo de SolidWorks con el nombre nuevo; el viejo se queda en la carpeta."""
        from . import solidworks_com as sw
        a, b = self.ruta(viejo, ext), self.ruta(nuevo, ext)
        doc = self._abrir(a)
        if doc is not None:
            self._apuntado(a, doc)
            sw.activar(self.app, doc)
            sw.guardar_como(doc, b)
            self.docs[b], self.hechos[b] = self.docs.pop(a), self.hechos.pop(a)
        return f"SolidWorks: ahora se llama {nuevo}"

    def ruta(self, archivo: str, ext: str = ".SLDPRT") -> str:
        return str(self.carpeta / f"{archivo}{ext}")

    async def pieza(self, archivo, programa): return await self._en_hilo(self._hacer_pieza, archivo, programa)
    async def montaje(self, archivo, plan_, piezas): return await self._en_hilo(self._hacer_montaje, archivo, plan_, piezas)
    async def renombrar(self, viejo, nuevo, ext): return await self._en_hilo(self._renombrar, viejo, nuevo, ext)
