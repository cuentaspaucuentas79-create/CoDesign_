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


def _cara(comp, sel: Selector):
    """La cara del componente que cumple el selector (espacio de la pieza)."""
    p, d = np.asarray(sel.punto, float) * MM, np.asarray(sel.direccion, float)
    for f in _caras(comp):
        s = _t(f.GetSurface(), "ISurface")
        if sel.tipo == "plano" and s.IsPlane():
            q = np.array(s.PlaneParams, float)
            n = np.array(f.Normal, float)   # normal de la cara hacia fuera (la de la superficie puede ir al revés)
            n /= np.linalg.norm(n)
            if np.allclose(n, d, atol=1e-6) and abs((p - q[3:6]) @ n) < TOL_M:
                # que el punto esté dentro de la cara (las caras coplanares de una pieza se distinguen así)
                caja = np.array(f.GetBox(), float).reshape(2, 3)
                if np.all(p >= caja.min(0) - TOL_M) and np.all(p <= caja.max(0) + TOL_M):
                    return f
        elif sel.tipo == "cilindro" and s.IsCylinder():
            q = np.array(s.CylinderParams, float)
            eje = q[3:6] / np.linalg.norm(q[3:6])
            lateral = (p - q[:3]) - ((p - q[:3]) @ eje) * eje
            if abs(abs(eje @ d) - 1) < 1e-6 and np.linalg.norm(lateral) < TOL_M and abs(q[6] - sel.radio * MM) < TOL_M:
                return f
    raise RuntimeError(f"{comp.Name2}: no hay cara {sel}")


def _relacion(asm, doc, comps, r) -> None:
    doc.ClearSelection2(True)
    for nombre, sel in (r.a, r.b):
        if not _t(_cara(comps[nombre], sel), "IEntity").Select4(True, None):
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
    for r in plan.relaciones:
        _relacion(asm, doc, comps, r)
    doc.ForceRebuild3(False)
    err = doc.SaveAs3(os.path.join(carpeta, "Ensamblaje.SLDASM"), 0, SW_SAVE_SILENT)
    if err:
        raise RuntimeError(f"SolidWorks no guardó el ensamblaje (error {err})")
    return doc, comps, carpeta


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
