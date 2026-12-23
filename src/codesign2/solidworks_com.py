"""Ejecuta el plan de `solidworks.py` en un SolidWorks abierto, por COM (Windows, pywin32).

Recetas COM heredadas del adaptador de codesign (probadas en SolidWorks 2020 SP5):
FeatureExtrusion3 de 23 argumentos y FeatureCut4 de 27, planos base buscados por posición
(el nombre depende del idioma), todo en metros. Se ata a un SolidWorks YA ABIERTO; nunca lanza uno.

Dos detalles probados en el SolidWorks 2020 SP5 de Pau (20/12/2026):
- SolidWorks se registra en la ROT como "SolidWorks_PID_<pid>", no como "SldWorks.Application":
  GetActiveObject no lo encuentra. Se busca por ese prefijo (o por SOLIDWORKS_PID si hay varios).
- Hace falta ENLACE TEMPRANO: con Dispatch dinámico, `FirstFeature()` falla con "No se ha encontrado
  el miembro". Cada objeto se envuelve en su interfaz con `_t(obj, "IModelDoc2")`.

Importante: si el servidor MCP de SolidWorks está abierto, ya es un cliente COM. Para esta prueba,
ciérralo o usa una sesión de SolidWorks sin el panel.
"""
from __future__ import annotations

import os

from .programa import Programa
from .solidworks import PasoSW, plan

MM = 0.001
SW_DEFAULT_TEMPLATE_PART = 8
SW_END_COND_BLIND = 0
SW_START_SKETCH_PLANE = 0
SW_START_OFFSET = 3
SLDWORKS_TLB_GUID = "{83A33D31-27C5-11CE-BFD4-00400513BB57}"
ROT_PREFIX = "SolidWorks_PID_"

_tipos = None   # módulo de la biblioteca de tipos de SolidWorks (gencache), cargado al conectar


def _t(obj, interfaz: str):
    """`obj` enlazado en temprano a `interfaz` (IModelDoc2, IFeature...). Sin biblioteca, tal cual."""
    if obj is None or _tipos is None:
        return obj
    return getattr(_tipos, interfaz)(getattr(obj, "_oleobj_", obj))


def conectar(pid: int | None = None):
    """El SolidWorks abierto, enlazado en temprano. Nunca lanza uno nuevo; falla si no hay ninguno."""
    global _tipos
    import pythoncom  # pywin32: solo en Windows
    import win32com.client
    from win32com.client import gencache

    rot, ctx = pythoncom.GetRunningObjectTable(), pythoncom.CreateBindCtx(0)
    abiertos = {}
    for moniker in rot.EnumRunning():
        try:
            nombre = moniker.GetDisplayName(ctx, None)
        except pythoncom.com_error:
            continue
        if nombre.startswith(ROT_PREFIX) and nombre[len(ROT_PREFIX):].isdigit():
            abiertos[int(nombre[len(ROT_PREFIX):])] = moniker
    if not abiertos:
        raise RuntimeError("No hay ningún SolidWorks abierto: ábrelo y vuelve a probar.")
    pid = pid or (int(os.environ["SOLIDWORKS_PID"]) if os.environ.get("SOLIDWORKS_PID") else None)
    if pid is None:
        if len(abiertos) > 1:
            raise RuntimeError(f"Hay varios SolidWorks abiertos {sorted(abiertos)}: indica SOLIDWORKS_PID.")
        pid = next(iter(abiertos))
    if pid not in abiertos:
        raise RuntimeError(f"No hay ningún SolidWorks con PID {pid}. Abiertos: {sorted(abiertos)}")
    crudo = rot.GetObject(abiertos[pid]).QueryInterface(pythoncom.IID_IDispatch)
    revision = str(win32com.client.Dispatch(crudo).RevisionNumber)   # dinámico: es una propiedad
    _tipos = gencache.EnsureModule(SLDWORKS_TLB_GUID, 0, int(revision.split(".")[0]), 0)
    if _tipos is None:
        raise RuntimeError(f"No se pudo cargar la biblioteca de tipos de SolidWorks {revision}")
    global _app
    _app = _t(crudo, "ISldWorks")
    return _app


def nueva_pieza(app):
    plantilla = app.GetUserPreferenceStringValue(SW_DEFAULT_TEMPLATE_PART)
    doc = _t(app.NewDocument(plantilla, 0, 0, 0), "IModelDoc2")
    if doc is None:
        raise RuntimeError("SolidWorks no creó la pieza (¿plantilla por defecto?)")
    _PLANOS.pop(id(doc), None)      # Python reutiliza los id: podían ser los planos de una pieza anterior
    return doc


NOMBRE_EJES = "CoDesign 0,0,0"


def poner_ejes(doc) -> None:
    """Sistema de coordenadas visible en el origen de la pieza, el mismo que dibuja la tableta. Sin nada
    seleccionado SolidWorks lo pone en (0, 0, 0) con sus propios X, Y, Z (probado en 2020 SP5)."""
    doc.ClearSelection2(True)
    ejes = _t(_t(doc.FeatureManager, "IFeatureManager").InsertCoordinateSystem(False, False, False), "IFeature")
    if ejes is not None:
        ejes.Name = NOMBRE_EJES
    doc.ClearSelection2(True)


def vertices_mm(doc) -> list[tuple[float, float, float]]:
    """Vértices del sólido en las coordenadas de SolidWorks (para comprobar)."""
    cuerpos = _t(doc, "IPartDoc").GetBodies2(0, True) or ()
    return [tuple(1000 * x for x in _t(v, "IVertex").GetPoint())
            for c in cuerpos for v in (_t(c, "IBody2").GetVertices() or ())]


_PLANOS: dict[int, list] = {}   # id del documento → sus tres planos base (buscarlos cuesta ~1 s por COM)


def _plano_base(doc, n: int):
    planos = _PLANOS.get(id(doc))
    if planos is None:
        planos = []
        feat = _t(doc.FirstFeature(), "IFeature")
        while feat is not None and len(planos) < 3:
            if feat.GetTypeName2() == "RefPlane":
                planos.append(feat)
            feat = _t(feat.GetNextFeature(), "IFeature")
        if len(planos) < 3:
            raise RuntimeError("No se encontraron los planos base")
        _PLANOS[id(doc)] = planos
    return planos[n]


# Enganches e inferencias del croquis (swUserPreferenceToggle_e, leídos de la biblioteca de constantes de
# SolidWorks 2020). Con ellos SolidWorks mueve una esquina a < 0,5 mm de un eje o arista hasta él: probado
# 20/12, una base a 0,35 mm del eje salió +0,9 % de volumen y una cajera a 0,24 mm del suelo, −0,6 %.
# AddToDB solo no basta. Se apagan mientras se dibuja el croquis y se dejan como estaban.
ENGANCHES = (9, 60, 95, 249, *range(266, 278))
_app = None   # el SolidWorks conectado (para las preferencias)


def _sin_enganches(f):
    if _app is None:
        return f()
    antes = {n: _app.GetUserPreferenceToggle(n) for n in ENGANCHES}
    try:
        for n in ENGANCHES:
            _app.SetUserPreferenceToggle(n, False)
        return f()
    finally:
        for n, v in antes.items():
            _app.SetUserPreferenceToggle(n, v)


def _croquis(doc, paso: PasoSW):
    return _sin_enganches(lambda: _croquis_(doc, paso))


def _lazos(sm, lazos):
    """Dibuja contornos y agujeros. Devuelve None si SolidWorks no hizo alguno de los tramos."""
    import pythoncom
    from win32com.client import VARIANT
    seg = None
    for lazo in lazos:
        for tipo, *q in lazo:
            if tipo == "C":
                (x, y), r = q
                seg = sm.CreateCircleByRadius(x * MM, y * MM, 0, r * MM)
            else:
                p = [(x * MM, y * MM, 0.0) for x, y in q]
                if tipo == "L":
                    seg = sm.CreateLine(*p[0], *p[1])
                elif tipo == "A":
                    seg = sm.Create3PointArc(*p[0], *p[2], *p[1])           # principio, final, punto intermedio
                else:
                    datos = VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_R8, [v for t in p for v in t])
                    seg = sm.CreateSpline2(datos, False)
            if seg is None:
                return None
    return seg


def _croquis_(doc, paso: PasoSW):
    doc.ClearSelection2(True)
    _plano_base(doc, paso.plano).Select2(False, 0)
    sm = _t(doc.SketchManager, "ISketchManager")
    sm.InsertSketch(True)
    sm.AddToDB = True
    c = paso.croquis
    if c["tipo"] == "rect":
        seg = sm.CreateCornerRectangle(c["x1"] * MM, c["y1"] * MM, 0, c["x2"] * MM, c["y2"] * MM, 0)
    elif c["tipo"] == "hex":   # hexágono por entrecaras s: el segundo punto es un VÉRTICE, a s/√3 del centro
        r = c["s"] / 3 ** 0.5    # (probado en SolidWorks 2020 SP5: con s/2 sale el hexágono inscrito en Ø s)
        seg = sm.CreatePolygon(c["x"] * MM, c["y"] * MM, 0, (c["x"] + r) * MM, c["y"] * MM, 0, 6, True)
    elif c["tipo"] == "contorno":
        seg = _lazos(sm, c["lazos"])
    else:
        seg = sm.CreateCircleByRadius(c["x"] * MM, c["y"] * MM, 0, c["r"] * MM)
    sm.AddToDB = False
    if seg is None:
        raise RuntimeError(f"{paso.nombre}: SolidWorks no dibujó el croquis")
    sm.InsertSketch(True)
    feat = _t(doc.FeatureByPositionReverse(0), "IFeature")   # el croquis recién cerrado
    doc.ClearSelection2(True)
    feat.Select2(False, 0)
    return feat


def aplicar_paso(doc, paso: PasoSW) -> None:
    _croquis(doc, paso)
    fm = _t(doc.FeatureManager, "IFeatureManager")
    d = paso.desplazamiento * MM
    inicio = (SW_START_OFFSET if d else SW_START_SKETCH_PLANE, abs(d), d < 0)
    if paso.operacion == "extrusion":
        feat = fm.FeatureExtrusion3(
            True, False, not paso.hacia_normal,      # Sd: una dirección; Flip: no; Dir invierte el sentido
            SW_END_COND_BLIND, 0, paso.profundidad * MM, 0.0,
            False, False, False, False, 0.0, 0.0,
            False, False, False, False,
            True, True, True,                        # Merge, UseFeatScope, UseAutoSelect
            *inicio)
        feat = _t(feat, "IFeature")
    else:
        feat = fm.FeatureCut4(
            True, False, paso.hacia_normal,          # en el adaptador antiguo: sin Dir corta hacia -normal
            SW_END_COND_BLIND, SW_END_COND_BLIND, paso.profundidad * MM, 0.0,
            False, False, False, False, 0.0, 0.0, False, False, False, False, False,
            True, True, False, False, False,
            *inicio, False)
        feat = _t(feat, "IFeature")
    doc.ClearSelection2(True)
    if feat is None:
        ultimo = _t(doc.FeatureByPositionReverse(0), "IFeature")    # no dejar el croquis suelto en el árbol
        if ultimo is not None and ultimo.GetTypeName2() == "ProfileFeature" and ultimo.Select2(False, 0):
            _t(doc.Extension, "IModelDocExtension").DeleteSelection2(0)
            doc.ClearSelection2(True)
        raise RuntimeError(f"{paso.nombre}: SolidWorks no creó la operación (¿hay material donde cortar?)")
    try:
        feat.Name = paso.nombre
    except Exception:  # noqa: BLE001 — un nombre repetido no debe parar la pieza
        pass


def quitar_ultima(doc) -> None:
    """Borra la última operación del árbol con su croquis (deshacer desde la tableta)."""
    feat = _t(doc.FeatureByPositionReverse(0), "IFeature")
    doc.ClearSelection2(True)
    if feat is None or not feat.Select2(False, 0):
        raise RuntimeError("No se pudo seleccionar la última operación")
    if not _t(doc.Extension, "IModelDocExtension").DeleteSelection2(1):   # 1: también lo absorbido (croquis)
        raise RuntimeError("SolidWorks no borró la última operación")
    doc.ClearSelection2(True)
    doc.ForceRebuild3(False)


def nombre_ultima(doc) -> str:
    feat = _t(doc.FeatureByPositionReverse(0), "IFeature")
    return feat.Name if feat is not None else ""


# ---------------------------------------------------------------- archivos y propiedades
def abrir(app, ruta: str):
    tipo = 2 if ruta.lower().endswith(".sldasm") else 1
    res = app.OpenDoc6(ruta, tipo, 1, "", 0, 0)                       # 1: sin diálogos
    doc = _t(res[0] if isinstance(res, tuple) else res, "IModelDoc2")
    if doc is None:
        raise RuntimeError(f"SolidWorks no pudo abrir {os.path.basename(ruta)} {res[1:] if isinstance(res, tuple) else ''}")
    return doc


def activar(app, doc) -> None:
    app.ActivateDoc3(doc.GetTitle(), False, 1, 0)                     # 1: sin reconstruir al cambiar


def guardar_como(doc, ruta: str) -> None:
    err = doc.SaveAs3(ruta, 0, 1)
    if err:
        raise RuntimeError(f"SolidWorks no guardó {os.path.basename(ruta)} (error {err})")


def guardar(doc) -> None:
    res = doc.Save3(1, 0, 0)
    if not (res[0] if isinstance(res, tuple) else res):
        raise RuntimeError(f"SolidWorks no guardó {doc.GetTitle()} {res}")


def _propiedades(doc):
    return _t(_t(doc.Extension, "IModelDocExtension").CustomPropertyManager(""), "ICustomPropertyManager")


def leer_propiedad(doc, nombre: str) -> str:
    return _propiedades(doc).Get(nombre) or ""


def poner_propiedad(doc, nombre: str, valor: str) -> None:
    _propiedades(doc).Add3(nombre, 30, valor, 1)                      # 30: texto; 1: borrar y poner


SW_ISOMETRIC_VIEW = 7


def ver_isometrica(doc) -> None:
    """La misma vista que la tableta (con plan(..., y_arriba=True)) y todo a la vista."""
    doc.ShowNamedView2("", SW_ISOMETRIC_VIEW)
    doc.ViewZoomtofit2()


def volumen_mm3(doc) -> float:
    return float(propiedades_masa(doc).Volume) * 1e9


def propiedades_masa(doc):
    return _t(_t(doc.Extension, "IModelDocExtension").CreateMassProperty(), "IMassProperty")


def centro_de_masas_mm(doc) -> tuple[float, float, float]:
    return tuple(float(x) * 1000 for x in propiedades_masa(doc).CenterOfMass)


def construir(programa: Programa, app=None) -> tuple[object, float]:
    """Construye el programa en una pieza nueva. Devuelve (documento, volumen en mm³)."""
    app = app or conectar()
    doc = nueva_pieza(app)
    for paso in plan(programa):
        aplicar_paso(doc, paso)
    doc.ForceRebuild3(False)
    return doc, volumen_mm3(doc)
