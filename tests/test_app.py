"""La interfaz con una pagina falsa: que cada boton haga lo que dice.

    python -m unittest discover tests
"""

import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import motor

try:
    import app
except ImportError:
    app = None


@unittest.skipIf(app is None, "falta flet")
class Interfaz(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = os.path.realpath(tmp.name)
        self.temp = os.path.join(self.base, "temp")
        for destino, nombre, valor in (
                (motor, "RAICES_BASURA_N",
                 [(motor._norm(self.temp), motor.CAT_TEMP)]),
                (motor, "BASES_CACHE_N", []),
                (motor, "programas_instalados", lambda: []),
                (motor, "carpeta_datos", lambda: motor.Path(self.base))):
            p = mock.patch.object(destino, nombre, valor)
            p.start()
            self.addCleanup(p.stop)
        for i in range(400):
            self.crear(f"temp/{i}", 10, dias=3)
        self.video = self.crear("videos/boda.mp4", 5000)
        self.pagina = mock.MagicMock()
        self.pagina.run_thread = lambda f, *a: f(*a)
        self.app = app.Discan(self.pagina)
        self.app._trabajo([os.path.join(self.base, d)
                           for d in ("temp", "videos")])

    def crear(self, rel, tam, dias=0):
        ruta = os.path.join(self.base, *rel.split("/"))
        os.makedirs(os.path.dirname(ruta), exist_ok=True)
        with open(ruta, "wb") as f:
            f.write(b"x" * tam)
        t = motor.time.time() - dias * 86400
        os.utime(ruta, (t, t))
        return ruta

    def dialogo(self):
        return self.pagina.show_dialog.call_args.args[0]

    def aceptar(self):
        self.dialogo().actions[1].on_click(None)

    def test_todas_las_secciones_se_pintan(self):
        for clave, *_ in self.app.SECCIONES:
            self.app.ir_a(clave)
            self.assertTrue(self.app.lista.controls, clave)

    def test_limpiar_desde_el_resumen(self):
        self.app.limpiar_todo()
        self.assertEqual(self.dialogo().title.value, "Borrar definitivamente")
        self.assertEqual(len(os.listdir(self.temp)), 400)   # aun no
        self.aceptar()
        self.assertEqual(os.listdir(self.temp), [])
        self.assertTrue(os.path.exists(self.video))
        self.assertEqual(self.app.datos.basura, {})
        self.assertFalse(self.app.ocupado)

    def test_cada_seccion_tiene_su_seleccion(self):
        a = self.app
        a.ir_a("grandes")
        a.marcar(a.filas[self.video], True)
        self.assertFalse(a.boton_papelera.visible)
        self.assertFalse(a.boton_definitivo.visible)
        self.assertTrue(a.boton_mover.visible)
        a.ir_a("basura")
        self.assertEqual(a.seleccion, {})
        self.assertFalse(a.acciones.visible)
        b, = a._bloques_visibles()
        a.marcar_grupo(b.elegibles, True)
        self.assertEqual(len(a.seleccion), 400)
        self.assertFalse(a.boton_mover.visible)
        a.borrar_definitivo()
        self.aceptar()
        self.assertEqual(os.listdir(self.temp), [])
        self.assertTrue(os.path.exists(self.video))
        a.ir_a("grandes")
        self.assertEqual(list(a.seleccion), [self.video])

    def test_mover_y_deshacer(self):
        a = self.app
        a.ir_a("grandes")
        a.marcar(a.filas[self.video], True)
        a.destino.value = "relativa"
        a.mover()
        self.assertTrue(os.path.exists(self.video))
        a.destino.value = os.path.join(self.base, "otra")
        a.mover()
        self.aceptar()
        self.assertFalse(os.path.exists(self.video))
        self.assertEqual(a.movimientos[0][0], self.video)
        a.confirmar_deshacer()
        self.aceptar()
        self.assertTrue(os.path.exists(self.video))
        self.assertEqual(a.movimientos, [])

    def test_cancelar_en_el_dialogo_no_hace_nada(self):
        self.app.limpiar_todo()
        self.dialogo().actions[0].on_click(None)
        self.assertEqual(len(os.listdir(self.temp)), 400)
        self.assertFalse(self.app.ocupado)

    def test_ordenar_y_filtrar(self):
        a = self.app
        a.ir_a("basura")
        self.assertEqual(len(a.filas), app.PAGINA)
        a.mas_filas()
        self.assertEqual(len(a.filas), 2 * app.PAGINA)
        a.ordenar_por("nombre")
        self.assertEqual(os.path.basename(next(iter(a.filas))), "0")
        a.filtro = "399"
        a._render_tabla()
        self.assertEqual(len(a.filas), 1)


if __name__ == "__main__":
    unittest.main()
