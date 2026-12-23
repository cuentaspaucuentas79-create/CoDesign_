"""Servidor de la tableta: sirve la app web y habla con ella por WebSocket.

    python -m codesign2.servidor                  # con SolidWorks abierto en este PC
    python -m codesign2.servidor --sin-solidworks # solo la lectura (pruebas)

Imprime la URL (con token) para abrir en Safari del iPad, en la misma Wi-Fi que el PC.
En cada pausa del lápiz lee una operación y la propone como fantasma; ✓ la añade al programa y la
construye en SolidWorks en ese momento (una operación del árbol por cada ✓).

Protocolo (JSON, mm, eje Y hacia arriba, el mismo de la app antigua):
  tableta → PC: hello, stroke {id, points: [[x, y, presión, t_ms, ...]]}, si, no,
                deshacer_trazo, deshacer_operacion, nueva; modo 2D: cara {i, version}, salir_cara, gesto {dedos} (solo se graba),
                stroke {croquis: true}, si_perfil {modo, distancia | null = pasante}, no_perfil,
                literal {literal} (true: el trazo tal cual, solo cerrado; false: la forma corregida)
  PC → tableta: estado {texto}, pieza {lineas, operaciones, caras, aristas}, propuesta {id, texto, fantasma,
                dudosa}, croquis {abierto, dir, arriba, caja}, perfil {id, texto, contorno, tope},
                sw {ok, texto}
  Piezas y ensamblajes (`biblioteca.py`, `montaje.py`), en los dos sentidos:
  tableta → PC: pieza_nueva, pieza_abrir {id}, montaje_nuevo, montaje_abrir {id}, renombrar {tipo, id, nombre},
                borrar {tipo, id}; en un ensamblaje: poner {pieza}, mover {id, de, a, libres, iman}, girar {id, eje, grados},
                quitar {id}, deshacer_montaje. Los trazos llevan `hoja` (la pieza en la que se dibujaron).
  PC → tableta: biblioteca {abierta, volver, piezas, montajes}, hoja {id, trazos}, montaje {instancias, piezas,
                version}, uniones {version, textos, avisos, tornilleria, normalizadas}
Graba cada sesión en sesiones/*.jsonl y guarda las piezas y ensamblajes en datos/ (los dos, fuera de git).
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import mimetypes
import secrets
import socket
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .biblioteca import Biblioteca
from .ensamblaje import plan_ensamblaje
from .montaje import analizar, geometria_de
from .puente_sw import FalloOperacion, PuenteSW
from .tableta import ESCALA_ISO, REJILLA_MM, Sesion, describir

log = logging.getLogger(__name__)
RAIZ = Path(__file__).resolve().parents[2]
WEB = RAIZ / "tableta" / "web"
SESIONES = RAIZ / "sesiones"
DATOS = RAIZ / "datos"
CALMA_S = 1.2          # tras mover una pieza del ensamblaje, lo que se espera antes de llevarlo a SolidWorks
PAUSA_S = 0.7          # sin lápiz durante este tiempo = pausa: se lee una operación


def direcciones_lan() -> list[str]:
    ips = set()
    try:
        ips.update(socket.gethostbyname_ex(socket.gethostname())[2])
    except OSError:
        pass
    try:                                            # la que sale a la red (sin enviar nada)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))
            ips.add(s.getsockname()[0])
    except OSError:
        pass
    return sorted(i for i in ips if not i.startswith(("127.", "169.254.")))


class Servidor:
    def __init__(self, token: str, solidworks: bool = True, grabar: bool = True, datos: Path | None = None) -> None:
        self.token, self.bib = token, Biblioteca(datos)
        self.id = secrets.token_hex(4)               # cambia en cada arranque: la tableta tira lo de antes
        self.sw = PuenteSW((datos or DATOS) / "solidworks") if solidworks else None
        self.lector = ThreadPoolExecutor(1, thread_name_prefix="lectura")
        self.clientes: set = set()
        self.temporizador: asyncio.TimerHandle | None = None
        self.enviadas: dict = {}                     # pieza → programa cuya geometría ya tiene la tableta
        self.pendiente: asyncio.TimerHandle | None = None      # el ensamblaje que falta llevar a SolidWorks
        self.grabacion = None
        if grabar:
            SESIONES.mkdir(exist_ok=True)
            self.grabacion = open(SESIONES / time.strftime("sesion_%Y%m%d_%H%M%S.jsonl"), "a", encoding="utf8")

    @property
    def sesion(self) -> Sesion:
        """La hoja de la pieza abierta."""
        return self.bib.ficha.sesion

    @sesion.setter
    def sesion(self, s: Sesion) -> None:
        self.bib.ficha.sesion = s

    # ------------------------------------------------------------------ HTTP
    def process_request(self, connection, request):
        from websockets.datastructures import Headers
        from websockets.http11 import Response

        url = urlparse(request.path)
        if url.path == "/ws":
            if not secrets.compare_digest(parse_qs(url.query).get("k", [""])[0], self.token):
                return Response(403, "Forbidden", Headers([("Content-Type", "text/plain")]), b"token")
            return None
        ruta = (WEB / (url.path.lstrip("/") or "index.html")).resolve()
        if not ruta.is_relative_to(WEB.resolve()) or not ruta.is_file():
            return Response(404, "Not Found", Headers([("Content-Type", "text/plain")]), b"no existe")
        cuerpo = ruta.read_bytes()
        tipo = mimetypes.guess_type(ruta.name)[0] or "application/octet-stream"
        return Response(200, "OK", Headers([("Content-Type", tipo), ("Content-Length", str(len(cuerpo))),
                                            ("Cache-Control", "no-store")]), cuerpo)

    # ------------------------------------------------------------------ WebSocket
    def _grabar(self, d: str, m: dict) -> None:
        if self.grabacion and m.get("t") not in ("pieza", "biblioteca", "hoja", "montaje", "uniones"):   # se deducen de lo demás
            self.grabacion.write(json.dumps({"ts": time.time(), "dir": d, **m}, ensure_ascii=False) + "\n")
            self.grabacion.flush()

    async def enviar(self, m: dict) -> None:
        self._grabar("out", {k: v for k, v in m.items() if k != "fantasma"})
        datos = json.dumps(m, ensure_ascii=False)
        for ws in list(self.clientes):
            try:
                await ws.send(datos)
            except Exception:
                self.clientes.discard(ws)

    async def handler(self, ws) -> None:
        self.clientes.add(ws)
        await ws.send(json.dumps({"t": "hola", "rejilla_mm": REJILLA_MM, "escala_iso": ESCALA_ISO,
                                  "solidworks": self.sw is not None, "servidor": self.id, "web": self._web(),
                                  "abierta": self.bib.id,
                                  "trazos": [[i, p.round(3).tolist()] for i, p in self.sesion.trazos]}))
        for m in self._todo():
            await ws.send(json.dumps(m, ensure_ascii=False))
        if self.bib.montaje:
            asyncio.ensure_future(self._unir())
        try:
            async for crudo in ws:
                try:
                    m = json.loads(crudo)
                except ValueError:
                    continue
                self._grabar("in", m)
                try:
                    await self.recibir(m)
                except Exception:  # noqa: BLE001 — un mensaje que falla no corta la conexión ni pierde lo demás
                    log.exception("mensaje %s", m.get("t"))
                    await self.enviar({"t": "estado", "texto": "Eso no ha funcionado; lo demás sigue igual"})
        finally:
            self.clientes.discard(ws)

    def _web(self) -> str:
        """Cambia cuando cambia la app: la tableta que tenga otra se recarga sola."""
        return str(max(int(p.stat().st_mtime) for p in WEB.iterdir()))

    def _montaje(self, todo: bool = False) -> dict:
        """El ensamblaje; la geometría de cada pieza, solo si la tableta no la tiene (todo=True: toda)."""
        m, progs = self.bib.montaje, self.bib.programas()
        if todo:
            self.enviadas = {}
        geo = {i.pieza: progs[i.pieza] for i in m.instancias if self.enviadas.get(i.pieza) != progs[i.pieza]}
        self.enviadas.update(geo)
        nombres = self.bib.nombres()
        return {"t": "montaje", "id": m.id, "version": m.version, "piezas": {p: geometria_de(prog) for p, prog in geo.items()},
                "instancias": [{"id": i.id, "pieza": i.pieza, "nombre": f"{nombres[i.pieza]}-{i.n}",
                                "r": list(i.pose.r), "t": list(i.pose.t)} for i in m.instancias]}

    def _todo(self) -> list[dict]:
        """Lo que necesita una tableta para enseñar lo que está abierto."""
        s = self.sesion
        if self.bib.montaje:
            return [self.bib.mensaje(), self._montaje(todo=True)]
        return [self.bib.mensaje(), {"t": "hoja", "id": self.bib.id, "trazos": [[i, p.round(3).tolist()] for i, p in s.trazos]},
                s.mensaje_pieza(), s.mensaje_croquis(), s.mensaje_perfil(), s.mensaje_propuesta()]

    async def _abierto(self) -> None:
        """Se ha abierto otra pieza u otro ensamblaje: la tableta lo enseña y SolidWorks también."""
        if self.temporizador:
            self.temporizador.cancel()
        if self.pendiente:
            self.pendiente.cancel()
        for m in self._todo():
            await self.enviar(m)
        if self.bib.montaje:
            await self._montaje_cambiado(enviar=False)
        else:
            self._pieza_a_sw()
            if not self.sesion.candidatas:
                self._programar_lectura()

    async def recibir(self, m: dict) -> None:
        t = m.get("t")
        if m.get("hoja") and m["hoja"] != self.bib.id:
            return                                     # dibujado en una pieza que ya no es la abierta
        try:
            if t in ("nueva", "pieza_nueva", "pieza_abrir", "montaje_nuevo", "montaje_abrir", "renombrar", "borrar"):
                await self._biblioteca(t, m)
            elif self.bib.montaje:
                await self._en_montaje(t, m)
            else:
                antes = self.sesion.programa
                await self._en_pieza(t, m)
                if self.sesion.programa != antes:
                    await self.enviar(self.bib.mensaje())
        except ValueError as e:
            await self.enviar({"t": "estado", "texto": str(e)})
        self.bib.guardar()

    async def _biblioteca(self, t: str, m: dict) -> None:
        b = self.bib
        if t in ("nueva", "pieza_nueva"):
            s = self.sesion
            if b.montaje or s.programa.operaciones or s.trazos:       # una hoja en blanco ya es una pieza nueva
                b.guardar()
                b.nueva_pieza()
            await self._abierto()
        elif t == "pieza_abrir":
            b.guardar()
            if b.abrir_pieza(m.get("id"), bool(m.get("desde_montaje"))):
                await self._abierto()
        elif t == "montaje_nuevo":
            b.guardar()
            b.nuevo_montaje()
            await self._abierto()
        elif t == "montaje_abrir":
            b.guardar()
            if b.abrir_montaje(m.get("id")):
                await self._abierto()
        elif t == "renombrar":
            antes = b.renombrar(m.get("tipo"), m.get("id"), m.get("nombre", ""))
            x = (b.piezas if m["tipo"] == "pieza" else b.montajes)[m["id"]]
            await self.enviar(b.mensaje())
            if b.montaje:
                await self.enviar(self._montaje())
            if self.sw and x.archivo != antes:
                self._sw(self.sw.renombrar, antes, x.archivo, ".SLDPRT" if m["tipo"] == "pieza" else ".SLDASM")
        elif t == "borrar":
            abierta = b.id
            b.borrar(m.get("tipo"), m.get("id"))
            if b.id != abierta:
                await self._abierto()
            else:
                await self.enviar(b.mensaje())

    # ------------------------------------------------------------------ ensamblaje
    async def _en_montaje(self, t: str, m: dict) -> None:
        x, progs = self.bib.montaje, self.bib.programas()
        version = x.version
        if t == "poner":
            if not progs.get(m.get("pieza")) or not progs[m["pieza"]].operaciones:
                raise ValueError("Esa pieza todavía está vacía")
            x.poner(secrets.token_hex(4), m["pieza"], progs)
            await self.enviar(self.bib.mensaje())
        elif t == "mover":
            x.mover(m.get("id"), [float(v) for v in m["a"]], progs, m.get("libres"), float(m.get("iman", 3)))
        elif t == "girar" and m.get("eje") in ("X", "Y", "Z"):
            x.girar(m.get("id"), m["eje"], float(m.get("grados", 90)), progs)
        elif t == "quitar":
            x.quitar(m.get("id"))
            await self.enviar(self.bib.mensaje())
        elif t == "deshacer_montaje":
            # una pieza borrada de la biblioteca no vuelve: se salta hasta una colocación con piezas que existan
            while x.deshacer() and any(i.pieza not in progs for i in x.instancias):
                pass
            if any(i.pieza not in progs for i in x.instancias):
                x.instancias = tuple(i for i in x.instancias if i.pieza in progs)
            await self.enviar(self.bib.mensaje())
        else:
            return
        if x.version != version or t == "mover":        # al soltar, la tableta espera la posición con el imán
            await self._montaje_cambiado()

    async def _montaje_cambiado(self, enviar: bool = True) -> None:
        if enviar:
            await self.enviar(self._montaje())
        asyncio.ensure_future(self._unir())
        if self.sw:
            if self.pendiente:
                self.pendiente.cancel()
            self.pendiente = asyncio.get_running_loop().call_later(
                CALMA_S, lambda: asyncio.ensure_future(self._montaje_a_sw()))

    async def _unir(self) -> None:
        """Uniones, tornillería e interferencias de cómo están las piezas ahora (en un hilo: no frena el dedo)."""
        x = self.bib.montaje
        if x is None:
            return
        version, c = x.version, x.conjunto(self.bib.nombres(), self.bib.programas())
        try:
            datos = await asyncio.get_running_loop().run_in_executor(self.lector, analizar, c)
        except Exception:  # noqa: BLE001
            log.exception("uniones")
            return
        if self.bib.montaje is x and x.version == version:
            await self.enviar({"t": "uniones", "version": version, **datos})

    async def _montaje_a_sw(self) -> None:
        x = self.bib.montaje
        if x is None or not x.instancias:
            return
        progs, nombres, fichas = self.bib.programas(), self.bib.nombres(), self.bib.piezas
        c, version = x.conjunto(nombres, progs), x.version
        await self.enviar({"t": "sw", "ok": True, "texto": "SolidWorks: poniendo al día el ensamblaje…"})
        plan_ = await asyncio.get_running_loop().run_in_executor(self.lector, plan_ensamblaje, c, True)
        if self.bib.montaje is not x or x.version != version:
            return                                     # se ha movido algo mientras tanto: ya hay otro encargo
        piezas = {f"{nombres[i.pieza]}-{i.n}": (fichas[i.pieza].archivo, progs[i.pieza]) for i in x.instancias}
        await self._sw_y_avisar(self.sw.montaje, x.archivo, plan_, piezas)

    # ------------------------------------------------------------------ pieza
    def _pieza_a_sw(self) -> None:
        if self.sw:
            asyncio.ensure_future(self._llevar_a_sw(self.bib.id))

    async def _en_pieza(self, t: str, m: dict) -> None:
        s = self.sesion
        if t == "stroke" and m.get("croquis"):
            s.trazo_croquis(m.get("id", ""), [p[:2] for p in m.get("points", [])])
            await self.enviar(s.mensaje_perfil())
            self._programar_lectura()
        elif t == "cara":
            if not s.abrir_croquis(int(m.get("i", -1)), m.get("version")):
                await self.enviar({"t": "estado", "texto": "Esa cara ya no está: toca otra vez"})
            await self.enviar({"t": "propuesta", "id": None})
            await self.enviar(s.mensaje_croquis())
            await self.enviar(s.mensaje_perfil())
        elif t == "literal":
            fuera = bool(s.croquis and s.croquis.fuera)
            s.poner_literal(m.get("literal"))
            if not (fuera and s.croquis.fuera):        # empujando, la profundidad puesta se conserva
                await self.enviar(s.mensaje_croquis())
            if s.croquis and s.croquis.trazos and not fuera:
                await self.enviar({"t": "estado", "texto": "" if s.croquis.perfil else "Todavía no veo un contorno cerrado"})
            await self.enviar(s.mensaje_perfil())
        elif t == "salir_cara":
            if not s.salir_de_cara():
                await self.enviar({"t": "estado", "texto": "No veo un contorno cerrado: ciérralo, o pulsa Salir otra vez para borrarlo"})
                return
            await self.enviar(s.mensaje_croquis())
            await self.enviar(s.mensaje_perfil())
            self._programar_lectura()
        elif t == "si_perfil":
            if m.get("id") != s.mensaje_perfil()["id"]:
                return                                 # doble toque o perfil que ya cambió
            try:
                op = s.confirmar_perfil(m.get("modo"), m.get("distancia"))
            except Exception as e:  # noqa: BLE001 — también lo que el núcleo no pueda construir
                if not isinstance(e, ValueError):
                    log.exception("perfil")
                texto = str(e) if isinstance(e, ValueError) else "No he podido construir esa operación"
                await self.enviar({"t": "estado", "texto": texto})
                await self.enviar(s.mensaje_perfil())
                return
            await self.enviar(s.mensaje_pieza())
            await self.enviar(s.mensaje_croquis())
            await self.enviar(s.mensaje_perfil())
            await self.enviar({"t": "estado", "texto": f"✓ {describir(op)}"})
            self._pieza_a_sw()
            self._programar_lectura(0)
        elif t == "no_perfil":
            if s.croquis:
                s.croquis.gastar()
                if not s.croquis.trazos:
                    s.cerrar_croquis()
                else:
                    s.croquis.fuera = False
                await self.enviar(s.mensaje_croquis())
                await self.enviar(s.mensaje_perfil())
                self._programar_lectura(0)
        elif t == "stroke":
            s.trazo(m.get("id", ""), [p[:2] for p in m.get("points", [])])
            await self.enviar({"t": "propuesta", "id": None})
            self._programar_lectura()
        elif t == "si":
            op = s.confirmar()
            if op is None:
                return
            await self.enviar(s.mensaje_pieza())
            await self.enviar({"t": "propuesta", "id": None})
            await self.enviar({"t": "estado", "texto": f"✓ {describir(op)}"})
            self._pieza_a_sw()
            self._programar_lectura(0)                # puede quedar otra operación por leer
        elif t == "no":
            s.rechazar()
            if not s.candidatas:
                await self.enviar({"t": "estado", "texto": "No tengo otra lectura: sigue dibujando o corrige"})
            await self.enviar(s.mensaje_propuesta())
        elif t == "deshacer_trazo" and s.croquis:
            if s.croquis.trazos:
                s.croquis.trazos.pop()
                s.croquis.perfil, s.croquis.fuera = None, False
                await self.enviar(s.mensaje_croquis())
                await self.enviar(s.mensaje_perfil())
                self._programar_lectura()
        elif t == "deshacer_trazo":
            if s.deshacer_trazo():
                await self.enviar(s.mensaje_pieza())
                await self.enviar({"t": "propuesta", "id": None})
                self._programar_lectura()
        elif t == "deshacer_operacion":
            if s.deshacer_operacion() is not None:
                await self.enviar(s.mensaje_pieza())
                await self.enviar(s.mensaje_croquis())
                await self.enviar(s.mensaje_perfil())
                self._pieza_a_sw()
                self._programar_lectura()

    async def _llevar_a_sw(self, pid: str) -> None:
        """La pieza, tal como está ahora, a su archivo de SolidWorks. Si SolidWorks no puede hacer una operación, se quita
        también del programa: las dos piezas deben ser la misma (prueba real 23/12: un saliente fallido dejó SolidWorks y
        el programa distintos). Si el fallo es otro (SolidWorks cerrado), la pieza no se toca: se pondrá al día después."""
        f = self.bib.piezas.get(pid)
        if f is None:
            return
        s, programa = f.sesion, f.sesion.programa
        try:
            await self.enviar({"t": "sw", "ok": True, "texto": await self.sw.pieza(f.archivo, programa)})
        except FalloOperacion as e:
            log.exception("SolidWorks")
            hasta = programa.operaciones[:e.i + 1]
            texto = f"SolidWorks no pudo hacer «{describir(hasta[-1])}»"
            if s.programa.operaciones[:e.i + 1] == hasta:
                while len(s.programa.operaciones) > e.i:
                    s.deshacer_operacion()
                texto += ": la he quitado también aquí. Prueba a dibujarla de otra forma."
                self.bib.guardar(pid)
                await self.enviar(self.bib.mensaje())
                if self.bib.tipo == "pieza" and self.bib.id == pid:
                    await self.enviar(s.mensaje_pieza())
                    await self.enviar(s.mensaje_croquis())
                    await self.enviar(s.mensaje_perfil())
                    self._programar_lectura()
            await self.enviar({"t": "sw", "ok": False, "texto": texto})
            await self.enviar({"t": "estado", "texto": texto})
        except Exception as e:  # noqa: BLE001
            log.exception("SolidWorks")
            await self.enviar({"t": "sw", "ok": False, "texto": f"SolidWorks: {e}"})

    def _sw(self, f, *a) -> None:
        """Encarga el trabajo a SolidWorks sin esperar: se siguen recibiendo trazos. El hilo de SolidWorks
        es uno solo, así que las operaciones se hacen en el orden de las ✓."""
        asyncio.ensure_future(self._sw_y_avisar(f, *a))

    async def _sw_y_avisar(self, f, *a) -> None:
        try:
            await self.enviar({"t": "sw", "ok": True, "texto": await f(*a)})
        except Exception as e:  # noqa: BLE001 — se avisa en la tableta y se sigue dibujando
            log.exception("SolidWorks")
            await self.enviar({"t": "sw", "ok": False, "texto": f"SolidWorks: {e}"})

    # ------------------------------------------------------------------ lectura en las pausas
    def _programar_lectura(self, espera: float = PAUSA_S) -> None:
        if self.temporizador:
            self.temporizador.cancel()
        bucle = asyncio.get_running_loop()
        self.temporizador = bucle.call_later(espera, lambda: asyncio.ensure_future(self._leer()))

    async def _leer(self) -> None:
        if self.bib.tipo == "pieza" and self.sesion.croquis:
            cr = self.sesion.croquis
            if cr.fuera:
                return                                # se está empujando: el perfil ya está leído
            if cr.trazos:
                await self.enviar({"t": "estado", "texto": "" if cr.leer() else "Todavía no veo un contorno cerrado"})
            await self.enviar(self.sesion.mensaje_perfil())
            return
        s = self.sesion
        foto = s.foto() if self.bib.tipo == "pieza" else None
        if foto is None:
            return
        await self.enviar({"t": "estado", "texto": "Leyendo…"})
        t0 = time.perf_counter()
        try:
            cands = await asyncio.get_running_loop().run_in_executor(self.lector, Sesion.leer, foto)
        except Exception as e:  # noqa: BLE001
            log.exception("lectura")
            await self.enviar({"t": "estado", "texto": f"Error al leer: {e}"})
            return
        if s is not self.sesion or self.bib.tipo != "pieza" or not s.recibir_lectura(foto, cands):
            return                                    # llegó otro trazo mientras se leía: ya habrá otra lectura
        ms = round(1000 * (time.perf_counter() - t0))
        await self.enviar({"t": "estado", "texto": f"Lectura en {ms} ms" if cands else "Nada nuevo que leer"})
        await self.enviar(s.mensaje_propuesta())

    # ------------------------------------------------------------------ arranque
    async def correr(self, host: str, puerto: int) -> None:
        from websockets.asyncio.server import serve
        async with serve(self.handler, host, puerto, process_request=self.process_request,
                         max_size=2 ** 22) as srv:
            puerto = srv.sockets[0].getsockname()[1]
            print("\ncodesign · tableta lista. Abre en Safari del iPad (misma Wi-Fi que este PC):")
            for ip in direcciones_lan() or ["<IP-de-este-PC>"]:
                print(f"   http://{ip}:{puerto}/?k={self.token}")
            print(f"   (en este PC: http://localhost:{puerto}/?k={self.token})")
            print(f"   SolidWorks: {'sí' if self.sw else 'no'}\n", flush=True)
            if self.sw:
                await self._abierto()
            await asyncio.Future()


def main() -> None:
    import sys
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--puerto", type=int, default=8765)
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--token", help="token fijo (por defecto, uno aleatorio en cada arranque)")
    ap.add_argument("--sin-solidworks", action="store_true")
    ap.add_argument("--sin-grabar", action="store_true", help="no graba lo que manda la tableta en sesiones/")
    ap.add_argument("--datos", type=Path, default=DATOS, help="carpeta de las piezas y los ensamblajes")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    srv = Servidor(a.token or secrets.token_urlsafe(6), solidworks=not a.sin_solidworks, grabar=not a.sin_grabar,
                   datos=a.datos.resolve())
    try:
        asyncio.run(srv.correr(a.host, a.puerto))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
