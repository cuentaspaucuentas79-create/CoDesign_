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
Graba cada sesión en sesiones/*.jsonl (fuera de git).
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

from .programa import Programa
from .tableta import ESCALA_ISO, REJILLA_MM, Sesion, describir

log = logging.getLogger(__name__)
RAIZ = Path(__file__).resolve().parents[2]
WEB = RAIZ / "tableta" / "web"
SESIONES = RAIZ / "sesiones"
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


class PuenteSW:
    """SolidWorks por COM en un hilo propio (COM es de un solo hilo). Una pieza por diseño."""

    def __init__(self) -> None:
        self.hilo = ThreadPoolExecutor(1, thread_name_prefix="solidworks", initializer=self._iniciar)
        self.app = self.doc = None
        self.n_ops = 0                               # operaciones en la pieza abierta

    @staticmethod
    def _iniciar() -> None:
        import pythoncom
        pythoncom.CoInitialize()

    async def _en_hilo(self, f, *a):
        return await asyncio.get_running_loop().run_in_executor(self.hilo, f, *a)

    def _anadir(self, programa: Programa) -> str:
        from . import solidworks_com as sw
        from .solidworks import plan
        if self.app is None:
            self.app = sw.conectar()
        if self.doc is None:
            self.doc = sw.nueva_pieza(self.app)
            sw.poner_ejes(self.doc)
        paso = plan(programa, y_arriba=True)[-1]       # Y arriba: se ve en SolidWorks como en la tableta
        sw.aplicar_paso(self.doc, paso)
        self.n_ops += 1
        self.doc.ForceRebuild3(False)
        sw.ver_isometrica(self.doc)
        v_sw, v = sw.volumen_mm3(self.doc), programa.compilar().volume
        igual = abs(v_sw - v) <= 1e-3 * max(v, 1.0)
        return f"{paso.nombre} en SolidWorks · {v_sw:,.0f} mm³ ({'coincide' if igual else f'núcleo {v:,.0f}'})".replace(",", ".")

    def _quitar(self) -> str:
        from . import solidworks_com as sw
        if self.doc is None or self.n_ops <= 0:
            return "Nada que quitar en SolidWorks"
        sw.quitar_ultima(self.doc)
        self.n_ops -= 1
        return "Última operación quitada en SolidWorks"

    def _nueva(self) -> str:
        """Pieza nueva preparada de antemano (con sus planos base localizados): la primera ✓ no espera."""
        from . import solidworks_com as sw
        self.app = self.app or sw.conectar()
        if self.doc is not None and self.n_ops == 0:
            return f"SolidWorks listo: {self.doc.GetTitle()}"
        self.doc, self.n_ops = sw.nueva_pieza(self.app), 0   # la anterior queda abierta en SolidWorks
        sw._plano_base(self.doc, 0)
        sw.poner_ejes(self.doc)
        sw.ver_isometrica(self.doc)
        return f"SolidWorks listo: {self.doc.GetTitle()}"

    async def anadir(self, programa): return await self._en_hilo(self._anadir, programa)
    async def quitar(self): return await self._en_hilo(self._quitar)
    async def nueva(self): return await self._en_hilo(self._nueva)


class Servidor:
    def __init__(self, token: str, solidworks: bool = True, grabar: bool = True) -> None:
        self.token, self.sesion = token, Sesion()
        self.id = secrets.token_hex(4)               # cambia en cada arranque: la tableta tira lo de antes
        self.sw = PuenteSW() if solidworks else None
        self.lector = ThreadPoolExecutor(1, thread_name_prefix="lectura")
        self.clientes: set = set()
        self.temporizador: asyncio.TimerHandle | None = None
        self.grabacion = None
        if grabar:
            SESIONES.mkdir(exist_ok=True)
            self.grabacion = open(SESIONES / time.strftime("sesion_%Y%m%d_%H%M%S.jsonl"), "a", encoding="utf8")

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
        if self.grabacion and m.get("t") != "pieza":       # la pieza se deduce de lo demás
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
                                  "solidworks": self.sw is not None, "servidor": self.id,
                                  "trazos": [[i, p.round(3).tolist()] for i, p in self.sesion.trazos]}))
        await ws.send(json.dumps(self.sesion.mensaje_pieza()))
        await ws.send(json.dumps(self.sesion.mensaje_propuesta()))
        await ws.send(json.dumps(self.sesion.mensaje_croquis()))
        await ws.send(json.dumps(self.sesion.mensaje_perfil()))
        try:
            async for crudo in ws:
                try:
                    m = json.loads(crudo)
                except ValueError:
                    continue
                self._grabar("in", m)
                await self.recibir(m)
        finally:
            self.clientes.discard(ws)

    async def recibir(self, m: dict) -> None:
        s, t = self.sesion, m.get("t")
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
            if s.croquis and s.croquis.trazos and s.croquis.perfil is None:
                await self.enviar({"t": "estado", "texto": "Todavía no veo un contorno cerrado"})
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
            if self.sw:
                asyncio.ensure_future(self._anadir_en_sw(s.programa))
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
            if self.sw:
                asyncio.ensure_future(self._anadir_en_sw(s.programa))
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
                if self.sw:
                    self._sw(self.sw.quitar)
                self._programar_lectura()
        elif t == "nueva":
            s.nueva()
            if self.sw:
                self._sw(self.sw.nueva)
            await self.enviar(s.mensaje_pieza())
            await self.enviar({"t": "propuesta", "id": None})
            await self.enviar(s.mensaje_croquis())
            await self.enviar(s.mensaje_perfil())

    async def _anadir_en_sw(self, programa: Programa) -> None:
        """Si SolidWorks no puede hacer la operación, se quita también del programa: las dos piezas deben ser
        la misma (prueba real 23/12: un saliente fallido dejó SolidWorks y el programa distintos)."""
        try:
            await self.enviar({"t": "sw", "ok": True, "texto": await self.sw.anadir(programa)})
        except Exception:  # noqa: BLE001
            log.exception("SolidWorks")
            s, op = self.sesion, programa.operaciones[-1]
            texto = f"SolidWorks no pudo hacer «{describir(op)}»"
            if s.programa.operaciones and s.programa.operaciones[-1] == op:
                s.deshacer_operacion()
                texto += ": la he quitado también aquí. Prueba a dibujarla de otra forma."
                await self.enviar(s.mensaje_pieza())
                await self.enviar(s.mensaje_croquis())
                await self.enviar(s.mensaje_perfil())
                self._programar_lectura()
            await self.enviar({"t": "sw", "ok": False, "texto": texto})
            await self.enviar({"t": "estado", "texto": texto})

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
        if self.sesion.croquis:
            cr = self.sesion.croquis
            if cr.fuera:
                return                                # se está empujando: el perfil ya está leído
            if cr.trazos and not cr.leer():
                await self.enviar({"t": "estado", "texto": "Todavía no veo un contorno cerrado"})
            await self.enviar(self.sesion.mensaje_perfil())
            return
        foto = self.sesion.foto()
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
        if not self.sesion.recibir_lectura(foto, cands):
            return                                    # llegó otro trazo mientras se leía: ya habrá otra lectura
        ms = round(1000 * (time.perf_counter() - t0))
        await self.enviar({"t": "estado", "texto": f"Lectura en {ms} ms" if cands else "Nada nuevo que leer"})
        await self.enviar(self.sesion.mensaje_propuesta())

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
                self._sw(self.sw.nueva)
            await asyncio.Future()


def main() -> None:
    import sys
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--puerto", type=int, default=8765)
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--token", help="token fijo (por defecto, uno aleatorio en cada arranque)")
    ap.add_argument("--sin-solidworks", action="store_true")
    ap.add_argument("--sin-grabar", action="store_true")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    srv = Servidor(a.token or secrets.token_urlsafe(6), solidworks=not a.sin_solidworks, grabar=not a.sin_grabar)
    try:
        asyncio.run(srv.correr(a.host, a.puerto))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
