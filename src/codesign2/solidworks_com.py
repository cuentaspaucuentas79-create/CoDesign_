"""Ejecuta el plan de `solidworks.py` en un SolidWorks abierto, por COM (Windows, pywin32).

Recetas COM heredadas del adaptador de codesign (probadas en SolidWorks 2020 SP5):
FeatureExtrusion3 de 23 argumentos y FeatureCut4 de 27, planos base buscados por posición
(el nombre depende del idioma), todo en metros. Se ata a un SolidWorks YA ABIERTO; nunca lanza uno.

Importante: si el servidor MCP de SolidWorks está abierto, ya es un cliente COM. Para esta prueba,
ciérralo o usa una sesión de SolidWorks sin el panel.
"""
from __future__ import annotations

from .programa import Programa
from .solidworks import PasoSW, plan

MM = 0.001
SW_DEFAULT_TEMPLATE_PART = 8
SW_END_COND_BLIND = 0
SW_START_SKETCH_PLANE = 0
SW_START_OFFSET = 3


def conectar():
    """El SolidWorks abierto (win32com). Falla si no hay ninguno."""
    import win32com.client  # pywin32: solo en Windows
    try:
        return win32com.client.GetActiveObject("SldWorks.Application")
    except Exception as e:  # noqa: BLE001
        raise RuntimeError("No hay ningún SolidWorks abierto: ábrelo y vuelve a probar.") from e


def nueva_pieza(app):
    plantilla = app.GetUserPreferenceStringValue(SW_DEFAULT_TEMPLATE_PART)
    doc = app.NewDocument(plantilla, 0, 0, 0)
    if doc is None:
        raise RuntimeError("SolidWorks no creó la pieza (¿plantilla por defecto?)")
    return doc


def _plano_base(doc, n: int):
    feat = doc.FirstFeature()
    while feat is not None:
        if feat.GetTypeName2() == "RefPlane":
            if n == 0:
                return feat
            n -= 1
        feat = feat.GetNextFeature()
    raise RuntimeError("No se encontró el plano base")


def _croquis(doc, paso: PasoSW):
    doc.ClearSelection2(True)
    _plano_base(doc, paso.plano).Select2(False, 0)
    sm = doc.SketchManager
    sm.InsertSketch(True)
    c = paso.croquis
    if c["tipo"] == "rect":
        seg = sm.CreateCornerRectangle(c["x1"] * MM, c["y1"] * MM, 0, c["x2"] * MM, c["y2"] * MM, 0)
    else:
        seg = sm.CreateCircleByRadius(c["x"] * MM, c["y"] * MM, 0, c["r"] * MM)
    if seg is None:
        raise RuntimeError(f"{paso.nombre}: SolidWorks no dibujó el croquis")
    sm.InsertSketch(True)
    feat = doc.FeatureByPositionReverse(0)   # el croquis recién cerrado
    doc.ClearSelection2(True)
    feat.Select2(False, 0)
    return feat


def aplicar_paso(doc, paso: PasoSW) -> None:
    _croquis(doc, paso)
    fm = doc.FeatureManager
    d = paso.desplazamiento * MM
    inicio = (SW_START_OFFSET if d else SW_START_SKETCH_PLANE, abs(d), d < 0)
    if paso.operacion == "extrusion":
        feat = fm.FeatureExtrusion3(
            True, not paso.hacia_normal, False,      # una dirección; Flip invierte el sentido
            SW_END_COND_BLIND, 0, paso.profundidad * MM, 0.0,
            False, False, False, False, 0.0, 0.0,
            False, False, False, False,
            True, True, True,                        # Merge, UseFeatScope, UseAutoSelect
            *inicio)
    else:
        feat = fm.FeatureCut4(
            True, False, paso.hacia_normal,          # en el adaptador antiguo: sin Dir corta hacia -normal
            SW_END_COND_BLIND, SW_END_COND_BLIND, paso.profundidad * MM, 0.0,
            False, False, False, False, 0.0, 0.0, False, False, False, False, False,
            True, True, False, False, False,
            *inicio, False)
    doc.ClearSelection2(True)
    if feat is None:
        raise RuntimeError(f"{paso.nombre}: SolidWorks no creó la operación (¿hay material donde cortar?)")
    try:
        feat.Name = paso.nombre
    except Exception:  # noqa: BLE001 — un nombre repetido no debe parar la pieza
        pass


def volumen_mm3(doc) -> float:
    mp = doc.Extension.CreateMassProperty()
    return float(mp.Volume) * 1e9


def construir(programa: Programa, app=None) -> tuple[object, float]:
    """Construye el programa en una pieza nueva. Devuelve (documento, volumen en mm³)."""
    app = app or conectar()
    doc = nueva_pieza(app)
    for paso in plan(programa):
        aplicar_paso(doc, paso)
    doc.ForceRebuild3(False)
    return doc, volumen_mm3(doc)
