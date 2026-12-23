"""Las piezas y los ensamblajes del dibujante, guardados en disco: siguen ahí al reiniciar el servidor.

datos/piezas/<id>.json       la hoja entera de cada pieza (programa, trazos y lo que estuviera a medias)
datos/ensamblajes/<id>.json  qué piezas lleva y dónde están
datos/estado.json            qué estaba abierto
datos/papelera/              lo borrado
Un archivo por cosa, escrito de una vez (temporal + reemplazo): un corte a mitad no deja nada a medias. `datos/` está
fuera de git. Con carpeta None todo queda en memoria (pruebas).
"""
from __future__ import annotations

import json
import logging
import os
import re
import secrets
import time
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np

from .montaje import Montaje
from .programa import Programa
from .tableta import CAMARA, Sesion

log = logging.getLogger(__name__)


@dataclass
class Ficha:
    id: str
    nombre: str
    archivo: str               # nombre del .SLDPRT, sin extensión
    sesion: Sesion


@lru_cache(maxsize=512)
def miniatura(programa: Programa) -> list:
    """Las aristas visibles en isométrica, con los puntos justos para un dibujo pequeño."""
    pieza, salida = programa.compilar(), []
    for l in CAMARA.aristas_visibles(pieza) if pieza is not None else []:
        d = l[-1] - l[0]
        n = np.linalg.norm(d)
        recta = n > 1e-6 and np.abs((l - l[0]) @ np.array([-d[1], d[0]])).max() / n < 0.05
        q = l[[0, -1]] if recta else np.vstack([l[:-1:max(1, len(l) // 12)], l[-1:]])
        salida.append(q.round(1).tolist())
    return salida


class Biblioteca:
    def __init__(self, carpeta: Path | None = None) -> None:
        self.carpeta = Path(carpeta) if carpeta else None
        self.piezas: dict[str, Ficha] = {}
        self.montajes: dict[str, Montaje] = {}
        self.tipo, self.id = "pieza", ""             # lo que hay abierto
        self.volver: str | None = None               # el ensamblaje desde el que se abrió la pieza
        self._escrito: dict[Path, str] = {}
        self._version = int(time.time()) * 1000      # versiones de pieza que no se repiten entre piezas ni arranques
        if self.carpeta:
            self._leer()
        if not self.piezas:
            self.nueva_pieza()
        if self.id not in (self.piezas if self.tipo == "pieza" else self.montajes):
            self.tipo, self.id = "pieza", next(iter(self.piezas))
        self._ultima = self.id if self.tipo == "pieza" else next(iter(self.piezas))

    # ------------------------------------------------------------------ disco
    def _leer(self) -> None:
        def todos(sub, hacer):
            for ruta in sorted((self.carpeta / sub).glob("*.json")):
                try:
                    texto = ruta.read_text(encoding="utf8")
                    hacer(json.loads(texto))
                    self._escrito[ruta] = texto
                except Exception:  # noqa: BLE001 — un archivo roto no esconde los demás; se queda en el disco
                    log.exception("no se pudo abrir %s", ruta)

        def pieza(d):
            s = Sesion.desde_dict(d["hoja"])
            self._numerar(s)
            self.piezas[d["id"]] = Ficha(d["id"], d["nombre"], d["archivo"], s)

        def montaje(d):
            m = Montaje.desde_dict(d)
            faltan = {i.pieza for i in m.instancias if i.pieza not in self.piezas}
            if faltan:
                raise ValueError(f"faltan piezas {faltan}")
            self.montajes[m.id] = m
        todos("piezas", pieza)
        todos("ensamblajes", montaje)
        try:
            e = json.loads((self.carpeta / "estado.json").read_text(encoding="utf8"))
            self.tipo, self.id, self.volver = e["tipo"], e["id"], e.get("volver")
            if self.volver not in self.montajes:
                self.volver = None
        except (OSError, ValueError, KeyError):
            pass

    def _escribir(self, ruta: Path, d: dict) -> None:
        texto = json.dumps(d, ensure_ascii=False)
        if self._escrito.get(ruta) == texto:
            return
        ruta.parent.mkdir(parents=True, exist_ok=True)
        tmp = ruta.with_suffix(".tmp")
        tmp.write_text(texto, encoding="utf8")
        os.replace(tmp, ruta)
        self._escrito[ruta] = texto

    def guardar(self, pieza: str | None = None) -> None:
        """Escribe lo que haya cambiado de lo que está abierto (y de `pieza`, si se dice otra)."""
        if not self.carpeta:
            return
        for pid in {self._ultima, pieza} & set(self.piezas):
            f = self.piezas[pid]
            self._escribir(self.carpeta / "piezas" / f"{pid}.json",
                           {"id": pid, "nombre": f.nombre, "archivo": f.archivo, "hoja": f.sesion.a_dict()})
        if self.tipo == "montaje":
            self._escribir(self.carpeta / "ensamblajes" / f"{self.id}.json", self.montaje.a_dict())
        self._escribir(self.carpeta / "estado.json", {"tipo": self.tipo, "id": self.id, "volver": self.volver})

    # ------------------------------------------------------------------ lo abierto
    @property
    def ficha(self) -> Ficha:
        """La pieza abierta; con un ensamblaje abierto, la última que lo estuvo."""
        return self.piezas[self._ultima]

    @property
    def montaje(self) -> Montaje | None:
        return self.montajes.get(self.id) if self.tipo == "montaje" else None

    def abrir_pieza(self, pid: str, desde_montaje: bool = False) -> bool:
        if pid not in self.piezas:
            return False
        self.volver = self.id if desde_montaje and self.tipo == "montaje" else None
        literal = self.ficha.sesion.literal if self._ultima in self.piezas else False
        self.tipo, self.id, self._ultima = "pieza", pid, pid
        self.ficha.sesion.poner_literal(literal)     # el modo de dibujo es del dibujante, no de la pieza
        return True

    def abrir_montaje(self, mid: str) -> bool:
        if mid not in self.montajes:
            return False
        self.tipo, self.id, self.volver = "montaje", mid, None
        return True

    # ------------------------------------------------------------------ crear, nombrar y borrar
    def _numerar(self, s: Sesion) -> None:
        self._version += 1_000_000
        s.version = self._version

    def _libre(self, base: str, usados) -> str:
        usados = {u.lower() for u in usados}
        n = 1
        while f"{base} {n}".lower() in usados:
            n += 1
        return f"{base} {n}"

    def _archivo(self, nombre: str, ext: str) -> str:
        """Un nombre de archivo de SolidWorks que no pise a otro."""
        base = re.sub(r'[<>:"/\\|?*@\x00-\x1f]', "_", nombre).strip(" .") or "Sin nombre"
        usados = {x.archivo.lower() for x in (*self.piezas.values(), *self.montajes.values())}
        n, a = 1, base
        while a.lower() in usados or (self.carpeta and (self.carpeta / "solidworks" / f"{a}{ext}").exists()):
            n += 1
            a = f"{base} ({n})"
        return a

    def nueva_pieza(self) -> Ficha:
        pid = secrets.token_hex(4)
        nombre = self._libre("Pieza", (p.nombre for p in self.piezas.values()))
        s = Sesion()
        self._numerar(s)
        f = self.piezas[pid] = Ficha(pid, nombre, self._archivo(nombre, ".SLDPRT"), s)
        if not hasattr(self, "_ultima"):
            self._ultima = pid
        self.abrir_pieza(pid)
        return f

    def nuevo_montaje(self) -> Montaje:
        mid = secrets.token_hex(4)
        nombre = self._libre("Ensamblaje", (m.nombre for m in self.montajes.values()))
        m = self.montajes[mid] = Montaje(mid, nombre, self._archivo(nombre, ".SLDASM"))
        self.abrir_montaje(mid)
        return m

    def renombrar(self, tipo: str, id_: str, nombre: str) -> str:
        """Devuelve el archivo que tenía. ValueError si el nombre no vale."""
        grupo = self.piezas if tipo == "pieza" else self.montajes
        nombre = " ".join(str(nombre).split())[:60]
        if id_ not in grupo or not nombre:
            raise ValueError("Escribe un nombre")
        if any(x.nombre.lower() == nombre.lower() and x.id != id_ for x in grupo.values()):
            raise ValueError(f"Ya hay otra que se llama «{nombre}»")
        x = grupo[id_]
        antes = x.archivo
        if nombre != x.nombre:
            x.nombre, x.archivo = nombre, self._archivo(nombre, ".SLDPRT" if tipo == "pieza" else ".SLDASM")
        if self.carpeta and tipo == "montaje":
            self._escribir(self.carpeta / "ensamblajes" / f"{id_}.json", x.a_dict())
        self.guardar(id_)
        return antes

    def usos(self, pid: str) -> list[str]:
        return [m.nombre for m in self.montajes.values() if any(i.pieza == pid for i in m.instancias)]

    def borrar(self, tipo: str, id_: str) -> None:
        """A la papelera (datos/papelera). Una pieza puesta en un ensamblaje no se borra: ValueError."""
        grupo, sub = (self.piezas, "piezas") if tipo == "pieza" else (self.montajes, "ensamblajes")
        if id_ not in grupo:
            return
        if tipo == "pieza" and self.usos(id_):
            raise ValueError(f"Está puesta en {', '.join(self.usos(id_))}: quítala de ahí antes de borrarla")
        self.guardar(id_)
        del grupo[id_]
        if self.volver == id_:
            self.volver = None
        if not self.piezas:
            del self._ultima
            self.nueva_pieza()
        elif tipo == "pieza" and self._ultima == id_:
            self._ultima = next(iter(self.piezas))
        if self.id == id_:
            self.abrir_pieza(self._ultima)
        if self.carpeta:
            ruta = self.carpeta / sub / f"{id_}.json"
            if ruta.exists():
                (self.carpeta / "papelera").mkdir(exist_ok=True)
                os.replace(ruta, self.carpeta / "papelera" / f"{sub}_{id_}.json")
            self._escrito.pop(ruta, None)
            self.guardar()

    # ------------------------------------------------------------------ para los ensamblajes y la tableta
    def programas(self) -> dict[str, Programa]:
        return {pid: f.sesion.programa for pid, f in self.piezas.items()}

    def nombres(self) -> dict[str, str]:
        return {pid: f.nombre for pid, f in self.piezas.items()}

    def mensaje(self) -> dict:
        x = self.montaje or self.ficha
        return {"t": "biblioteca", "abierta": {"tipo": self.tipo, "id": x.id, "nombre": x.nombre},
                "volver": self.volver and {"id": self.volver, "nombre": self.montajes[self.volver].nombre},
                "piezas": [{"id": f.id, "nombre": f.nombre, "n": len(f.sesion.programa.operaciones),
                            "mini": miniatura(f.sesion.programa), "usos": self.usos(f.id)} for f in self.piezas.values()],
                "montajes": [{"id": m.id, "nombre": m.nombre, "n": len(m.instancias)} for m in self.montajes.values()]}
