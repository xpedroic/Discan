"""
Discan - analiza que ocupa tu disco y recupera espacio.

Ejecutar:   python app.py
Empaquetar: flet pack app.py --name Discan
"""

from __future__ import annotations

import os
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

import flet as ft

import motor
from motor import humano

I = ft.Icons


# --------------------------------------------------------------------------
# Paleta: panel de instrumentos oscuro, un solo acento ambar para el
# espacio recuperable, que es lo unico que el usuario viene a buscar.
# --------------------------------------------------------------------------

VERSION = "1.5.0"

FONDO = "#0F1116"
PANEL = "#171A22"
BORDE = "#252935"
TEXTO = "#E8EAF0"
TENUE = "#8B92A6"
ACENTO = "#F0A860"
PELIGRO = "#E0645C"
OK = "#6FBF8B"
LINEA = "#1E222C"

FUENTE = "Segoe UI" if os.name == "nt" else None

# Con un color fijo, la casilla sin marcar sale tan rellena como la marcada.
RELLENO = {ft.ControlState.SELECTED: ACENTO,
           ft.ControlState.DEFAULT: ft.Colors.TRANSPARENT}

# Cuantas filas se dibujan de golpe. Lo demas se carga al pulsar "mostrar
# mas". Construir 5.000 controles de Flet tarda segundos y deja la ventana
# pegada aunque solo se vean quince en pantalla.
PAGINA = 150


def ajustar_ventana(page: ft.Page) -> None:
    try:
        page.window.width = 1180
        page.window.height = 780
        page.window.min_width = 900
        page.window.min_height = 620
    except AttributeError:
        page.window_width = 1180
        page.window_height = 780
        page.window_min_width = 900
        page.window_min_height = 620


def seguro_update(control) -> None:
    """Actualiza solo ese control. Si todavia no esta en la pagina, calla.

    Toda la mejora de fluidez sale de aqui: antes cada cambio llamaba a
    page.update(), que recorre y reenvia el arbol entero. Refrescar solo la
    etiqueta que ha cambiado es literalmente miles de veces mas barato.
    """
    try:
        control.update()
    except (AssertionError, AttributeError, RuntimeError):
        pass


# --------------------------------------------------------------------------
# Modelo de fila: se calcula una vez por analisis, no en cada repintado
# --------------------------------------------------------------------------

_RANURAS = {"slots": True} if sys.version_info >= (3, 10) else {}


@dataclass(**_RANURAS)
class Item:
    ruta: str
    tam: int
    dias: int
    nivel: str = motor.REVISAR
    motivo: str = ""
    fijo: bool = False        # duplicado que se conserva: nunca se marca
    nube: bool = False
    es_carpeta: bool = False
    a_mano: bool = False      # se puede marcar, pero no con "Seleccionar todo"

    @property
    def nombre(self) -> str:
        return os.path.basename(self.ruta.rstrip("\\/")) or self.ruta

    @property
    def carpeta(self) -> str:
        return os.path.dirname(self.ruta)

    @property
    def intocable(self) -> bool:
        return self.nivel == motor.INTOCABLE


@dataclass
class Bloque:
    titulo: str = ""
    nota: str = ""
    items: list[Item] = field(default_factory=list)
    color: str = ACENTO
    seleccionable: bool = True
    elegibles: dict[str, int] | None = None    # se calcula al pintarlo

    @property
    def total(self) -> int:
        return sum(i.tam for i in self.items)


def item_de_archivo(a: motor.Archivo, fijo: bool = False) -> Item:
    nivel, motivo, _cat = motor.evaluar(a.ruta, a.ext, a.attrs, a.dias_sin_tocar)
    return Item(a.ruta, a.tam, a.dias_sin_tocar, nivel, motivo, fijo, a.en_la_nube)


# --------------------------------------------------------------------------
# Piezas reutilizables
# --------------------------------------------------------------------------

def titulo(texto: str, tam: int = 15) -> ft.Text:
    return ft.Text(texto, size=tam, weight=ft.FontWeight.W_600, color=TEXTO)


def tenue(texto: str, tam: int = 12) -> ft.Text:
    return ft.Text(texto, size=tam, color=TENUE)


def tarjeta(contenido, padding: int = 16) -> ft.Container:
    return ft.Container(
        content=contenido,
        bgcolor=PANEL,
        border=ft.Border.all(1, BORDE),
        border_radius=10,
        padding=padding,
    )


def barra_uso(ruta: str) -> ft.Container:
    """Una unidad con su ocupacion. El rojo aparece solo cuando aprieta."""
    total, usado, libre = motor.uso_disco(ruta)
    if total == 0:
        return ft.Container()
    frac = usado / total
    color = PELIGRO if frac > 0.9 else (ACENTO if frac > 0.75 else OK)
    return ft.Container(
        content=ft.Column(
            [
                ft.Row(
                    [
                        ft.Text(ruta, size=13, weight=ft.FontWeight.W_600, color=TEXTO),
                        ft.Text(f"{humano(libre)} libres", size=12, color=color),
                    ],
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                ),
                ft.Container(
                    content=ft.Container(bgcolor=color, border_radius=3, height=6,
                                         width=max(2, int(220 * frac))),
                    bgcolor=BORDE, border_radius=3, height=6, width=220,
                    alignment=ft.Alignment.CENTER_LEFT,
                ),
                tenue(f"{humano(usado)} de {humano(total)}", 11),
            ],
            spacing=6,
        ),
        width=240,
    )


ANCHO_CASILLA = 44
ANCHO_DIAS = 110
ANCHO_TAM = 95


class Fila(ft.Container):
    """Una linea seleccionable: casilla, nombre, ruta, tamano y antiguedad."""

    def __init__(self, item: Item, al_marcar, marcada=False, procesada=False):
        self.item = item
        self.ruta = item.ruta
        self.tam = item.tam
        self.bloqueada = procesada or item.intocable or item.fijo

        self.casilla = ft.Checkbox(
            value=False if self.bloqueada else marcada, disabled=self.bloqueada,
            fill_color=RELLENO, check_color=FONDO,
            on_change=lambda e: al_marcar(self, e.control.value),
        )

        if item.fijo:
            detalle = "conservar"
        elif item.intocable:
            detalle = "bloqueado"
        elif procesada:
            detalle = "ya procesado"
        elif item.dias < 0:
            detalle = "sin datos"
        else:
            detalle = f"{item.dias} d"

        color_nombre = TENUE if self.bloqueada else TEXTO
        icono = None
        if item.es_carpeta:
            icono = (I.FOLDER, TENUE)
        elif item.nube:
            icono = (I.CLOUD_QUEUE, ACENTO)
        elif item.intocable:
            icono = (I.LOCK_OUTLINE, PELIGRO)
        elif item.motivo:
            icono = (I.INFO_OUTLINE, ACENTO)

        lineas = [
            ft.Text(item.nombre, size=13, color=color_nombre, max_lines=1,
                    overflow=ft.TextOverflow.ELLIPSIS),
            ft.Text(item.carpeta, size=11, color=TENUE, max_lines=1,
                    overflow=ft.TextOverflow.ELLIPSIS),
        ]
        # El aviso solo se construye si existe: una fila sin aviso pasa de
        # siete controles a cuatro, y hay cientos en pantalla.
        if item.motivo and icono:
            lineas.append(ft.Row(
                [ft.Icon(icon=icono[0], size=12, color=icono[1]),
                 ft.Text(item.motivo, size=11, color=icono[1],
                         max_lines=2, expand=True)],
                spacing=5))

        super().__init__(
            content=ft.Row(
                [
                    ft.Container(content=self.casilla, width=ANCHO_CASILLA),
                    ft.Column(lineas, spacing=1, expand=True),
                    ft.Text(detalle, size=11, color=TENUE, width=ANCHO_DIAS,
                            text_align=ft.TextAlign.RIGHT),
                    ft.Text(humano(item.tam), size=13, color=TEXTO, width=ANCHO_TAM,
                            text_align=ft.TextAlign.RIGHT),
                ],
                spacing=8,
            ),
            padding=ft.Padding.symmetric(horizontal=10, vertical=4),
            border=ft.Border.only(bottom=ft.BorderSide(1, LINEA)),
        )


# --------------------------------------------------------------------------
# Datos de un analisis, calculados una sola vez
# --------------------------------------------------------------------------

@dataclass
class Datos:
    """Antes cada cambio de seccion recalculaba motor.basura() sobre la lista
    completa de archivos. Con medio millon de archivos eso son segundos de
    parpadeo cada vez que pulsas en el menu. Ahora se calcula al terminar el
    analisis y las secciones solo leen."""
    resultado: motor.Resultado | None = None
    grupos_dup: list = field(default_factory=list)
    basura: dict = field(default_factory=dict)
    programas: list = field(default_factory=list)
    versiones: list = field(default_factory=list)
    restos: list = field(default_factory=list)
    mayores: list = field(default_factory=list)
    olvidados: list = field(default_factory=list)
    papelera: tuple[int, int] = (0, 0)


# --------------------------------------------------------------------------
# Aplicacion
# --------------------------------------------------------------------------

class Discan:
    SECCIONES = [
        ("resumen", "Resumen", I.PIE_CHART_OUTLINE),
        ("grandes", "Archivos grandes", I.STRAIGHTEN),
        ("olvidados", "Sin abrir hace tiempo", I.HISTORY_TOGGLE_OFF),
        ("duplicados", "Duplicados", I.CONTENT_COPY),
        ("basura", "Basura reconocida", I.CLEANING_SERVICES),
        ("programas", "Programas instalados", I.APPS),
        ("versiones", "Versiones repetidas", I.LAYERS_OUTLINED),
        ("restos", "Restos de programas", I.FOLDER_OFF_OUTLINED),
        ("actividad", "Actividad", I.RECEIPT_LONG),
    ]

    # Secciones que listan archivos y por tanto llevan cabecera ordenable.
    # Lo grande y lo olvidado es tuyo: se ofrece moverlo, nunca borrarlo. Y
    # la basura no tiene sentido llevarsela a otra unidad.
    SOLO_MOVER = {"grandes", "olvidados"}
    SOLO_BORRAR = {"basura"}

    CON_TABLA = {"grandes", "olvidados", "duplicados", "basura", "restos"}

    COLUMNAS = [("nombre", "Nombre"), ("carpeta", "Carpeta"),
                ("dias", "Antiguedad"), ("tam", "Tamano")]

    CLAVES = {
        "nombre": lambda it: it.nombre.lower(),
        "carpeta": lambda it: it.carpeta.lower(),
        "dias": lambda it: it.dias,
        "tam": lambda it: it.tam,
    }

    def __init__(self, page: ft.Page):
        self.page = page
        self.escaner = motor.Escaner()
        self.diario = motor.Diario()
        self.diario.recortar()

        self.datos = Datos()
        self.carpetas_prog: dict[str, str] = {}
        # Una seleccion {ruta: tamano} por seccion. Con una sola para todas,
        # lo marcado en Archivos grandes para mover se iba a la papelera al
        # limpiar la basura.
        self.selecciones: dict[str, dict[str, int]] = {}
        self.procesados: set[str] = set()     # ya movidos o borrados
        self.movimientos: list[tuple[str, str]] = []   # (origen, destino)
        # Solo lo ultimo: el historial completo esta en el diario.
        self.registro: deque[tuple[str, bool, str]] = deque(maxlen=2000)
        self.cuenta = {True: 0, False: 0}
        self.ocupado = False
        self.escaneando = False
        self.cancelar_peticion = False

        self.bloques: list[Bloque] = []
        # Construir los Item de una seccion cuesta ~1,4 s en un disco con
        # medio millon de archivos. Se hace una vez y se guarda: volver a
        # una seccion ya visitada es instantaneo.
        self.cache_bloques: dict[str, list[Bloque]] = {}
        self.titulos_cache: dict[str, tuple[str, str]] = {}
        self.filas: dict[str, Fila] = {}
        self._vista: tuple | None = None      # (criterios, bloques ordenados)
        self.seccion = "resumen"
        self.limite = PAGINA
        self.orden = ("tam", True)            # campo, de mayor a menor
        self.filtro = ""
        self._temporizador: threading.Timer | None = None

        self.construir()

    @property
    def seleccion(self) -> dict[str, int]:
        return self.selecciones.setdefault(self.seccion, {})

    # ---------------------------------------------------------------- UI

    def construir(self) -> None:
        p = self.page
        p.title = "Discan"
        p.bgcolor = FONDO
        p.padding = 0
        p.theme_mode = ft.ThemeMode.DARK
        if FUENTE:
            p.theme = ft.Theme(font_family=FUENTE)
        ajustar_ventana(p)

        self.estado = ft.Text("Elige donde buscar y pulsa Analizar.",
                              size=12, color=TENUE)
        self.progreso = ft.ProgressBar(width=260, color=ACENTO, bgcolor=BORDE,
                                       visible=False)

        self.raices = ft.Column(spacing=2)
        for ruta in motor.unidades_disponibles():
            self.raices.controls.append(
                ft.Checkbox(label=ruta, value=ruta.upper().startswith("C"),
                            fill_color=RELLENO, check_color=FONDO,
                            label_style=ft.TextStyle(size=13, color=TEXTO))
            )
        self.solo_personal = ft.Checkbox(
            label="Solo mi carpeta", value=False,
            fill_color=RELLENO, check_color=FONDO,
            label_style=ft.TextStyle(size=12, color=TEXTO),
        )
        self.nota_personal = ft.Container(
            content=ft.Text("Ignora el resto del disco. Mucho mas rapido.",
                            size=11, color=TENUE, max_lines=2),
            padding=ft.Padding.only(left=42, top=0), width=200,
        )

        self.boton_analizar = ft.Button(
            content="Analizar", icon=I.RADAR, on_click=self.analizar,
            style=ft.ButtonStyle(bgcolor=ACENTO, color=FONDO,
                                 shape=ft.RoundedRectangleBorder(radius=8)),
            height=40,
        )

        self.discos = ft.Row(spacing=14, wrap=True)
        self.refrescar_discos()

        self.nav = ft.Column(spacing=2)
        self.lista = ft.ListView(spacing=0, expand=True, padding=0)
        self.cabecera_seccion = titulo("Resumen", 17)
        self.sub_seccion = tenue("")

        self.buscador = ft.TextField(
            hint_text="Filtrar por nombre o carpeta", height=36, text_size=12,
            content_padding=ft.Padding.symmetric(horizontal=10, vertical=4),
            border_color=BORDE, focused_border_color=ACENTO, color=TEXTO,
            width=280, on_change=self.al_buscar, visible=False,
        )
        self.cabecera_tabla = ft.Container(visible=False)

        self.destino = ft.TextField(
            value=self.destino_sugerido(), height=40, text_size=12,
            content_padding=10, border_color=BORDE, focused_border_color=ACENTO,
            color=TEXTO, expand=True, hint_text="Destino en otra unidad",
        )
        self.selector = ft.Dropdown(
            width=210, dense=True, text_size=12, border_color=BORDE,
            color=TEXTO, hint_text="Unidad de destino",
            on_select=self.al_elegir_unidad)
        self.refrescar_unidades()
        self.resumen_sel = ft.Text("Nada seleccionado", size=12, color=TENUE)
        self.boton_quitar = ft.TextButton(
            content="Quitar seleccion", on_click=self.limpiar_seleccion,
            style=ft.ButtonStyle(color=TENUE))
        self.boton_mover = ft.Button(
            content="Mover", icon=I.DRIVE_FILE_MOVE_OUTLINE, on_click=self.mover,
            style=ft.ButtonStyle(bgcolor=ACENTO, color=FONDO,
                                 shape=ft.RoundedRectangleBorder(radius=8)))
        self.boton_papelera = ft.Button(
            content="Enviar a la papelera", icon=I.DELETE_OUTLINE,
            on_click=self.papelera,
            style=ft.ButtonStyle(bgcolor=PELIGRO, color="#1A0F0E",
                                 shape=ft.RoundedRectangleBorder(radius=8)))

        # Panel que sustituye a la barra de acciones mientras se trabaja.
        self.texto_op = ft.Text("", size=12, color=TEXTO)
        self.detalle_op = ft.Text("", size=11, color=TENUE)
        self.barra_op = ft.ProgressBar(value=0, color=ACENTO, bgcolor=BORDE,
                                       expand=True, height=6)
        self.boton_cancelar = ft.TextButton(
            content="Cancelar", on_click=self.cancelar_operacion,
            style=ft.ButtonStyle(color=PELIGRO))
        self.panel_op = ft.Container(
            content=ft.Column(
                [
                    ft.Row([self.texto_op, ft.Container(expand=True),
                            self.detalle_op, self.boton_cancelar], spacing=10),
                    self.barra_op,
                ],
                spacing=8),
            bgcolor=PANEL, border=ft.Border.only(top=ft.BorderSide(1, BORDE)),
            padding=ft.Padding.symmetric(horizontal=18, vertical=12),
            visible=False,
        )

        self.boton_definitivo = ft.Button(
            content="Borrar definitivamente", icon=I.DELETE_FOREVER,
            on_click=self.borrar_definitivo,
            style=ft.ButtonStyle(bgcolor=ACENTO, color=FONDO,
                                 shape=ft.RoundedRectangleBorder(radius=8)))
        self.caja_destino = ft.Row(
            [self.selector, ft.Container(width=200, content=self.destino)],
            spacing=8)
        self.acciones = ft.Container(
            content=ft.Row(
                [
                    self.resumen_sel,
                    ft.Container(expand=True),
                    self.boton_quitar,
                    self.caja_destino,
                    self.boton_mover,
                    self.boton_papelera,
                    self.boton_definitivo,
                ],
                spacing=10,
            ),
            bgcolor=PANEL, border=ft.Border.only(top=ft.BorderSide(1, BORDE)),
            padding=ft.Padding.symmetric(horizontal=18, vertical=10),
            visible=False,
        )

        lateral = ft.Container(
            content=ft.Column(
                [
                    ft.Row([ft.Icon(icon=I.DONUT_LARGE, color=ACENTO, size=20),
                            titulo("Discan", 18),
                            ft.Text(VERSION, size=10, color=TENUE)], spacing=8),
                    ft.Container(height=14),
                    tenue("Donde buscar", 11),
                    self.raices,
                    self.solo_personal,
                    self.nota_personal,
                    ft.Container(height=10),
                    self.boton_analizar,
                    self.progreso,
                    ft.Container(height=18),
                    self.nav,
                ],
                spacing=6, scroll=ft.ScrollMode.AUTO,
            ),
            width=250, bgcolor=PANEL, padding=18,
            border=ft.Border.only(right=ft.BorderSide(1, BORDE)),
        )

        principal = ft.Column(
            [
                ft.Container(
                    content=ft.Column(
                        [self.discos, ft.Container(height=4), self.estado], spacing=8),
                    padding=ft.Padding.only(left=22, right=22, top=18, bottom=12),
                ),
                ft.Container(
                    content=ft.Row(
                        [ft.Column([self.cabecera_seccion, self.sub_seccion],
                                   spacing=2, expand=True),
                         self.buscador],
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER),
                    padding=ft.Padding.only(left=22, right=22, bottom=8),
                ),
                self.cabecera_tabla,
                ft.Container(content=self.lista, expand=True,
                             padding=ft.Padding.only(left=12, right=12)),
                self.panel_op,
                self.acciones,
            ],
            spacing=0, expand=True,
        )

        p.add(ft.Row([lateral, principal], spacing=0, expand=True))
        self.pintar_nav(actualizar=False)
        self.mostrar_bienvenida()
        self.page.update()

    def refrescar_unidades(self) -> None:
        self.selector.options = [
            ft.DropdownOption(key=u, text=f"{u}  {humano(libre)} libres")
            for u, libre in self.unidades_destino()]
        if self.selector.options and not self.selector.value:
            self.selector.value = self.selector.options[0].key

    def unidades_destino(self) -> list[tuple[str, int]]:
        """Unidades donde tiene sentido mover, de mas a menos hueco."""
        otras = [(u, motor.uso_disco(u)[2]) for u in motor.unidades_disponibles()
                 if not u.upper().startswith("C")]
        return sorted([o for o in otras if o[1]], key=lambda o: -o[1])

    def al_elegir_unidad(self, e=None) -> None:
        if self.selector.value:
            self.destino.value = os.path.join(self.selector.value, "Archivado")
            seguro_update(self.destino)

    def destino_sugerido(self) -> str:
        for u, _libre in self.unidades_destino():
            return os.path.join(u, "Archivado")
        # Con una sola unidad no hay sugerencia buena: mover dentro del
        # mismo disco no libera nada.
        return ""

    def refrescar_discos(self) -> None:
        self.discos.controls = [barra_uso(u) for u in motor.unidades_disponibles()]

    # -------------------------------------------------------------- Navegacion

    def pintar_nav(self, actualizar: bool = True) -> None:
        self.nav.controls = []
        for clave, etiqueta, icono in self.SECCIONES:
            activa = clave == self.seccion
            self.nav.controls.append(
                ft.Container(
                    content=ft.Row(
                        [ft.Icon(icon=icono, size=17,
                                 color=ACENTO if activa else TENUE),
                         ft.Text(etiqueta, size=13,
                                 color=TEXTO if activa else TENUE,
                                 weight=ft.FontWeight.W_600 if activa
                                 else ft.FontWeight.NORMAL)],
                        spacing=10),
                    padding=ft.Padding.symmetric(horizontal=10, vertical=9),
                    border_radius=8,
                    bgcolor="#20242F" if activa else None,
                    on_click=lambda e, k=clave: self.ir_a(k),
                )
            )
        if actualizar:
            seguro_update(self.nav)

    def ir_a(self, clave: str) -> None:
        if clave == self.seccion:
            return
        self.seccion = clave
        self.limite = PAGINA
        self.filtro = ""
        self.buscador.value = ""
        self.pintar_nav()
        self.pintar_seccion()
        self.refrescar_acciones()

    # ---------------------------------------------------------------- Escaneo

    def analizar(self, e=None) -> None:
        if self.ocupado or self.escaneando:
            return
        raices = [c.label for c in self.raices.controls if c.value]
        if self.solo_personal.value:
            raices = [str(Path.home())]
        if not raices:
            self.aviso("Marca al menos una unidad o carpeta.")
            return

        self.escaner = motor.Escaner()   # uno nuevo: el anterior pudo cancelarse
        self.escaneando = True
        self.boton_analizar.disabled = True
        self.progreso.visible = True
        self.selecciones.clear()
        # Durante el analisis los botones de accion se esconden: antes se
        # podia borrar sobre una lista que el hilo estaba reemplazando.
        self.acciones.visible = False
        self.page.update()
        # run_thread y no threading.Thread: Flet solo envia los cambios al
        # cliente si el hilo lleva el contexto de la pagina. Con un hilo
        # suelto la ventana se queda congelada hasta que la tocas.
        self.page.run_thread(self._trabajo, raices)

    def _trabajo(self, raices: list[str]) -> None:
        ultimo = [0.0]
        datos = Datos()

        def paso(texto: str, indeterminado: bool = True) -> None:
            self.texto_op.value = texto
            self.estado.value = texto + "..."
            if indeterminado:
                self.barra_op.value = None
            seguro_update(self.texto_op)
            seguro_update(self.estado)
            seguro_update(self.barra_op)

        def progreso(n, carpeta):
            ahora = time.time()
            if ahora - ultimo[0] < 0.25:
                return
            ultimo[0] = ahora
            self.estado.value = f"Leyendo el disco: {n:,} archivos encontrados"
            # Solo se refresca la etiqueta, no la pagina entera.
            seguro_update(self.estado)

        self.texto_op.value = "Analizando"
        self.detalle_op.value = ""
        self.barra_op.value = None
        self.boton_cancelar.disabled = False
        self.panel_op.visible = True
        self.page.update()

        try:
            datos.resultado = self.escaner.recorrer(raices, al_progresar=progreso)

            # Cancelar tiene que cancelarlo todo. Antes se paraba el recorrido
            # y acto seguido empezaba a hashear duplicados durante minutos.
            if self.escaner.cancelado:
                self._fin_analisis(datos, cancelado=True)
                return

            paso("Clasificando resultados")
            archivos = datos.resultado.archivos
            datos.mayores = motor.mayores(archivos, 200)
            datos.olvidados = motor.olvidados(archivos, dias=365)
            datos.basura = motor.basura(archivos)

            def progreso_dup(hechos, total):
                ahora = time.time()
                if ahora - ultimo[0] < 0.25:
                    return
                ultimo[0] = ahora
                self.estado.value = f"Comparando duplicados: {hechos:,} de {total:,}"
                self.barra_op.value = hechos / max(total, 1)
                seguro_update(self.estado)
                seguro_update(self.barra_op)

            def progreso_lectura(leidos, total):
                ahora = time.time()
                if ahora - ultimo[0] < 0.25:
                    return
                ultimo[0] = ahora
                self.estado.value = (f"Comprobando el contenido de los "
                                     f"duplicados: {humano(leidos)} de "
                                     f"{humano(total)}")
                self.barra_op.value = min(1.0, leidos / max(total, 1))
                seguro_update(self.estado)
                seguro_update(self.barra_op)

            paso("Comparando duplicados")
            datos.grupos_dup = motor.duplicados(
                archivos, al_progresar=progreso_dup,
                cancelado=lambda: self.escaner.cancelado,
                al_leer=progreso_lectura)

            if self.escaner.cancelado:
                self._fin_analisis(datos, cancelado=True)
                return

            paso("Revisando programas instalados")
            datos.programas = motor.programas_instalados()
            datos.versiones = motor.versiones_repetidas(datos.programas)
            # Se le pasa la lista ya leida: antes volvia a recorrer el
            # registro entero y a estimar las fechas de cada programa.
            datos.restos = motor.restos_de_programas(instalados=datos.programas)
            datos.papelera = motor.papelera_info()
        except Exception as exc:                       # nunca dejar la ventana colgada
            self.anotar(False, f"Error durante el analisis: {exc}")
            self.aviso(f"El analisis fallo: {exc}", PELIGRO)

        self._fin_analisis(datos)

    def _fin_analisis(self, datos: Datos, cancelado: bool = False) -> None:
        self.datos = datos
        self.carpetas_prog = motor.carpetas_de_programas(datos.programas)
        self._invalidar_cache()
        # La basura pueden ser cientos de miles de filas. Se preparan aqui, en
        # el hilo del analisis, y no al pulsar en el menu: Flet atiende los
        # clics en el mismo hilo que dibuja la ventana.
        self.seccion = "basura"
        self._bloques_cacheados()
        r = datos.resultado
        if r:
            extra = ""
            if r.bytes_en_nube:
                extra = f" - {humano(r.bytes_en_nube)} solo en la nube"
            self.estado.value = (
                ("Analisis cancelado. " if cancelado else "")
                + f"{len(r.archivos):,} archivos - {humano(r.total_bytes)} - "
                f"{r.segundos:.0f}s - {r.errores} sin permiso de lectura" + extra
            )
        self.escaneando = False
        self.progreso.visible = False
        self.panel_op.visible = False
        self.boton_analizar.disabled = False
        self.refrescar_discos()
        self.seccion = "resumen"
        self.limite = PAGINA
        self.pintar_nav(actualizar=False)
        self.pintar_seccion(actualizar=False)
        self.page.update()

    # ------------------------------------------------- Construccion de bloques

    def bloques_de_seccion(self) -> list[Bloque]:
        s = self.seccion
        d = self.datos
        if s == "grandes":
            self._titulos("Archivos grandes",
                          "Los 200 mayores. Marca los que quieras y muevelos a "
                          "otra unidad con mas sitio.")
            return [Bloque("Los 200 archivos mas grandes", self.NOTA_MOVER,
                           [self._item_para_mover(a) for a in d.mayores])]

        if s == "olvidados":
            self._titulos("Sin abrir hace tiempo",
                          "Mas de 20 MB y un ano sin actividad. Candidatos ideales "
                          "para mover, no para borrar.")
            return [Bloque("Grandes y sin actividad en un ano", self.NOTA_MOVER,
                           [self._item_para_mover(a) for a in d.olvidados])]

        if s == "duplicados":
            total = motor.espacio_recuperable(d.grupos_dup)
            self._titulos("Duplicados",
                          f"{len(d.grupos_dup)} grupos identicos. Recuperas "
                          f"{humano(total)} si dejas una copia de cada uno. "
                          f"Los enlaces duros y los archivos de la nube quedan fuera.")
            fuera = []
            for grupo in d.grupos_dup[:200]:
                if len(grupo) < 2:
                    continue
                items = [item_de_archivo(a, fijo=(i == 0))
                         for i, a in enumerate(grupo)]
                fuera.append(Bloque(
                    f"{len(grupo)} copias de {grupo[0].nombre}",
                    "Se marcan todas menos la primera, que se conserva.",
                    items))
            return fuera

        if s == "basura":
            self._titulos("Basura reconocida",
                          f"{humano(sum(a.tam for l in d.basura.values() for a in l))} "
                          f"dentro de carpetas conocidas de temporales y cache.")
            fuera = []
            for cat, lista in sorted(d.basura.items(),
                                     key=lambda x: sum(a.tam for a in x[1]),
                                     reverse=True):
                fuera.append(Bloque(cat, motor.DESCRIPCION_BASURA.get(cat, ""),
                                    # Ya se sabe que son basura: volver a
                                    # evaluarlos uno a uno eran segundos.
                                    [Item(a.ruta, a.tam, a.dias_sin_tocar,
                                          motor.SEGURO) for a in lista]))
            return fuera

        if s == "restos":
            total = sum(r.tam for r in d.restos)
            self._titulos("Restos de programas",
                          f"{humano(total)} en carpetas de AppData y ProgramData sin "
                          f"programa instalado que las reclame. Revisa una por una.")
            items = []
            for r in d.restos:
                nivel, motivo = motor.riesgo(r.ruta)
                items.append(Item(r.ruta, r.tam, r.dias, nivel,
                                  r.aviso or motivo, es_carpeta=True))
            return [Bloque("Carpetas huerfanas",
                           "Revisa una por una antes de marcarlas: alguna puede "
                           "guardar ajustes o partidas de un programa que "
                           "reinstalaras. Las que avisan de datos tuyos, mejor "
                           "moverlas que borrarlas.", items)]
        return []

    NOTA_MOVER = ("\"Seleccionar todo\" deja fuera la basura y lo que pertenece "
                  "a programas y juegos, porque moverlo los estropearia.")

    def _item_para_mover(self, a: motor.Archivo) -> Item:
        it = item_de_archivo(a)
        if not it.intocable:
            motivo = ("es basura: no la muevas, limpiala"
                      if it.nivel == motor.SEGURO
                      else motor.no_mover(a.ruta, self.carpetas_prog))
            if motivo:
                it.motivo, it.a_mano = motivo, True
        return it

    def _bloques_cacheados(self) -> list[Bloque]:
        s = self.seccion
        if s not in self.cache_bloques:
            self.cache_bloques[s] = self.bloques_de_seccion()
            self.titulos_cache[s] = (self.cabecera_seccion.value,
                                     self.sub_seccion.value)
        else:
            self.cabecera_seccion.value, self.sub_seccion.value = self.titulos_cache[s]
        return self.cache_bloques[s]

    def _invalidar_cache(self) -> None:
        """Tras mover o borrar, lo que se ve ya no corresponde al disco."""
        self._vista = None
        self.cache_bloques.clear()
        self.titulos_cache.clear()

    # ---------------------------------------------------------------- Pintado

    def mostrar_bienvenida(self) -> None:
        self.buscador.visible = False
        self.cabecera_tabla.visible = False
        self.lista.controls = [
            ft.Container(
                content=ft.Column(
                    [
                        titulo("Sin analizar todavia", 16),
                        tenue("Marca las unidades a la izquierda y pulsa Analizar. "
                              "Un disco de sistema completo suele tardar entre uno "
                              "y cinco minutos.", 13),
                        ft.Container(height=10),
                        tenue("Nada se borra sin que tu lo confirmes. Tus archivos "
                              "van siempre a la papelera; solo los temporales y "
                              "las caches se pueden borrar directamente.", 12),
                    ],
                    spacing=6),
                padding=24)
        ]

    def pintar_seccion(self, actualizar: bool = True) -> None:
        self.filas = {}
        if self.seccion == "actividad":
            self.buscador.visible = False
            self.cabecera_tabla.visible = False
            self._actividad()
        elif self.seccion == "resumen":
            self.buscador.visible = False
            self.cabecera_tabla.visible = False
            if not self.datos.resultado:
                self.mostrar_bienvenida()
            else:
                self._resumen()
        elif self.seccion in ("programas", "versiones"):
            self.buscador.visible = False
            self.cabecera_tabla.visible = False
            (self._programas if self.seccion == "programas" else self._versiones)()
        else:
            if not self.datos.resultado:
                self.mostrar_bienvenida()
            else:
                self.bloques = self._bloques_cacheados()
                self.buscador.visible = True
                self._pintar_cabecera_tabla()
                self._render_tabla()
        if actualizar:
            self.page.update()

    def _titulos(self, t: str, s: str) -> None:
        self.cabecera_seccion.value = t
        self.sub_seccion.value = s

    # --------------------------------------------------- Cabecera ordenable

    def _boton_orden(self, campo: str, etiqueta: str, ancho=None, expandir=False):
        activo = self.orden[0] == campo
        flecha = I.ARROW_DOWNWARD if self.orden[1] else I.ARROW_UPWARD
        fila = [ft.Text(etiqueta, size=11,
                        color=ACENTO if activo else TENUE,
                        weight=ft.FontWeight.W_600 if activo else ft.FontWeight.NORMAL)]
        if activo:
            fila.append(ft.Icon(icon=flecha, size=12, color=ACENTO))
        return ft.Container(
            content=ft.Row(fila, spacing=3,
                           alignment=ft.MainAxisAlignment.END if ancho
                           else ft.MainAxisAlignment.START),
            width=ancho, expand=expandir,
            padding=ft.Padding.symmetric(horizontal=4, vertical=6),
            border_radius=6,
            on_click=lambda e, c=campo: self.ordenar_por(c),
        )

    def _pintar_cabecera_tabla(self) -> None:
        self.cabecera_tabla.visible = True
        self.cabecera_tabla.bgcolor = PANEL
        self.cabecera_tabla.border = ft.Border.only(
            top=ft.BorderSide(1, BORDE), bottom=ft.BorderSide(1, BORDE))
        self.cabecera_tabla.padding = ft.Padding.only(left=22, right=22)
        self.cabecera_tabla.content = ft.Row(
            [
                ft.Container(width=ANCHO_CASILLA),
                ft.Row([self._boton_orden("nombre", "Nombre"),
                        ft.Text("/", size=11, color=BORDE),
                        self._boton_orden("carpeta", "Carpeta")],
                       spacing=2, expand=True),
                self._boton_orden("dias", "Antiguedad", ancho=ANCHO_DIAS),
                self._boton_orden("tam", "Tamano", ancho=ANCHO_TAM),
            ],
            spacing=8,
        )

    def ordenar_por(self, campo: str) -> None:
        if self.orden[0] == campo:
            self.orden = (campo, not self.orden[1])
        else:
            # Numeros de mayor a menor, texto de la A a la Z: es lo que
            # espera cualquiera al pulsar una columna por primera vez.
            self.orden = (campo, campo in ("tam", "dias"))
        self.limite = PAGINA
        self._pintar_cabecera_tabla()
        seguro_update(self.cabecera_tabla)
        self.page.run_thread(self._render_tabla_y_actualizar)

    # --------------------------------------------------------- Filtro de texto

    def al_buscar(self, e=None) -> None:
        # Repintar en cada tecla con miles de elementos se nota. Se espera a
        # que el usuario deje de escribir un momento.
        if self._temporizador:
            self._temporizador.cancel()
        texto = (self.buscador.value or "").strip().lower()

        def aplicar():
            if texto == self.filtro:
                return
            self.filtro = texto
            self.limite = PAGINA
            self.page.run_thread(self._render_tabla_y_actualizar)

        self._temporizador = threading.Timer(0.3, aplicar)
        self._temporizador.daemon = True
        self._temporizador.start()

    def _render_tabla_y_actualizar(self) -> None:
        self._render_tabla()
        seguro_update(self.lista)

    # ------------------------------------------------------- Render de la lista

    def _bloques_visibles(self) -> list[Bloque]:
        """Filtrados y ordenados. Se guarda el resultado: marcar una casilla o
        pedir mas filas no obliga a ordenar otra vez cientos de miles."""
        criterios = (self.seccion, self.filtro, self.orden, id(self.bloques))
        if self._vista is None or self._vista[0] != criterios:
            self._vista = (criterios, self._ordenar_bloques())
        return self._vista[1]

    def _ordenar_bloques(self) -> list[Bloque]:
        clave = self.CLAVES[self.orden[0]]
        rev = self.orden[1]
        fuera = []
        for b in self.bloques:
            items = b.items
            if self.filtro:
                items = [i for i in items if self.filtro in i.ruta.lower()]
            if not items and self.filtro:
                continue
            items = sorted(items, key=clave, reverse=rev)
            fuera.append(Bloque(b.titulo, b.nota, items, b.color, b.seleccionable))

        # Los grupos se ordenan por el mismo criterio que sus archivos, para
        # que "de mayor a menor" signifique lo mismo dentro y fuera.
        if self.orden[0] == "tam":
            fuera.sort(key=lambda b: b.total, reverse=rev)
        elif self.orden[0] == "dias":
            fuera.sort(key=lambda b: max((i.dias for i in b.items), default=0),
                       reverse=rev)
        else:
            fuera.sort(key=lambda b: b.titulo.lower(), reverse=rev)
        return fuera

    def _render_tabla(self) -> None:
        self.filas = {}
        controles: list = []
        dibujadas = 0
        ocultas = 0

        if self.seccion == "basura":
            controles.append(self._banda_seguridad())

        for b in self._bloques_visibles():
            controles.append(self.cabecera_grupo(b))
            quedan = max(0, self.limite - dibujadas)
            ocultas += max(0, len(b.items) - quedan)
            for it in b.items[:quedan]:
                f = Fila(it, self.marcar,
                         marcada=it.ruta in self.seleccion,
                         procesada=it.ruta in self.procesados)
                self.filas[it.ruta] = f
                controles.append(f)
                dibujadas += 1

        if ocultas:
            controles.append(ft.Container(
                content=ft.Row([
                    ft.Icon(icon=I.EXPAND_MORE, size=16, color=ACENTO),
                    ft.Text(f"Mostrar {min(ocultas, PAGINA)} mas "
                            f"({ocultas:,} sin dibujar). "
                            f"'Seleccionar todo' los incluye igualmente.",
                            size=12, color=ACENTO),
                ], spacing=8),
                padding=ft.Padding.symmetric(horizontal=12, vertical=14),
                on_click=self.mas_filas))

        if not controles or (len(controles) == 1 and self.seccion == "basura"):
            controles = [ft.Container(
                content=tenue("Nada que mostrar aqui. Buena senal.", 13),
                padding=24)]
        self.lista.controls = controles

    def mas_filas(self, e=None) -> None:
        self.limite += PAGINA
        self._render_tabla()
        seguro_update(self.lista)

    def _banda_seguridad(self) -> ft.Container:
        return ft.Container(
            content=ft.Row([
                ft.Icon(icon=I.VERIFIED_USER_OUTLINED, size=16, color=OK),
                ft.Text("Aqui solo entra lo que vive dentro de una carpeta "
                        "conocida de temporales o de cache del sistema, de un "
                        "navegador o de un programa concreto. Una carpeta tuya "
                        "llamada 'temp' o un .log de tus proyectos ya no cuentan.",
                        size=12, color=TENUE, expand=True, max_lines=4),
            ], spacing=8),
            bgcolor="#14251B", border_radius=8,
            padding=ft.Padding.symmetric(horizontal=12, vertical=10),
            margin=ft.Margin.only(top=4, bottom=2))

    def cabecera_grupo(self, b: Bloque) -> ft.Container:
        """Titulo de un grupo con su total y un boton para marcarlo entero."""
        if b.elegibles is None:
            b.elegibles = self._seleccionables(b.items)
        elegibles = b.elegibles
        marcados = self.seleccion
        todos = (bool(elegibles) and len(marcados) >= len(elegibles)
                 and all(r in marcados for r in elegibles))
        fila = [
            ft.Column([
                ft.Text(f"{b.titulo}  ({len(b.items)})", size=12,
                        color=b.color, weight=ft.FontWeight.W_600),
            ] + ([ft.Text(b.nota, size=11, color=TENUE, max_lines=3)] if b.nota else []),
                spacing=2, expand=True),
            ft.Text(humano(b.total), size=12, color=TENUE),
        ]
        if elegibles and b.seleccionable:
            fila.append(ft.TextButton(
                content="Quitar todo" if todos else "Seleccionar todo",
                on_click=lambda e, el=elegibles, t=todos: self.marcar_grupo(el, not t),
                style=ft.ButtonStyle(color=TENUE if todos else ACENTO)))
        return ft.Container(
            content=ft.Row(fila, spacing=10,
                           vertical_alignment=ft.CrossAxisAlignment.CENTER),
            padding=ft.Padding.only(left=10, right=10, top=14, bottom=4))

    def _seleccionables(self, items: list[Item]) -> dict[str, int]:
        """{ruta: tamano} de lo que marca "Seleccionar todo"."""
        return {i.ruta: i.tam for i in items
                if not i.intocable and not i.fijo and not i.a_mano
                and i.ruta not in self.procesados}

    # -------------------------------------------------------------- Resumen

    def _resumen(self) -> None:
        r = self.datos.resultado
        recuperable = motor.total_recuperable(self.datos.basura,
                                              self.datos.grupos_dup)
        self._titulos("Resumen", f"{len(r.archivos):,} archivos analizados")

        limpiable = sum(self._limpiable().values())
        botones = ft.Row([
            ft.Button(content=f"Limpiar basura ({humano(limpiable)})",
                      icon=I.CLEANING_SERVICES, disabled=not limpiable,
                      on_click=self.limpiar_todo,
                      style=ft.ButtonStyle(
                          bgcolor=ACENTO, color=FONDO,
                          shape=ft.RoundedRectangleBorder(radius=8))),
            ft.Button(content="Elegir archivos grandes para mover",
                      icon=I.DRIVE_FILE_MOVE_OUTLINE,
                      on_click=lambda e: self.ir_a("grandes"),
                      style=ft.ButtonStyle(
                          bgcolor=PANEL, color=TEXTO,
                          shape=ft.RoundedRectangleBorder(radius=8))),
        ], spacing=10, wrap=True)

        cifra = tarjeta(
            ft.Column(
                [
                    tenue("Espacio que puedes recuperar sin pensarlo mucho"),
                    ft.Text(humano(recuperable), size=42,
                            weight=ft.FontWeight.W_700, color=ACENTO),
                    tenue("Suma de basura reconocida y copias duplicadas. "
                          "Los archivos grandes y olvidados van aparte.", 12),
                    ft.Container(height=6),
                    botones,
                ],
                spacing=4),
            padding=22,
        )

        ext = motor.por_extension(r.archivos, 8)
        carp = motor.por_carpeta(r.archivos, 3, 8)
        maximo_e = max((t for _, t, _ in ext), default=1)
        maximo_c = max((t for _, t in carp), default=1)

        def barritas(filas, maximo, ancho=250):
            col = ft.Column(spacing=7)
            for etiqueta, tam, *resto in filas:
                col.controls.append(
                    ft.Column(
                        [
                            ft.Row([ft.Text(etiqueta, size=12, color=TEXTO,
                                            max_lines=1, expand=True,
                                            overflow=ft.TextOverflow.ELLIPSIS),
                                    ft.Text(humano(tam), size=12, color=TENUE)],
                                   spacing=8),
                            ft.Container(
                                content=ft.Container(
                                    bgcolor=ACENTO, height=4, border_radius=2,
                                    width=max(2, int(ancho * tam / maximo))),
                                bgcolor=BORDE, height=4, border_radius=2,
                                width=ancho, alignment=ft.Alignment.CENTER_LEFT),
                        ],
                        spacing=3)
                )
            return col

        self.lista.controls = [
            ft.Container(content=cifra, padding=ft.Padding.only(bottom=14)),
            self._tarjeta_papelera(),
            ft.Row(
                [
                    ft.Container(
                        content=tarjeta(ft.Column(
                            [titulo("Donde esta el peso", 14),
                             ft.Container(height=8),
                             barritas(carp, maximo_c)], spacing=0)),
                        expand=True),
                    ft.Container(
                        content=tarjeta(ft.Column(
                            [titulo("Por tipo de archivo", 14),
                             ft.Container(height=8),
                             barritas(ext, maximo_e)], spacing=0)),
                        expand=True),
                ],
                spacing=14, vertical_alignment=ft.CrossAxisAlignment.START),
            self._nota_no_medido(),
        ]

    def _tarjeta_papelera(self) -> ft.Container:
        """La papelera no se recorre (seria contarla dos veces) pero es lo que
        mas espacio suele tener y lo mas seguro de vaciar. Y sobre todo: hasta
        que no se vacia, todo lo que este programa 'borra' sigue ocupando."""
        tam, n = self.datos.papelera
        if not motor.ES_WINDOWS:
            return ft.Container()
        cuerpo = [
            ft.Icon(icon=I.DELETE_SWEEP, size=20,
                    color=ACENTO if tam else TENUE),
            ft.Column([
                ft.Text(f"Papelera: {humano(tam)} en {n:,} elementos",
                        size=13, color=TEXTO),
                ft.Text("El espacio no se libera de verdad hasta que la vacies. "
                        "Lo que mandes a la papelera desde aqui sigue ocupando "
                        "hasta entonces.", size=11, color=TENUE, max_lines=2),
            ], spacing=2, expand=True),
        ]
        if n:
            cuerpo.append(ft.Button(
                content="Vaciar papelera", icon=I.DELETE_FOREVER,
                on_click=self.confirmar_vaciar_papelera,
                style=ft.ButtonStyle(bgcolor=PANEL, color=PELIGRO,
                                     shape=ft.RoundedRectangleBorder(radius=8))))
        return ft.Container(
            content=ft.Row(cuerpo, spacing=12,
                           vertical_alignment=ft.CrossAxisAlignment.CENTER),
            bgcolor=PANEL, border=ft.Border.all(1, BORDE), border_radius=10,
            padding=ft.Padding.symmetric(horizontal=16, vertical=12),
            margin=ft.Margin.only(bottom=14))

    def _nota_no_medido(self) -> ft.Container:
        r = self.datos.resultado
        partes = ["la papelera", "las carpetas del sistema",
                  "y lo que no se pudo leer por permisos"]
        extra = ""
        if r and r.bytes_en_nube:
            extra = (f" Ademas, {humano(r.bytes_en_nube)} son archivos de "
                     f"OneDrive que solo estan en la nube y no ocupan disco.")
        return ft.Container(
            content=tenue(
                "El total analizado no cuadra con el del Explorador a proposito: "
                "quedan fuera " + ", ".join(partes) + "." + extra, 11),
            padding=ft.Padding.only(left=4, top=14, bottom=8))

    def confirmar_vaciar_papelera(self, e=None) -> None:
        tam, n = self.datos.papelera
        self.confirmar(
            "Vaciar la papelera",
            f"Se eliminaran definitivamente {n:,} elementos y se liberaran "
            f"{humano(tam)}. Esto no se puede deshacer: revisa antes la "
            f"papelera si has borrado algo hoy.",
            self._vaciar_papelera)

    def _vaciar_papelera(self) -> None:
        def tarea():
            try:
                motor.vaciar_papelera()
            except motor.ErrorAccion as exc:
                self.anotar(False, str(exc))
                self.aviso(str(exc), PELIGRO)
                return
            antes = self.datos.papelera[0]
            self.datos.papelera = motor.papelera_info()
            self.anotar(True, f"Papelera vaciada, {humano(antes)} liberados")
            self._invalidar_cache()
            self.diario.anotar("vaciar-papelera", "", detalle=humano(antes))
            self.refrescar_discos()
            self.pintar_seccion()
            self.aviso(f"Papelera vaciada: {humano(antes)} liberados.")
        self.page.run_thread(tarea)

    # ------------------------------------------------------------- Programas

    def _programas(self) -> None:
        progs = self.datos.programas
        self._titulos("Programas instalados",
                      "Ordenados por espacio. Los dias son una estimacion segun la "
                      "fecha de los archivos de su carpeta.")
        controles = []
        for p in progs[:250]:
            dias = "sin datos" if p.dias_sin_actividad < 0 else f"{p.dias_sin_actividad} d"
            color_dias = PELIGRO if p.dias_sin_actividad > 365 else TENUE
            controles.append(
                ft.Container(
                    content=ft.Row([
                        ft.Column([
                            ft.Text(p.nombre, size=13, color=TEXTO, max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS),
                            ft.Text(f"{p.editor}  {p.version}".strip(), size=11,
                                    color=TENUE, max_lines=1),
                        ], spacing=1, expand=True),
                        ft.Text(dias, size=11, color=color_dias, width=90,
                                text_align=ft.TextAlign.RIGHT),
                        ft.Text(humano(p.tam_estimado) if p.tam_estimado else "-",
                                size=13, color=TEXTO, width=95,
                                text_align=ft.TextAlign.RIGHT),
                    ], spacing=8),
                    padding=ft.Padding.symmetric(horizontal=10, vertical=7),
                    border=ft.Border.only(bottom=ft.BorderSide(1, LINEA))))
        if not progs:
            controles = [ft.Container(
                content=tenue("Esta lista solo esta disponible en Windows.", 13),
                padding=24)]
        else:
            controles.append(ft.Container(
                content=tenue("Para desinstalar usa Configuracion > Aplicaciones. "
                              "Discan no ejecuta desinstaladores: hacerlo a ciegas "
                              "puede dejar el sistema a medias.", 12),
                padding=16))
        self.lista.controls = controles

    def _versiones(self) -> None:
        grupos = self.datos.versiones
        limpiables = [g for g in grupos if not g["convive"]]
        total = sum(g["recuperable"] for g in limpiables)
        self._titulos("Versiones repetidas",
                      f"{len(limpiables)} programas instalados mas de una vez. "
                      f"Desinstalando las versiones viejas recuperas {humano(total)}.")
        controles = []

        for g in grupos:
            conservar = g["conservar"]
            cabecera = ft.Row([
                ft.Icon(icon=I.INFO_OUTLINE if g["convive"] else I.LAYERS_OUTLINED,
                        size=16, color=TENUE if g["convive"] else ACENTO),
                ft.Text(g["familia"], size=13, expand=True, max_lines=1,
                        color=TENUE if g["convive"] else TEXTO,
                        weight=ft.FontWeight.W_600,
                        overflow=ft.TextOverflow.ELLIPSIS),
                ft.Text("no tocar" if g["convive"] else humano(g["recuperable"]),
                        size=12, color=TENUE if g["convive"] else ACENTO),
            ], spacing=8)

            detalle = [ft.Text(g["motivo"], size=11, color=TENUE, max_lines=3)]
            if not g["convive"]:
                detalle.append(ft.Row([
                    ft.Icon(icon=I.CHECK, size=14, color=OK),
                    ft.Text(f"Conserva {conservar.version or 'esta'}"
                            f"  -  {humano(conservar.tam_estimado)}",
                            size=12, color=OK)], spacing=6))
                for p in g["quitar"]:
                    dias = ("sin datos" if p.dias_sin_actividad < 0
                            else f"{p.dias_sin_actividad} dias sin usar")
                    detalle.append(ft.Row([
                        ft.Icon(icon=I.CLOSE, size=14, color=PELIGRO),
                        ft.Text(f"Desinstala {p.nombre}"
                                + ("" if p.version in p.nombre
                                   else f" ({p.version})"), size=12, color=TEXTO,
                                expand=True, max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS),
                        ft.Text(dias, size=11, color=TENUE),
                        ft.Text(humano(p.tam_estimado), size=11, color=TENUE,
                                width=80, text_align=ft.TextAlign.RIGHT),
                    ], spacing=8))

            controles.append(ft.Container(
                content=ft.Column([cabecera] + detalle, spacing=6),
                padding=ft.Padding.symmetric(horizontal=12, vertical=10),
                border=ft.Border.only(bottom=ft.BorderSide(1, LINEA))))

        if not grupos:
            controles = [ft.Container(
                content=tenue("No hay ningun programa instalado dos veces.", 13),
                padding=24)]
        else:
            controles.append(ft.Container(
                content=tenue("Discan no desinstala nada. Copia el nombre y "
                              "quitalo desde Configuracion > Aplicaciones, que "
                              "es donde el desinstalador del programa limpia "
                              "tambien sus ajustes y su entrada del registro.", 12),
                padding=16))
        self.lista.controls = controles

    # ------------------------------------------------------------- Actividad

    LOG_VISIBLE = 120   # filas dibujadas; el resto se cuenta, no se pinta

    def _actividad(self) -> None:
        hechos, fallos = self.cuenta[True], self.cuenta[False]
        self._titulos("Actividad",
                      f"{hechos:,} correctas y {fallos:,} con problemas. "
                      f"Queda guardado en {self.diario.ruta}.")
        controles = []

        if self.movimientos and not self.ocupado:
            controles.append(ft.Container(
                content=ft.Row([
                    ft.Icon(icon=I.UNDO, size=18, color=ACENTO),
                    ft.Column([
                        ft.Text(f"{len(self.movimientos)} archivos movidos en "
                                f"esta sesion", size=13, color=TEXTO),
                        ft.Text("Se pueden devolver a su carpeta original si "
                                "ninguno se ha vuelto a tocar.",
                                size=11, color=TENUE),
                    ], spacing=2, expand=True),
                    ft.Button(
                        content="Deshacer movimientos", icon=I.UNDO,
                        on_click=self.confirmar_deshacer,
                        style=ft.ButtonStyle(
                            bgcolor=PANEL, color=ACENTO,
                            shape=ft.RoundedRectangleBorder(radius=8))),
                ], spacing=12, vertical_alignment=ft.CrossAxisAlignment.CENTER),
                bgcolor=PANEL, border=ft.Border.all(1, BORDE), border_radius=10,
                padding=ft.Padding.symmetric(horizontal=14, vertical=10),
                margin=ft.Margin.only(top=6, bottom=6)))

        # Dibujar 130.000 filas no lo aguanta ninguna interfaz, y ademas
        # nadie las lee. Se ensenan las ultimas y se cuentan las demas.
        visibles = list(self.registro)[-self.LOG_VISIBLE:]
        ocultas = hechos + fallos - len(visibles)
        if ocultas > 0:
            controles.append(ft.Container(
                content=tenue(f"{ocultas:,} operaciones anteriores no se "
                              f"muestran aqui; estan todas en el archivo.", 11),
                padding=ft.Padding.symmetric(horizontal=10, vertical=8)))
        for hora, ok, texto in reversed(visibles):
            controles.append(
                ft.Container(
                    content=ft.Row([
                        ft.Icon(icon=I.CHECK if ok else I.CLOSE, size=15,
                                color=OK if ok else PELIGRO),
                        ft.Text(hora, size=11, color=TENUE, width=58),
                        ft.Text(texto, size=12, color=TEXTO, expand=True,
                                max_lines=2,
                                overflow=ft.TextOverflow.ELLIPSIS),
                    ], spacing=10),
                    padding=ft.Padding.symmetric(horizontal=10, vertical=6),
                    border=ft.Border.only(bottom=ft.BorderSide(1, LINEA))))
        if not self.registro:
            controles = [ft.Container(
                content=tenue("Todavia no se ha movido ni borrado nada.", 13),
                padding=24)]
        self.lista.controls = controles

    def anotar(self, ok: bool, texto: str) -> None:
        self.registro.append((time.strftime("%H:%M:%S"), ok, texto))
        self.cuenta[ok] += 1

    # -------------------------------------------------------------- Seleccion

    def marcar(self, fila: Fila, valor: bool) -> None:
        if self.ocupado or fila.bloqueada:
            return
        if valor:
            self.seleccion[fila.ruta] = fila.tam
        else:
            self.seleccion.pop(fila.ruta, None)
        # Solo cambia la barra de abajo: no hace falta repintar la lista.
        self.refrescar_acciones()

    def marcar_grupo(self, elementos, valor: bool) -> None:
        if self.ocupado:
            return
        marcados = self.seleccion
        if valor:
            marcados.update(elementos)
        else:
            for ruta in elementos:
                marcados.pop(ruta, None)
        # Un solo envio con la lista entera: las casillas se reconstruyen
        # a partir de self.seleccion, no hay que tocarlas una a una.
        self._render_tabla()
        seguro_update(self.lista)
        self.refrescar_acciones()

    def refrescar_acciones(self) -> None:
        n = len(self.seleccion)
        visible = n > 0 and not self.ocupado and not self.escaneando
        if n:
            self.resumen_sel.value = (
                f"{n:,} elementos seleccionados - {humano(sum(self.seleccion.values()))}")
            seguro_update(self.resumen_sel)
        self.acciones.visible = visible
        borrar = self.seccion not in self.SOLO_MOVER
        mover = self.seccion not in self.SOLO_BORRAR
        self.boton_papelera.visible = borrar
        self.boton_definitivo.visible = self.seccion == "basura"
        self.boton_mover.visible = self.caja_destino.visible = mover
        seguro_update(self.acciones)

    def limpiar_seleccion(self, e=None) -> None:
        self.seleccion.clear()
        self._render_tabla()
        seguro_update(self.lista)
        self.refrescar_acciones()

    # ---------------------------------------------------------------- Acciones

    def aviso(self, texto: str, color: str = PANEL) -> None:
        self.page.show_dialog(
            ft.SnackBar(content=ft.Text(texto, color=TEXTO), bgcolor=color))

    def confirmar(self, titulo_txt: str, cuerpo: str, al_aceptar,
                  extra: list | None = None) -> None:
        def cerrar(e=None):
            self.page.pop_dialog()

        def aceptar(e):
            cerrar()
            al_aceptar()

        contenido = [ft.Text(cuerpo, color=TENUE, size=13)]
        for linea in (extra or []):
            contenido.append(ft.Row([
                ft.Icon(icon=I.WARNING_AMBER, size=15, color=PELIGRO),
                ft.Text(linea, color=PELIGRO, size=12, expand=True, max_lines=3),
            ], spacing=6))

        dlg = ft.AlertDialog(
            modal=True, bgcolor=PANEL,
            title=ft.Text(titulo_txt, color=TEXTO, size=16),
            content=ft.Column(contenido, spacing=10, tight=True, width=520),
            actions=[
                ft.TextButton(content="Cancelar", on_click=cerrar,
                              style=ft.ButtonStyle(color=TENUE)),
                ft.TextButton(content="Continuar", on_click=aceptar,
                              style=ft.ButtonStyle(color=ACENTO)),
            ],
        )
        self.page.show_dialog(dlg)

    def _preparar(self, texto: str, calculo) -> None:
        """Lanza en otro hilo lo que hay que calcular antes de preguntar. Con
        cientos de miles de archivos son segundos, y hacerlo en el propio
        clic dejaba la ventana congelada. `calculo` devuelve la funcion que
        abre el dialogo, o None."""
        if self.ocupado or self.escaneando:
            return
        self._bloquear(True)
        self.texto_op.value = texto
        self.detalle_op.value = ""
        self.barra_op.value = None
        self.boton_cancelar.visible = False
        self.page.update()

        def tarea():
            seguir = None
            try:
                seguir = calculo()
            except Exception as exc:
                self.aviso(f"Error inesperado: {exc}", PELIGRO)
            self.boton_cancelar.visible = True
            self._bloquear(False)
            self.page.update()
            if seguir:
                seguir()

        self.page.run_thread(tarea)

    # A partir de aqui la papelera de Windows se eterniza.
    MUCHOS = 20_000

    def papelera(self, e=None) -> None:
        marcados = self.seleccion

        def calculo():
            # Hay que comprobar que no se lleva por delante todas las copias
            # de un duplicado.
            salvadas = motor.ultimas_copias(marcados, self.datos.grupos_dup)
            rutas = [r for r in marcados if r not in salvadas]
            if not rutas:
                return lambda: self.aviso(
                    "Lo marcado es la ultima copia que queda de un duplicado. "
                    "Si de verdad quieres borrarla, vuelve a analizar antes.",
                    PELIGRO)
            # Si el volumen no tiene papelera, "a la papelera" seria mentira.
            avisos = motor.avisos_papelera(rutas, marcados)
            if len(rutas) > self.MUCHOS:
                avisos.insert(0, "Son muchos archivos: la papelera de Windows "
                                 "puede tardar horas. Para temporales y caches "
                                 "usa Borrar definitivamente, en Basura "
                                 "reconocida.")
            if salvadas:
                nombres = [os.path.basename(r.rstrip("\\/"))
                           for r in sorted(salvadas)]
                lista = ", ".join(nombres[:3]) + (
                    f" y {len(nombres) - 3} mas" if len(nombres) > 3 else "")
                avisos.insert(0, f"Se quedan sin borrar, para no perder todas "
                                 f"las copias de un duplicado: {lista}.")

            def ejecutar():
                # Fuera de la seleccion: si siguieran marcadas, un segundo
                # clic borraria la unica copia que queda.
                for r in salvadas:
                    marcados.pop(r, None)
                self._ejecutar("Enviando a la papelera", motor.a_papelera,
                               rutas, tamanos=marcados)

            return lambda: self.confirmar(
                "Enviar a la papelera",
                f"Se moveran {len(rutas):,} elementos a la papelera del "
                "sistema. Puedes recuperarlos desde alli mientras no la "
                "vacies. El espacio no queda libre hasta que la vacies.",
                ejecutar, extra=avisos)

        self._preparar("Comprobando la seleccion...", calculo)

    def _limpiable(self) -> dict[str, int]:
        """Basura que se puede borrar sin papelera: lo de Descargas no."""
        return {a.ruta: a.tam for cat in motor.CATS_DEFINITIVAS
                for a in self.datos.basura.get(cat, ())}

    def limpiar_todo(self, e=None) -> None:
        self._confirmar_definitivo(None)

    def borrar_definitivo(self, e=None) -> None:
        self._confirmar_definitivo(self.seleccion)

    def _confirmar_definitivo(self, marcados: dict[str, int] | None) -> None:
        def calculo():
            limpiable = self._limpiable()
            tamanos = (limpiable if marcados is None else
                       {r: t for r, t in marcados.items() if r in limpiable})
            if not tamanos:
                return lambda: self.aviso(
                    "Lo marcado esta en Descargas: usa Enviar a la papelera.")
            avisos = []
            abiertos = motor.duenos_abiertos(tamanos)
            if abiertos:
                avisos.append(f"Cierra antes {', '.join(abiertos)}: borrar su "
                              f"cache con el programa abierto puede dejar su "
                              f"perfil a medias.")
            aparte = len(marcados) - len(tamanos) if marcados else 0
            if aparte:
                avisos.append(f"{aparte:,} elementos de Descargas no se "
                              f"borran asi: enviales a la papelera.")
            return lambda: self.confirmar(
                "Borrar definitivamente",
                f"Se borraran {len(tamanos):,} temporales, caches y registros "
                f"({humano(sum(tamanos.values()))}). No pasan por la papelera: "
                "el espacio queda libre al momento, pero no se pueden "
                "recuperar. Los programas los vuelven a crear cuando los "
                "necesitan. Lo que este en uso se salta.",
                lambda: self._ejecutar("Borrando", motor.limpiar_definitivo,
                                       list(tamanos), tamanos=tamanos),
                extra=avisos)

        self._preparar("Comprobando la seleccion...", calculo)

    def mover(self, e=None) -> None:
        destino = (self.destino.value or "").strip()
        if not destino:
            self.aviso("Elige una unidad o escribe una carpeta de destino.")
            return
        if not os.path.isabs(destino):
            self.aviso("Escribe la ruta completa, con su unidad. "
                       "Por ejemplo D:\\Archivado")
            return
        marcados = self.seleccion

        def calculo():
            rutas = list(marcados)
            fuera = [r for r in rutas if not motor.mismo_volumen(r, destino)]
            pesan = sum(marcados[r] for r in fuera)
            unidad = os.path.splitdrive(os.path.abspath(destino))[0] + os.sep
            libre = motor.uso_disco(unidad)[2]
            avisos = []
            if libre and pesan > libre:
                return lambda: self.aviso(
                    f"No cabe: hacen falta {humano(pesan)} y en {unidad} "
                    f"quedan {humano(libre)}.", PELIGRO)
            if len(fuera) < len(rutas):
                avisos.append(f"{len(rutas) - len(fuera):,} elementos ya estan "
                              f"en la unidad de destino: moverlos no libera "
                              f"espacio.")
            delicados = sum(1 for r in rutas
                            if motor.no_mover(r, self.carpetas_prog))
            if delicados:
                avisos.append(f"{delicados:,} pertenecen a programas o juegos, "
                              f"que pueden dejar de funcionar. Mejor "
                              f"desinstalalos y reinstalalos en la otra unidad.")
            return lambda: self.confirmar(
                "Mover archivos",
                f"Se moveran {len(rutas):,} elementos a {destino}, conservando "
                f"la estructura de carpetas. Se liberan {humano(pesan)} y en "
                f"{unidad} quedaran {humano(max(0, libre - pesan))} libres. Hay "
                "que copiar cada archivo entero, asi que puede tardar varios "
                "minutos. Se puede deshacer desde Actividad.",
                lambda: self._ejecutar("Moviendo archivos", motor.mover,
                                       rutas, destino, tamanos=marcados),
                extra=avisos)

        self._preparar("Comprobando el destino...", calculo)

    def confirmar_deshacer(self, e=None) -> None:
        pares = list(self.movimientos)
        self.confirmar(
            "Deshacer movimientos",
            f"Se devolveran {len(pares)} elementos a su carpeta original. "
            "Los que ya no esten en el destino, o cuyo sitio original este "
            "ocupado, se saltaran y apareceran en Actividad.",
            lambda: self._ejecutar("Devolviendo archivos",
                                   motor.deshacer_movimientos, pares,
                                   deshacer=True))

    def cancelar_operacion(self, e=None) -> None:
        if self.escaneando:
            self.escaner.cancelar()
            self.boton_cancelar.disabled = True
            self.detalle_op.value = "Deteniendo el analisis..."
            seguro_update(self.panel_op)
            return
        # No corta el archivo en curso: termina el actual y no empieza otro.
        # Cortar a mitad dejaria una copia incompleta.
        self.cancelar_peticion = True
        self.boton_cancelar.disabled = True
        self.detalle_op.value = "Cancelando al terminar el archivo actual..."
        seguro_update(self.panel_op)

    def _bloquear(self, si: bool) -> None:
        self.ocupado = si
        for control in (self.boton_mover, self.boton_papelera,
                        self.boton_quitar, self.boton_analizar,
                        self.boton_definitivo, self.selector, self.destino):
            control.disabled = si
        self.panel_op.visible = si
        self.acciones.visible = (not si) and bool(self.seleccion)
        self.boton_cancelar.disabled = False

    def _ejecutar(self, titulo_op: str, funcion, rutas, *extra,
                  deshacer: bool = False,
                  tamanos: dict[str, int] | None = None) -> None:
        if self.ocupado:
            return
        self.cancelar_peticion = False
        # Copia: la seleccion cambia de seccion y se vacia por el camino.
        tamanos = dict(tamanos or {})
        definitivo = funcion is motor.limpiar_definitivo
        self._bloquear(True)
        self.texto_op.value = f"{titulo_op}: preparando..."
        self.detalle_op.value = ""
        self.barra_op.value = 0
        self.seccion = "actividad"
        self.pintar_nav(actualizar=False)
        self.pintar_seccion(actualizar=False)
        self.page.update()

        if deshacer:
            total_bytes = sum(motor.tam_de(d) for _o, d in rutas) or 1
        else:
            total_bytes = sum(tamanos.get(r, 0) for r in rutas) or 1
        estado = {"ultimo_refresco": 0.0, "bytes_previos": 0,
                  "ultimo_log": 0.0, "ok": 0, "mal": 0}

        def progreso(indice, total, nombre, hecho, tam_archivo):
            # El avance global se mide en bytes, no en numero de archivos:
            # un archivo de 2 GB entre veinte pequenos no puede valer 1/21.
            acumulado = estado["bytes_previos"] + hecho
            ahora = time.time()
            # Sin excepcion para "archivo terminado": con miles de archivos
            # pequenos eran miles de repintados por segundo.
            if ahora - estado["ultimo_refresco"] < 0.2:
                return
            estado["ultimo_refresco"] = ahora
            self.texto_op.value = (f"{titulo_op}: {indice:,} de {total:,} "
                                   f"- {nombre}")
            if tam_archivo > 1:
                self.detalle_op.value = (f"{humano(hecho)} de "
                                         f"{humano(tam_archivo)}  -  "
                                         f"{estado['ok']:,} hechos, "
                                         f"{estado['mal']:,} con problemas")
            else:
                self.detalle_op.value = (f"{humano(estado['bytes_previos'])} de "
                                         f"{humano(total_bytes)}")
            self.barra_op.value = min(1.0, acumulado / total_bytes)
            # Tres etiquetas pequenas en vez de toda la pagina.
            seguro_update(self.texto_op)
            seguro_update(self.detalle_op)
            seguro_update(self.barra_op)

        def fin_archivo(ruta, ok, mensaje):
            estado["bytes_previos"] += tamanos.get(ruta, 0)
            nombre = os.path.basename(ruta.rstrip("\\/"))
            if ok:
                estado["ok"] += 1
                if deshacer:
                    self.procesados.discard(mensaje)
                else:
                    if not definitivo:
                        self.procesados.add(ruta)
                    if funcion is motor.mover:
                        self.movimientos.append((ruta, mensaje))
                if not definitivo:     # el diario los tiene uno a uno
                    self.anotar(True, f"{nombre} -> {mensaje}")
            else:
                estado["mal"] += 1
                self.anotar(False, f"{nombre}: {mensaje}")
            # Repintar en cada archivo hace que el trabajo crezca al
            # cuadrado: con miles de elementos la ventana se ahoga.
            ahora = time.time()
            if ahora - estado["ultimo_log"] > 0.7 and self.seccion == "actividad":
                estado["ultimo_log"] = ahora
                self._actividad()
                seguro_update(self.lista)

        def tarea():
            try:
                with self.diario.seguido():
                    hechos, fallos = funcion(
                        rutas, *extra, progreso=progreso,
                        fin_archivo=fin_archivo,
                        cancelado=lambda: self.cancelar_peticion,
                        diario=self.diario)
            except motor.ErrorAccion as exc:
                self.anotar(False, str(exc))
                self._bloquear(False)
                self.pintar_seccion(actualizar=False)
                self.page.update()
                self.aviso(str(exc), PELIGRO)
                return
            except Exception as exc:
                self.anotar(False, f"Error inesperado: {exc}")
                self._bloquear(False)
                self.pintar_seccion(actualizar=False)
                self.page.update()
                self.aviso(f"Error inesperado: {exc}", PELIGRO)
                return

            if deshacer:
                devueltos = set(hechos)
                self.movimientos = [p for p in self.movimientos
                                    if p[1] not in devueltos]
            else:
                # Lo procesado desaparece de los datos, asi que no puede volver
                # a seleccionarse ni contarse en las estadisticas.
                fuera = set(hechos)
                carpetas = {t.ruta for t in self.datos.restos} & fuera
                if carpetas and self.datos.resultado:
                    # Con una carpeta se va todo lo que tenia dentro.
                    fuera.update(a.ruta for a in self.datos.resultado.archivos
                                 if motor.esta_en(a.ruta, carpetas))
                for marcados in self.selecciones.values():
                    for r in fuera & marcados.keys():
                        del marcados[r]
                d = self.datos
                if d.resultado:
                    d.resultado.archivos = [a for a in d.resultado.archivos
                                            if a.ruta not in fuera]
                    d.resultado._total = -1
                    d.mayores = [a for a in d.mayores if a.ruta not in fuera]
                    d.olvidados = [a for a in d.olvidados if a.ruta not in fuera]
                    d.basura = {k: [a for a in v if a.ruta not in fuera]
                                for k, v in d.basura.items()}
                    d.basura = {k: v for k, v in d.basura.items() if v}
                    d.grupos_dup = [[a for a in g if a.ruta not in fuera]
                                    for g in d.grupos_dup]
                    d.grupos_dup = [g for g in d.grupos_dup if len(g) > 1]
                d.restos = [t for t in d.restos if t.ruta not in fuera]

            if motor.ES_WINDOWS:
                self.datos.papelera = motor.papelera_info()

            self._invalidar_cache()
            liberado = sum(tamanos.get(r, 0) for r in hechos)
            if definitivo:
                self.anotar(True, f"{len(hechos):,} archivos de basura borrados, "
                                  f"{humano(liberado)} liberados")
            self.barra_op.value = 1
            self._bloquear(False)
            self.refrescar_discos()
            self.refrescar_unidades()
            self.pintar_seccion(actualizar=False)
            self.refrescar_acciones()
            self.page.update()

            if definitivo:
                resto = (f" {len(fallos):,} se han saltado, normalmente por "
                         f"estar en uso." if fallos else "")
                self.aviso(f"{humano(liberado)} liberados.{resto}")
            elif fallos:
                self.aviso(f"{len(hechos)} hechos, {len(fallos)} con problemas. "
                           f"Mira la seccion Actividad.", PELIGRO)
            elif funcion is motor.a_papelera and hechos:
                self.aviso(f"{len(hechos)} elementos en la papelera. "
                           f"El espacio no se libera hasta vaciarla.")
            else:
                self.aviso(f"{len(hechos)} elementos procesados sin errores.")

        self.page.run_thread(tarea)


def main(page: ft.Page):
    Discan(page)


if __name__ == "__main__":
    ft.run(main)
