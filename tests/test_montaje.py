"""Piezas guardadas y ensamblajes: persistencia, imán, uniones, edición por referencia y los dos juegos de ejes."""
import asyncio
import json

import numpy as np
import pytest

from codesign2 import SUELO, Cara, Circ, Extrusion, Programa, Rect
from codesign2.biblioteca import Biblioteca
from codesign2.conjunto import Pose
from codesign2.ensamblaje import ISO_4032, plan_ensamblaje, solido, volumen_tornillo, volumen_tuerca
from codesign2.montaje import Montaje, analizar, iman
from codesign2.servidor import Servidor
from codesign2.tableta import Sesion

ARRIBA = Cara((0.0, 0.0, 1.0), (0.0, 0.0, 10.0))


def placa(alto=10.0, a=80.0):
    """Placa a × 50 con dos taladros de paso de M6."""
    cara = Cara((0.0, 0.0, 1.0), (0.0, 0.0, alto))
    return Programa((Extrusion(SUELO, Rect(0, 0, a, 50), alto), Extrusion(cara, Circ(-25, 0, 3.3), alto, "resta"),
                     Extrusion(cara, Circ(25, 0, 3.3), alto, "resta")))


def dos_placas(encima=(0.0, 0.0, 10.0)):
    m, p = Montaje("m", "M"), {"p": placa()}
    a, b = m.poner("a", "p", p), m.poner("b", "p", p)
    m.mover("b", encima, p)
    return m, p, a, b


def test_se_ponen_al_lado_y_se_numeran():
    m, p = Montaje("m", "M"), {"p": placa()}
    m.poner("a", "p", p), m.poner("b", "p", p)
    assert [i.n for i in m.instancias] == [1, 2] and m.instancias[1].pose.t == (100.0, 0.0, 0.0)


def test_el_iman_alinea_taladros_y_junta_caras():
    m, p, *_ = dos_placas((1.7, -1.2, 11.5))
    assert np.allclose(m.instancia("b").pose.t, (0, 0, 10))
    m.mover("b", (6, 0, 10), p)                                  # lejos: no se toca
    assert m.instancia("b").pose.t[0] == 6
    assert m.deshacer() and np.allclose(m.instancia("b").pose.t, (0, 0, 10))


def test_el_iman_solo_mueve_en_las_direcciones_del_dedo():
    p = placa()
    suelta = Pose(t=(1.0, 0.0, 12.0))
    assert np.allclose(iman(p, suelta, [(p, Pose())], libres=[(0, 0, 1)]).t, (1, 0, 10))
    assert np.allclose(iman(p, suelta, [(p, Pose())], libres=[(1, 0, 0), (0, 0, 1)]).t, (0, 0, 10))
    # al deslizarla encima de otra, el hueco se cierra; si está lejos, no
    assert np.allclose(iman(p, suelta, [(p, Pose())], libres=[(1, 0, 0), (0, 1, 0)]).t, (0, 0, 10))
    assert np.allclose(iman(p, Pose(t=(1.0, 0.0, 15.0)), [(p, Pose())], libres=[(1, 0, 0), (0, 1, 0)]).t, (0, 0, 15))


def test_girar_sobre_su_centro_y_cuatro_giros_es_volver():
    p = {"p": placa()}
    m = Montaje("m", "M")
    m.poner("a", "p", p)
    m.girar("a", "Y", 90, p)
    c = m.conjunto({"p": "Placa"}, p).compilar()["Placa-1"].bounding_box()
    assert np.allclose([c.min.X, c.max.X, c.min.Y, c.max.Y], [-25, 25, -40, 40])
    for _ in range(3):
        m.girar("a", "Y", 90, p)
    assert m.instancia("a").pose == Pose()
    for _ in range(24):
        m.girar("a", "X", 15, p)
    assert np.allclose(m.instancia("a").pose.rot, np.eye(3), atol=1e-9) and np.allclose(m.instancia("a").pose.t, 0, atol=1e-4)


def test_dos_veces_la_misma_pieza_se_atornilla_y_editarla_cambia_las_dos():
    m, p, *_ = dos_placas()
    c = m.conjunto({"p": "Placa"}, p)
    r = analizar(c)
    assert r["textos"] == ["2 × ISO 4032 M6", "2 × ISO 4762 M6x30", "1 apoyo"] and not r["avisos"] and len(r["tornilleria"]) == 4
    p["p"] = placa(12)                                           # más gruesa: ahora se pisan 2 mm, y se dice
    s = m.conjunto({"p": "Placa"}, p).compilar()
    assert all(x.volume == pytest.approx((80 * 50 - 2 * np.pi * 3.3 ** 2) * 12) for x in s.values())
    assert "se pisan" in analizar(m.conjunto({"p": "Placa"}, p))["avisos"][0]


@pytest.mark.parametrize("y_arriba", [False, True])
def test_el_plan_coloca_y_sus_caras_existen_aunque_este_todo_girado(y_arriba):
    m, p, *_ = dos_placas()
    for i in "ab":                                               # todo el montaje girado 90° sobre X y luego 15° sobre Y
        for eje, g in (("X", 90), ("Y", 15)):
            m.girar(i, eje, g, p)
    a, b = m.instancia("a"), m.instancia("b")
    m.mover("b", np.array(a.pose.t) + a.pose.vector((0, 0, 10)), p)
    c = m.conjunto({"p": "Placa"}, p)
    plan = plan_ensamblaje(c, y_arriba)
    assert not plan.avisos and plan.resumen() == "2 piezas, 2 tornillos, 2 tuercas, 10 relaciones"
    poses = {x.nombre: x.pose() for x in plan.componentes}
    for r in plan.relaciones:                                    # cada relación ya se cumple con las piezas en su sitio
        (na, sa), (nb, sb) = r.a, r.b
        pa, pb, da, db = poses[na].punto(sa.punto), poses[nb].punto(sb.punto), poses[na].vector(sa.direccion), poses[nb].vector(sb.direccion)
        if r.tipo == "coincidente":
            assert np.allclose(da, -db, atol=1e-6) and abs((pa - pb) @ da) < 1e-3
        else:
            assert abs(abs(da @ db) - 1) < 1e-6 and np.linalg.norm(np.cross(pa - pb, da)) < 1e-3
    if y_arriba:                                                 # el centro de cada pieza, el mismo punto en los dos ejes
        otro = {x.nombre: x.pose() for x in plan_ensamblaje(c).componentes}
        x, y, z = otro["Placa-2"].punto((10, 5, 3))
        assert np.allclose(poses["Placa-2"].punto((10, 3, -5)), (x, z, -y), atol=1e-6)


def test_los_tornillos_que_se_ven_miden_como_los_de_solidworks():
    assert solido("ISO 4762 M6x30").volume == pytest.approx(volumen_tornillo(6, 30))
    assert solido("ISO 4032 M6").volume == pytest.approx(volumen_tuerca(6))
    caja = solido("ISO 4032 M6").bounding_box()
    assert (caja.min.Z, caja.max.Z) == pytest.approx((0, ISO_4032[6][1]))


def test_todo_sigue_ahi_al_reiniciar(tmp_path):
    b = Biblioteca(tmp_path)
    b.ficha.sesion.programa = placa()
    b.ficha.sesion.trazo("t1", [(0, 0), (10, 5.123)])
    b.ficha.sesion.version += 1
    s = b.ficha.sesion
    assert s.abrir_croquis(0, s.version)
    s.trazo_croquis("c1", [(0, 0), (4, 4)])
    una = b.id
    b.guardar()
    otra = b.nueva_pieza().id
    b.renombrar("pieza", otra, "Tapa")
    m = b.nuevo_montaje()
    m.poner("a", una, b.programas()), m.poner("b", una, b.programas())
    b.guardar()
    c = Biblioteca(tmp_path)
    assert c.tipo == "montaje" and c.montaje.instancias == m.instancias
    assert {f.nombre for f in c.piezas.values()} == {"Pieza 1", "Tapa"}
    s2 = c.piezas[una].sesion
    assert s2.programa == placa() and s2.trazos[0][0] == "t1" and s2.croquis.trazos[0][0] == "c1"
    assert s2.version != c.piezas[otra].sesion.version
    with pytest.raises(ValueError):
        c.borrar("pieza", una)                                   # está puesta en el ensamblaje
    with pytest.raises(ValueError):
        c.renombrar("pieza", otra, "pieza 1")
    c.borrar("pieza", otra)
    assert len(list((tmp_path / "papelera").iterdir())) == 1 and len(Biblioteca(tmp_path).piezas) == 1


def test_un_archivo_roto_no_se_lleva_los_demas(tmp_path):
    b = Biblioteca(tmp_path)
    b.guardar()
    (tmp_path / "piezas" / "mala.json").write_text("{", encoding="utf8")
    assert list(Biblioteca(tmp_path).piezas) == [b.id] and (tmp_path / "piezas" / "mala.json").exists()


class SolidWorksFalso:
    def __init__(self): self.hecho = []
    async def pieza(self, archivo, programa): self.hecho.append(("pieza", archivo, len(programa.operaciones))); return "ok"
    async def montaje(self, archivo, plan, piezas): self.hecho.append(("montaje", archivo, plan, piezas)); return "ok"
    async def renombrar(self, a, b, ext): self.hecho.append(("renombrar", a, b)); return "ok"


def test_de_punta_a_punta_en_el_servidor(tmp_path, monkeypatch):
    """Dos piezas, reinicio, ensamblaje con una repetida, editar la pieza desde él y volver: todo llega a SolidWorks."""
    monkeypatch.setattr("codesign2.servidor.CALMA_S", 0.01)

    async def prueba():
        srv = Servidor("t", solidworks=False, grabar=False, datos=tmp_path)
        srv.sesion.programa = placa()
        una = srv.bib.id
        await srv.recibir({"t": "pieza_nueva"})
        srv.sesion.programa = placa(6, 60)
        otra = srv.bib.id
        await srv.recibir({"t": "renombrar", "tipo": "pieza", "id": otra, "nombre": "Tapa"})
        srv.temporizador.cancel()

        srv, enviados = Servidor("t", solidworks=False, grabar=False, datos=tmp_path), []
        srv.sw = SolidWorksFalso()

        async def enviar(m): enviados.append(json.loads(json.dumps(m)))
        srv.enviar = enviar
        assert srv.bib.id == otra and len(srv.bib.piezas) == 2
        await srv.recibir({"t": "montaje_nuevo"})
        for p in (una, una, otra):
            await srv.recibir({"t": "poner", "pieza": p})
        a, b, c = (i.id for i in srv.bib.montaje.instancias)
        await srv.recibir({"t": "mover", "id": b, "a": [1, 1, 11], "iman": 3})
        await srv.recibir({"t": "mover", "id": c, "a": [0, 1, 19], "iman": 3})
        await srv.recibir({"t": "stroke", "hoja": otra, "id": "x", "points": [[0, 0], [9, 9]]})      # llega tarde: no entra
        while not any(h[0] == "montaje" for h in srv.sw.hecho):
            await asyncio.sleep(0.02)
        _, archivo, plan, piezas = srv.sw.hecho[-1]
        assert archivo == "Ensamblaje 1" and plan.resumen().startswith("3 piezas, 2 tornillos") and piezas["Tapa-1"][0] == "Tapa"
        geo = [m for m in enviados if m["t"] == "montaje"]
        assert set(geo[1]["piezas"]) == {una} and geo[2]["piezas"] == {}                    # la geometría viaja una vez

        await srv.recibir({"t": "pieza_abrir", "id": una, "desde_montaje": True})
        assert enviados[-1]["t"] != "montaje" and srv.bib.mensaje()["volver"]["nombre"] == "Ensamblaje 1"
        srv.sesion.programa = srv.sesion.programa.con(Extrusion(ARRIBA, Circ(0, 0, 8), 10, "resta"))
        mid = srv.bib.volver
        enviados.clear()
        await srv.recibir({"t": "montaje_abrir", "id": mid})
        m = next(m for m in enviados if m["t"] == "montaje")
        assert una in m["piezas"] and len(m["instancias"]) == 3
        n = len(srv.sw.hecho)
        while not any(h[0] == "montaje" for h in srv.sw.hecho[n:]):
            await asyncio.sleep(0.02)
        assert len(srv.sw.hecho[-1][3]["Pieza 1-2"][1].operaciones) == 4
        if srv.temporizador:
            srv.temporizador.cancel()
    asyncio.run(asyncio.wait_for(prueba(), 8))


def test_si_solidworks_falla_en_una_operacion_de_en_medio_se_quita_desde_ahi(tmp_path):
    from codesign2.puente_sw import FalloOperacion

    class Falla(SolidWorksFalso):
        async def pieza(self, archivo, programa): raise FalloOperacion(1, RuntimeError("no"))

    class Cerrado(SolidWorksFalso):
        async def pieza(self, archivo, programa): raise RuntimeError("No hay ningún SolidWorks abierto")

    async def prueba(sw):
        srv = Servidor("t", solidworks=False, grabar=False)
        srv.sw, srv.sesion.programa = sw, placa()
        await srv._llevar_a_sw(srv.bib.id)
        if srv.temporizador:
            srv.temporizador.cancel()
        return len(srv.sesion.programa.operaciones)
    assert asyncio.run(prueba(Falla())) == 1 and asyncio.run(prueba(Cerrado())) == 3
