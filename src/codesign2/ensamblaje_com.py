"""Ejecuta el plan de `ensamblaje.py` en un SolidWorks abierto, por COM (Windows, pywin32).

Cada componente se construye y se guarda en una carpeta nueva (un ensamblaje necesita archivos), se
inserta DESPLAZADO de su sitio y son las relaciones de posición las que lo llevan a su lugar: así la
prueba comprueba las relaciones, no solo la inserción. Las caras se buscan por geometría (plano por
normal y punto, cilindro por eje y radio) en el espacio de cada pieza, nunca por nombre.
"""
from __future__ import annotations

import os
import time

import numpy as np

from .ensamblaje import Componente, PlanEnsamblaje, Selector
from .solidworks_com import MM, _t, aplicar_paso, conectar, nueva_pieza, volumen_mm3
from .solidworks import plan as plan_pieza

SW_DEFAULT_TEMPLATE_ASSEMBLY = 9
SW_MATE_COINCIDENT, SW_MATE_CONCENTRIC = 0, 1
SW_ALIGN_ALIGNED, SW_ALIGN_ANTI, SW_ALIGN_CLOSEST = 0, 1, 2
SW_SAVE_SILENT = 1
TOL_M = 1e-5   # 0,01 mm


def _construir_componente(app, comp: Componente, carpeta: str) -> tuple[str, object]:
    doc = nueva_pieza(app)
    pasos = comp.pasos if comp.pasos is not None else plan_pieza(comp.programa)
    for paso in pasos:
        aplicar_paso(doc, paso)
    doc.ForceRebuild3(False)
    try:
        cpm = _t(doc.Extension, "IModelDocExtension").CustomPropertyManager("")
        cpm.Add3("Designacion", 30, comp.designacion, 2)
    except Exception:  # noqa: BLE001 — una propiedad no debe parar el ensamblaje
        pass
    ruta = os.path.join(carpeta, f"{comp.nombre}.SLDPRT")
    err = doc.SaveAs3(ruta, 0, SW_SAVE_SILENT)
    if err:
        raise RuntimeError(f"{comp.nombre}: SolidWorks no guardó la pieza (error {err})")
    return ruta, doc


def _transform(comp) -> tuple[np.ndarray, np.ndarray]:
    """Rotación (filas = ejes de la pieza en el ensamblaje) y traslación (m) del componente."""
    d = np.array(_t(comp.Transform2, "IMathTransform").ArrayData, float)
    return d[:9].reshape(3, 3), d[9:12]


def _caras(comp):
    cuerpo = _t(comp.GetBody(), "IBody2")
    if cuerpo is None:
        raise RuntimeError(f"{comp.Name2}: el componente no tiene cuerpo")
    return [_t(f, "IFace2") for f in (cuerpo.GetFaces() or ())]


def _medir(f) -> tuple | None:
    """Lo que hace falta para reconocer una cara: ("plano", punto, normal, caja) o ("cilindro", punto, eje, radio)."""
    s = _t(f.GetSurface(), "ISurface")
    if s.IsPlane():
        n = np.array(f.Normal, float)       # normal de la cara hacia fuera (la de la superficie puede ir al revés)
        caja = np.array(f.GetBox(), float).reshape(2, 3)
        return "plano", np.array(s.PlaneParams, float)[3:6], n / np.linalg.norm(n), (caja.min(0), caja.max(0))
    if s.IsCylinder():
        q = np.array(s.CylinderParams, float)
        return "cilindro", q[:3], q[3:6] / np.linalg.norm(q[3:6]), q[6]
    return None


def _es(m: tuple | None, sel: Selector) -> bool:
    if m is None or m[0] != sel.tipo:
        return False
    p, d = np.asarray(sel.punto, float) * MM, np.asarray(sel.direccion, float)
    _, q, n, extra = m
    if sel.tipo == "plano":                 # y que el punto esté dentro: así se distinguen las caras coplanares
        return np.allclose(n, d, atol=1e-6) and abs((p - q) @ n) < TOL_M \
            and bool(np.all(p >= extra[0] - TOL_M) and np.all(p <= extra[1] + TOL_M))
    lateral = (p - q) - ((p - q) @ n) * n
    return abs(abs(n @ d) - 1) < 1e-6 and np.linalg.norm(lateral) < TOL_M and abs(extra - sel.radio * MM) < TOL_M


class Caras:
    """Las caras de los componentes, medidas una vez por archivo: medir una cuesta ~0,1 s por COM y las copias de una
    pieza tienen las mismas, en el mismo orden (si no fuera así, `comparar` lo diría: la pieza acabaría en otro sitio)."""

    def __init__(self) -> None:
        self.de: dict[str, list] = {}
        self.medidas: dict[str, list] = {}

    def buscar(self, comp, sel: Selector):
        """La cara del componente que cumple el selector (espacio de la pieza)."""
        nombre, ruta = comp.Name2, comp.GetPathName()
        if nombre not in self.de:
            self.de[nombre] = _caras(comp)
        if ruta not in self.medidas:
            self.medidas[ruta] = [_medir(f) for f in self.de[nombre]]
        for f, m in zip(self.de[nombre], self.medidas[ruta]):
            if _es(m, sel):
                return f
        raise RuntimeError(f"{nombre}: no hay cara {sel}")


def _relacion(asm, doc, comps, r, caras: Caras) -> None:
    doc.ClearSelection2(True)
    for nombre, sel in (r.a, r.b):
        if not _t(caras.buscar(comps[nombre], sel), "IEntity").Select4(True, None):
            raise RuntimeError(f"no se pudo seleccionar la cara de {nombre} ({r.motivo})")
    if r.tipo == "coincidente":
        tipo, alin = SW_MATE_COINCIDENT, SW_ALIGN_ANTI
    else:
        tipo, alin = SW_MATE_CONCENTRIC, SW_ALIGN_CLOSEST
    res = asm.AddMate5(tipo, alin, False, 0, 0, 0, 0, 0, 0, 0, 0, False, r.bloquear_giro, 0)
    mate, err = res if isinstance(res, tuple) else (res, 0)
    doc.ClearSelection2(True)
    if mate is None or err not in (0, 1):   # 1 = swAddMateError_NoError
        raise RuntimeError(f"SolidWorks no creó la relación «{r.motivo}» (error {err})")


def construir(plan: PlanEnsamblaje, carpeta: str | None = None, app=None, desplazar: float = 60.0):
    """Construye piezas, ensamblaje y relaciones. Devuelve (documento, componentes por nombre, carpeta)."""
    app = app or conectar()
    carpeta = carpeta or os.path.join(os.environ.get("TEMP", "."), "codesign2_ensamblaje",
                                      time.strftime("%Y%m%d_%H%M%S"))
    os.makedirs(carpeta, exist_ok=True)
    rutas, docs = {}, {}
    for comp in plan.componentes:
        rutas[comp.nombre], docs[comp.nombre] = _construir_componente(app, comp, carpeta)

    doc = _t(app.NewDocument(app.GetUserPreferenceStringValue(SW_DEFAULT_TEMPLATE_ASSEMBLY), 0, 0, 0), "IModelDoc2")
    if doc is None:
        raise RuntimeError("SolidWorks no creó el ensamblaje (¿plantilla por defecto?)")
    asm = _t(doc, "IAssemblyDoc")
    comps = {}
    for i, comp in enumerate(plan.componentes):
        # la pieza fija (y las que no tienen relaciones) en su sitio; el resto, desplazado
        quieta = comp.nombre == plan.fija or comp.nombre in plan.fijas_extra
        x = 0.0 if quieta else desplazar * (1 + i % 4)
        z = 0.0 if quieta else desplazar * (1 + i // 4)
        c = _t(asm.AddComponent5(rutas[comp.nombre], 0, "", False, "", x * MM, 0.0, z * MM), "IComponent2")
        if c is None:
            raise RuntimeError(f"{comp.nombre}: SolidWorks no insertó el componente")
        comps[comp.nombre] = c
        if quieta:
            # AddComponent5 pone en (x, y, z) el centro de la caja de la pieza, no su origen: se coloca a mano
            ident = [1.0, 0, 0, 0, 1.0, 0, 0, 0, 1.0, 0, 0, 0, 1.0, 0, 0, 0]
            c.Transform2 = _t(app.GetMathUtility(), "IMathUtility").CreateTransform(ident)
            doc.ClearSelection2(True)
            c.Select4(False, None, False)
            asm.FixComponent()
    for nombre, d in docs.items():   # las piezas ya están en el ensamblaje: se cierran sus ventanas
        app.CloseDoc(d.GetTitle())
    caras = Caras()
    for r in plan.relaciones:
        _relacion(asm, doc, comps, r, caras)
    doc.ForceRebuild3(False)
    err = doc.SaveAs3(os.path.join(carpeta, "Ensamblaje.SLDASM"), 0, SW_SAVE_SILENT)
    if err:
        raise RuntimeError(f"SolidWorks no guardó el ensamblaje (error {err})")
    return doc, comps, carpeta


# ---------------------------------------------------------------- el ensamblaje vivo de la tableta
def nuevo(app):
    doc = _t(app.NewDocument(app.GetUserPreferenceStringValue(SW_DEFAULT_TEMPLATE_ASSEMBLY), 0, 0, 0), "IModelDoc2")
    if doc is None:
        raise RuntimeError("SolidWorks no creó el ensamblaje (¿plantilla por defecto?)")
    return doc


def _componentes(doc) -> dict:
    return {c.Name2: c for c in (_t(x, "IComponent2") for x in (_t(doc, "IAssemblyDoc").GetComponents(True) or ()))}


def _borrar_seleccion(doc) -> None:
    if not _t(doc.Extension, "IModelDocExtension").DeleteSelection2(0):
        raise RuntimeError("SolidWorks no borró lo seleccionado en el ensamblaje")
    doc.ClearSelection2(True)


def quitar_relaciones(doc) -> None:
    feat = _t(doc.FirstFeature(), "IFeature")
    while feat is not None and feat.GetTypeName2() != "MateGroup":
        feat = _t(feat.GetNextFeature(), "IFeature")
    doc.ClearSelection2(True)
    sub, n = _t(feat.GetFirstSubFeature(), "IFeature") if feat is not None else None, 0
    while sub is not None:
        n += bool(sub.Select2(True, 0))
        sub = _t(sub.GetNextSubFeature(), "IFeature")
    if n:
        _borrar_seleccion(doc)


def _colocar(app, doc, comp, pose, fijar: bool) -> None:
    asm = _t(doc, "IAssemblyDoc")
    doc.ClearSelection2(True)
    comp.Select4(False, None, False)
    asm.UnfixComponent()
    # SolidWorks guarda los ejes de la pieza por filas: la traspuesta de r
    # (hace falta el VARIANT: con una lista de Python CreateTransform devuelve la identidad sin avisar; probado en 2020 SP5)
    import pythoncom
    from win32com.client import VARIANT
    datos = VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_R8,
                    [*pose.rot.T.ravel().tolist(), *(x * MM for x in pose.t), 1.0, 0.0, 0.0, 0.0])
    comp.Transform2 = _t(app.GetMathUtility(), "IMathUtility").CreateTransform(datos)
    if fijar:
        doc.ClearSelection2(True)
        comp.Select4(False, None, False)
        asm.FixComponent()
    doc.ClearSelection2(True)


def sincronizar(app, doc, plan: PlanEnsamblaje, rutas: dict[str, str], mapa: dict[str, str]) -> dict[str, str]:
    """Deja el ensamblaje como dice el plan, reaprovechando los componentes que ya están. `mapa`: nombre del plan →
    nombre del componente en SolidWorks. Las relaciones se rehacen todas; las piezas ya están en su sitio al ponerlas."""
    asm, hay = _t(doc, "IAssemblyDoc"), _componentes(doc)
    igual = {n: s for n, s in mapa.items() if n in rutas and s in hay
             and os.path.normcase(hay[s].GetPathName()) == os.path.normcase(rutas[n])}
    sobran = [c for s, c in hay.items() if s in set(mapa.values()) - set(igual.values())]    # lo puesto a mano no se toca
    if sobran:
        doc.ClearSelection2(True)
        for c in sobran:
            c.Select4(True, None, False)
        _borrar_seleccion(doc)
    comps = {n: hay[s] for n, s in igual.items()}
    for c in plan.componentes:
        if c.nombre not in comps:
            nueva = _t(asm.AddComponent5(rutas[c.nombre], 0, "", False, "", 0.0, 0.0, 0.0), "IComponent2")
            if nueva is None:
                raise RuntimeError(f"{c.nombre}: SolidWorks no insertó el componente")
            comps[c.nombre] = nueva
    for c in plan.componentes:
        _colocar(app, doc, comps[c.nombre], c.pose(), c.nombre == plan.fija or c.nombre in plan.fijas_extra)
    caras = Caras()
    for r in plan.relaciones:
        _relacion(asm, doc, comps, r, caras)
    doc.ForceRebuild3(False)
    return {n: c.Name2 for n, c in comps.items()}


def comparar(doc, plan: PlanEnsamblaje, mapa: dict[str, str]) -> tuple[float, float]:
    """Lo que más se aparta SolidWorks del plan: (mm, contando el giro a 100 mm del origen; volumen relativo)."""
    hay, peor_mm, peor_vol, volumen = _componentes(doc), 0.0, 0.0, {}
    for c in plan.componentes:
        comp, pose = hay[mapa[c.nombre]], c.pose()
        rot, tras = _transform(comp)
        giro = np.abs(rot[2] - pose.rot[:, 2]) if c.r is None else np.abs(rot.T - pose.rot)    # un tornillo puede girar
        peor_mm = max(peor_mm, float(np.abs(tras / MM - pose.t).max()), 100 * float(giro.max()))
        ruta = comp.GetPathName()
        if ruta not in volumen:
            volumen[ruta] = volumen_componente(comp)
        peor_vol = max(peor_vol, abs(volumen[ruta] - c.volumen_mm3) / c.volumen_mm3)
    return peor_mm, peor_vol


# ---------------------------------------------------------------- comprobaciones
def posicion(comp) -> tuple[np.ndarray, np.ndarray]:
    """Origen (mm) y dirección del +Z de la pieza en el ensamblaje."""
    rot, tras = _transform(comp)
    return tras / MM, rot[2]


def volumen_componente(comp) -> float:
    return volumen_mm3(_t(comp.GetModelDoc2(), "IModelDoc2"))


def interferencias(doc) -> int:
    asm = _t(doc, "IAssemblyDoc")
    mgr = _t(asm.InterferenceDetectionManager, "IInterferenceDetectionMgr")
    mgr.TreatCoincidenceAsInterference = False
    mgr.TreatSubAssembliesAsComponents = True
    mgr.IncludeMultibodyPartInterferences = False
    try:
        return int(mgr.GetInterferenceCount())
    finally:
        mgr.Done()
