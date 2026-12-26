"""Reglas que evitan perder datos. Ejecutar desde la raiz del proyecto:

    python -m unittest discover tests
"""

import os
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import motor
from motor import Archivo, Programa

DIA = 86400


class ConCarpeta(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = os.path.realpath(tmp.name)
        # La propia carpeta de pruebas vive en temporales, que es basura.
        for nombre in ("RAICES_BASURA_N", "BASES_CACHE_N", "PROTEGIDAS_N"):
            p = mock.patch.object(motor, nombre, [])
            p.start()
            self.addCleanup(p.stop)
        motor.refrescar_reloj()

    def crear(self, rel, datos=b"x", dias=0):
        ruta = os.path.join(self.base, *rel.split("/"))
        os.makedirs(os.path.dirname(ruta), exist_ok=True)
        with open(ruta, "wb") as f:
            f.write(datos)
        t = time.time() - dias * DIA
        os.utime(ruta, (t, t))
        return ruta

    def archivo(self, rel, datos=b"x" * 100, dias=0):
        ruta = self.crear(rel, datos, dias)
        t = time.time() - dias * DIA
        return Archivo(ruta, len(datos), t, t)


class Basura(unittest.TestCase):
    CASOS = [
        # ruta, dias, categoria esperada
        (r"D:\Descargas\MiPortable\programa.exe", 400, None),
        (r"D:\Descargas\programa.exe", 400, None),
        (r"D:\Descargas\uninstall.exe", 400, None),
        (r"D:\Descargas\Cosas\setup.exe", 400, None),
        (r"D:\Descargas\Firefox Setup 120.exe", 400, motor.CAT_INSTALADORES),
        (r"D:\Descargas\Firefox Setup 120.exe", 30, None),
        (r"D:\Downloads\paquete.msi", 400, motor.CAT_INSTALADORES),
        (r"D:\Trabajo\pieza.part", 400, None),
        (r"D:\Descargas\video.mp4.part", 400, motor.CAT_RESTOS),
        (r"D:\Descargas\video.mp4.part", 2, None),
        (r"D:\Descargas\peli.mkv.!ut", 400, None),
        (r"D:\Otra\video.crdownload", 400, motor.CAT_RESTOS),
        (r"D:\Otra\video.crdownload", 2, None),
        (r"D:\Proyectos\temp\salida.log", 400, None),
        (r"C:\Users\ana\AppData\Local\Temp\x.bin", 1, motor.CAT_TEMP),
        (r"C:\Users\ana\AppData\Local\Temp\x.bin", 0, None),
    ]

    def test_tabla(self):
        raices = [("c:/users/ana/appdata/local/temp", motor.CAT_TEMP)]
        with mock.patch.object(motor, "RAICES_BASURA_N", raices), \
                mock.patch.object(motor, "BASES_CACHE_N", []):
            for ruta, dias, esperada in self.CASOS:
                with self.subTest(ruta=ruta, dias=dias):
                    self.assertEqual(
                        motor.evaluar(ruta, dias=dias)[2], esperada)


class Versiones(unittest.TestCase):
    def grupos(self, *nombres):
        return motor.versiones_repetidas(
            [Programa(n, version=v, editor="X") for n, v in nombres])

    def test_programas_distintos_con_numero_en_el_nombre(self):
        self.assertEqual(
            self.grupos(("Far Cry 3", "1.5"), ("Far Cry 5", "1.0")), [])

    def test_misma_cosa_en_dos_versiones(self):
        g, = self.grupos(("Python 3.8.10 (64-bit)", "3.8.10150.0"),
                         ("Python 3.12.1 (64-bit)", "3.12.1150.0"))
        self.assertEqual(g["conservar"].nombre, "Python 3.12.1 (64-bit)")
        self.assertFalse(g["convive"])

    def test_las_que_conviven_siguen_agrupadas(self):
        g, = self.grupos(("Microsoft Visual C++ 2013 Redistributable", "12.0"),
                         ("Microsoft Visual C++ 2022 Redistributable", "14.0"))
        self.assertTrue(g["convive"])


class UltimasCopias(ConCarpeta):
    def test_todas_marcadas_salva_una(self):
        a, b = self.archivo("docs/f"), self.archivo("Descargas/f")
        self.assertEqual(
            motor.ultimas_copias([b.ruta, a.ruta], [[b, a]]), {a.ruta})

    def test_si_queda_una_no_estorba(self):
        a, b = self.archivo("docs/f"), self.archivo("otra/f")
        self.assertEqual(motor.ultimas_copias([b.ruta], [[a, b]]), set())

    def test_la_conservada_ya_no_existe(self):
        a, b = self.archivo("docs/f"), self.archivo("otra/f")
        os.remove(a.ruta)
        self.assertEqual(motor.ultimas_copias([b.ruta], [[a, b]]), {b.ruta})

    def test_la_conservada_ha_cambiado(self):
        a, b = self.archivo("docs/f"), self.archivo("otra/f")
        self.crear("docs/f", b"otra cosa")
        self.assertEqual(motor.ultimas_copias([b.ruta], [[a, b]]), {b.ruta})

    def test_copia_dentro_de_una_carpeta_marcada(self):
        a, b = self.archivo("resto/sub/f"), self.archivo("Descargas/f")
        carpeta = os.path.join(self.base, "resto")
        self.assertEqual(
            motor.ultimas_copias([carpeta, b.ruta], [[a, b]]), {carpeta})

    def test_carpeta_de_nombre_parecido_no_cuenta(self):
        a, b = self.archivo("resto2/f"), self.archivo("otra/f")
        carpeta = os.path.join(self.base, "resto")
        self.assertEqual(
            motor.ultimas_copias([carpeta, b.ruta], [[a, b]]), set())

    def test_si_todas_son_basura_se_pueden_perder(self):
        a, b = self.archivo("t/f", dias=3), self.archivo("t/g", dias=3)
        with mock.patch.object(motor, "RAICES_BASURA_N",
                               [(motor._norm(self.base), motor.CAT_TEMP)]):
            self.assertEqual(
                motor.ultimas_copias([a.ruta, b.ruta], [[a, b]]), set())

    def test_duplicados_no_conserva_la_de_descargas(self):
        b, a = self.archivo("Descargas/f"), self.archivo("docs/f")
        g, = motor.duplicados([b, a], tam_min=1)
        self.assertEqual([x.ruta for x in g], [a.ruta, b.ruta])


class Restos(ConCarpeta):
    def test_un_archivo_reciente_entre_muchos_viejos(self):
        for i in range(300):
            self.crear(f"r/a/{i}", dias=800)
        self.crear("r/a/z/reciente")
        self.assertIsNone(
            motor._inspeccionar_resto(os.path.join(self.base, "r"), 365))

    def test_delator_entre_muchos(self):
        for i in range(700):
            self.crear(f"r/{i}", dias=800)
        self.crear("r/z/claves.kdbx", dias=800)
        r = motor._inspeccionar_resto(os.path.join(self.base, "r"), 365)
        self.assertIn("datos tuyos", r.aviso)
        self.assertEqual(r.tam, 701)
        self.assertGreaterEqual(r.dias, 799)

    def test_carpeta_vacia(self):
        self.assertIsNone(motor._inspeccionar_resto(self.base, 365))


class AvisosPapelera(ConCarpeta):
    """Volumen de 100.000 bytes: la papelera admite unos 5.000."""

    def avisos(self, rutas, dentro=0, disponible=True, **kw):
        with mock.patch.object(motor, "uso_disco", lambda r: (100_000, 0, 0)), \
                mock.patch.object(motor, "papelera_disponible",
                                  lambda r: disponible), \
                mock.patch.object(motor, "papelera_info", lambda r: (dentro, 1)):
            return motor.avisos_papelera(rutas, **kw)

    def test_cabe(self):
        self.assertEqual(self.avisos([self.crear("a", b"x" * 1000)]), [])

    def test_carpeta_enorme(self):
        for i in range(6):
            self.crear(f"c/{i}", b"x" * 1000)
        aviso, = self.avisos([os.path.join(self.base, "c")])
        self.assertIn("forma definitiva", aviso)

    def test_muchos_pequenos(self):
        rutas = [self.crear(str(i), b"x" * 1000) for i in range(6)]
        aviso, = self.avisos(rutas)
        self.assertIn("lo mas antiguo", aviso)

    def test_cuenta_lo_que_ya_hay_dentro(self):
        self.assertEqual(
            len(self.avisos([self.crear("a", b"x" * 1000)], dentro=4500)), 1)

    def test_sin_papelera(self):
        aviso, = self.avisos([self.crear("a")], disponible=False)
        self.assertIn("no tiene papelera", aviso)

    def test_usa_los_tamanos_ya_medidos(self):
        with mock.patch.object(motor, "tam_de", side_effect=AssertionError):
            self.avisos(["/x/a"], tamanos={"/x/a": 10})


class Mover(ConCarpeta):
    """Todo lo que cuelga de d/ se trata como otra unidad."""

    def setUp(self):
        super().setUp()
        self.destino = os.path.join(self.base, "d")
        p = mock.patch.object(
            motor, "mismo_volumen",
            lambda a, b: a.startswith(self.destino) == b.startswith(self.destino))
        p.start()
        self.addCleanup(p.stop)

    def mover(self, *rutas, **kw):
        return motor.mover(rutas, self.destino, conservar_estructura=False, **kw)

    def test_archivo_y_carpeta(self):
        self.crear("o/c/sub/1")
        c, a = os.path.join(self.base, "o", "c"), self.crear("o/a")
        self.assertEqual(self.mover(a, c), ([a, c], []))
        self.assertEqual(os.listdir(os.path.join(self.base, "o")), [])
        self.assertTrue(os.path.exists(os.path.join(self.destino, "c", "sub", "1")))

    def test_archivo_en_uso_no_deja_copia(self):
        a = self.crear("o/a")
        real = os.remove

        def remove(r, *x, **k):
            if os.path.basename(r) == "a" and os.sep + "o" + os.sep in r:
                raise PermissionError(13, "en uso")
            return real(r, *x, **k)

        with mock.patch.object(motor.os, "remove", remove):
            hechos, fallos = self.mover(a)
        self.assertEqual((hechos, len(fallos)), ([], 1))
        self.assertTrue(os.path.exists(a))
        self.assertEqual(os.listdir(self.destino), [])

    def test_carpeta_en_uso_queda_intacta(self):
        for i in range(3):
            self.crear(f"o/c/{i}")
        c = os.path.join(self.base, "o", "c")
        with mock.patch.object(motor.os, "rename",
                               side_effect=PermissionError(13, "en uso")):
            hechos, fallos = self.mover(c)
        self.assertEqual((hechos, len(fallos)), ([], 1))
        self.assertEqual(sorted(os.listdir(c)), ["0", "1", "2"])
        self.assertEqual(os.listdir(self.destino), [])

    def test_restos_sin_borrar_cuentan_como_movida(self):
        self.crear("o/c/1")
        c = os.path.join(self.base, "o", "c")
        eventos = []
        with mock.patch.object(motor, "_borrar_arbol",
                               side_effect=PermissionError(13, "en uso")):
            hechos, fallos = self.mover(
                c, fin_archivo=lambda *e: eventos.append(e))
        self.assertEqual((hechos, len(fallos)), ([c], 1))
        self.assertEqual([e[1] for e in eventos], [True, False])
        self.assertTrue(os.path.exists(os.path.join(self.destino, "c", "1")))

    def test_hueco_solo_para_lo_que_cambia_de_unidad(self):
        a, b = self.crear("o/a", b"x" * 500), self.crear("d/b", b"x" * 500)
        with mock.patch.object(motor, "uso_disco", lambda r: (1000, 900, 100)):
            self.assertEqual(self.mover(b), ([b], []))
            with self.assertRaises(motor.ErrorAccion):
                self.mover(a)


class Papelera(ConCarpeta):
    def test_lote_a_medias(self):
        rutas = [self.crear(str(i)) for i in range(4)]

        def enviar(x):
            for r in x if isinstance(x, list) else [x]:
                if r == rutas[2]:
                    raise PermissionError(13, "en uso")
                os.remove(r)

        falta = os.path.join(self.base, "no-existe")
        with mock.patch.object(motor, "send2trash", enviar):
            hechos, fallos = motor.a_papelera(rutas + [falta])
        self.assertEqual(hechos, [rutas[0], rutas[1], rutas[3]])
        self.assertEqual(len(fallos), 2)


class Recuperable(ConCarpeta):
    def test_ni_bloqueados_ni_dos_veces(self):
        a, b, c, d = (Archivo(r, 100, 1, 1)
                      for r in ("/x/a", "/x/b", "/sis/c", "/x/d"))
        with mock.patch.object(motor, "PROTEGIDAS_N", ["/sis"]):
            self.assertEqual(motor.espacio_recuperable([[a, b, c]]), 100)
            self.assertEqual(
                motor.total_recuperable({"t": [b, d]}, [[a, b, c]]), 200)

    def test_la_nube_no_ocupa(self):
        n = Archivo("/x/n.bin", 100, 1, 1, motor.ATTR_OFFLINE)
        self.assertEqual(motor.por_carpeta([n]), [])
        self.assertEqual(motor.por_extension([n]), [])


class Duplicados(ConCarpeta):
    def test_informa_y_se_cancela_leyendo(self):
        datos = b"q" * (3 << 20)
        a, b = self.archivo("a", datos), self.archivo("b", datos)
        avance = []
        g = motor.duplicados([a, b], tam_min=1,
                             al_leer=lambda n, t: avance.append((n, t)))
        self.assertEqual(len(g), 1)
        self.assertEqual(avance[-1], (6 << 20, 6 << 20))

        avance.clear()
        self.assertEqual(motor.duplicados(
            [a, b], tam_min=1, al_leer=lambda n, t: avance.append(n),
            cancelado=lambda: len(avance) >= 2), [])
        self.assertEqual(len(avance), 2)


class LimpiarDefinitivo(ConCarpeta):
    def setUp(self):
        super().setUp()
        self.temp = os.path.join(self.base, "temp")
        os.makedirs(self.temp)
        p = mock.patch.object(motor, "RAICES_BASURA_N",
                              [(motor._norm(self.temp), motor.CAT_TEMP)])
        p.start()
        self.addCleanup(p.stop)

    def test_borra_y_quita_carpetas_vacias_pero_no_la_raiz(self):
        rutas = [self.crear(f"temp/a/b/{i}", dias=3) for i in range(5)]
        rutas.append(self.crear("temp/c/1", dias=3))
        self.crear("temp/c/reciente")
        hechos, fallos = motor.limpiar_definitivo(rutas, lote=2)
        self.assertEqual((sorted(hechos), fallos), (sorted(rutas), []))
        self.assertEqual(os.listdir(self.temp), ["c"])
        self.assertEqual(os.listdir(os.path.join(self.temp, "c")), ["reciente"])

    def test_no_toca_lo_que_no_es_basura(self):
        rutas = [self.crear("docs/tesis.txt", dias=900),
                 self.crear("temp/de-hoy"),
                 self.crear("Descargas/viejo setup.exe", dias=900),
                 self.crear("temp/disco.vhdx", dias=900)]
        hechos, fallos = motor.limpiar_definitivo(rutas)
        self.assertEqual((hechos, len(fallos)), ([], 4))
        self.assertTrue(all(os.path.exists(r) for r in rutas))

    def test_no_sigue_enlaces_hacia_fuera(self):
        fuera = self.crear("docs/tesis.txt", dias=900)
        enlace = os.path.join(self.temp, "enlace")
        try:
            os.symlink(os.path.join(self.base, "docs"), enlace)
        except OSError:
            self.skipTest("sin permiso para crear enlaces")
        hechos, fallos = motor.limpiar_definitivo(
            [os.path.join(enlace, "tesis.txt")])
        self.assertEqual((hechos, len(fallos)), ([], 1))
        self.assertTrue(os.path.exists(fuera))

    def test_se_cancela_y_queda_en_el_diario(self):
        rutas = [self.crear(f"temp/{i}", dias=3) for i in range(6)]
        diario = motor.Diario(motor.Path(self.base) / "diario")
        vistos = []
        with diario.seguido():
            hechos, _f = motor.limpiar_definitivo(
                rutas, lote=2, diario=diario,
                fin_archivo=lambda *e: vistos.append(e),
                cancelado=lambda: len(vistos) >= 4)
        self.assertEqual(len(hechos), 4)
        lineas = diario.ruta.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lineas), 4)


class NoMover(unittest.TestCase):
    def test_programas_juegos_y_datos(self):
        carpetas = motor.carpetas_de_programas([
            Programa("Editor", ubicacion="D:\\Apps\\Editor\\"),
            Programa("Raro", ubicacion="D:\\"), Programa("Sin ruta")])
        self.assertEqual(carpetas, {"d:/apps/editor": "Editor"})
        for ruta, mueve in (
                (r"D:\Apps\Editor\datos\x.pak", False),
                (r"D:\Apps\Editor2\x.pak", True),
                (r"D:\SteamLibrary\steamapps\common\J\x.pak", False),
                (r"C:\Users\ana\AppData\Local\Algo\x.bin", False),
                (r"C:\Users\ana\Videos\boda.mp4", True)):
            with self.subTest(ruta=ruta):
                self.assertEqual(motor.no_mover(ruta, carpetas) == "", mueve)

    def test_navegador_abierto(self):
        r = [r"C:\Users\ana\AppData\Local\Google\Chrome\User Data\Default\Cache\f"]
        self.assertEqual(
            motor._duenos_en_marcha(r, '"chrome.exe","12"\n"msedge.exe","3"'),
            ["Chrome"])
        self.assertEqual(motor._duenos_en_marcha(r, '"msedge.exe","3"'), [])


class UnidadExtraible(unittest.TestCase):
    def probar(self, tipo):
        dll = mock.MagicMock()
        dll.kernel32.GetDriveTypeW.return_value = tipo
        with mock.patch.object(motor, "ES_WINDOWS", True), \
                mock.patch.object(motor.ctypes, "windll", dll, create=True), \
                mock.patch.object(motor.os.path, "splitdrive",
                                  lambda r: ("E:", "\\x")), \
                mock.patch.object(motor, "_sistema_archivos", lambda r: "NTFS"):
            return motor.papelera_disponible("E:\\x")

    def test_usb_ntfs_no_tiene_papelera(self):
        self.assertFalse(self.probar(2))

    def test_disco_fijo_ntfs_si(self):
        self.assertTrue(self.probar(3))


if __name__ == "__main__":
    unittest.main()
