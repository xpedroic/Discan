"""
Motor de analisis de disco para Discan.

No depende de la interfaz: se puede usar solo desde consola.
Todo el trabajo pesado (recorrido, hashes, agrupaciones) vive aqui.

Principio de diseno de la version 1.3: nada se marca como "seguro de
borrar" por parecerse a basura. Solo lo es si vive dentro de una carpeta
conocida de temporales o de cache. Una carpeta tuya llamada "temp" ya no
cuenta como basura.
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

# slots reduce mucho la memoria con cientos de miles de archivos,
# pero solo existe desde Python 3.10.
_RANURAS = {"slots": True} if sys.version_info >= (3, 10) else {}

try:
    from send2trash import send2trash
except ImportError:  # el borrado seguro es opcional pero muy recomendable
    send2trash = None

ES_WINDOWS = os.name == "nt"


# --------------------------------------------------------------------------
# Reloj compartido
# --------------------------------------------------------------------------
# time.time() se llamaba una vez por archivo y por repintado. Con medio
# millon de archivos eso son millones de llamadas para calcular siempre lo
# mismo. Se congela al empezar cada analisis: ademas asi todas las cifras
# de "dias sin tocar" de una misma pantalla son coherentes entre si.

_AHORA = time.time()


def refrescar_reloj() -> float:
    global _AHORA
    _AHORA = time.time()
    return _AHORA


def ahora() -> float:
    return _AHORA


# --------------------------------------------------------------------------
# Atributos de archivo de Windows que cambian el significado del tamano
# --------------------------------------------------------------------------

ATTR_SPARSE = 0x00000200          # archivo disperso: ocupa menos de lo que dice
ATTR_OFFLINE = 0x00001000         # OneDrive: "solo en linea"
ATTR_RECALL_OPEN = 0x00040000     # se descarga al abrirlo
ATTR_RECALL_DATA = 0x00400000     # se descarga al leer su contenido
ATTR_NUBE = ATTR_OFFLINE | ATTR_RECALL_OPEN | ATTR_RECALL_DATA


# --------------------------------------------------------------------------
# Modelo de datos
# --------------------------------------------------------------------------

@dataclass(**_RANURAS)
class Archivo:
    ruta: str
    tam: int
    mtime: float
    atime: float
    attrs: int = 0

    @property
    def ext(self) -> str:
        return os.path.splitext(self.ruta)[1].lower()

    @property
    def nombre(self) -> str:
        return os.path.basename(self.ruta)

    @property
    def en_la_nube(self) -> bool:
        """OneDrive "archivos a peticion": dice que ocupa 4 GB y ocupa cero.

        Importa por dos motivos. Uno, sumarlo al espacio usado es mentira.
        Dos, leerlo para calcular su hash obliga a OneDrive a descargarlo
        entero, asi que buscar duplicados podria bajarte decenas de giga y
        llenarte el disco haciendo justo lo contrario de lo que prometemos.
        """
        return bool(self.attrs & ATTR_NUBE)

    @property
    def disperso(self) -> bool:
        return bool(self.attrs & ATTR_SPARSE)

    @property
    def ultimo_uso(self) -> float:
        """En NTFS la fecha de acceso suele estar desactivada por rendimiento.
        Usamos la mas reciente de las dos como aproximacion honesta."""
        return max(self.mtime, self.atime)

    @property
    def dias_sin_tocar(self) -> int:
        return int((_AHORA - self.ultimo_uso) / 86400)


@dataclass
class Programa:
    nombre: str
    version: str = ""
    editor: str = ""
    ubicacion: str = ""
    tam_estimado: int = 0          # bytes
    instalado: str = ""            # AAAAMMDD
    desinstalador: str = ""
    dias_sin_actividad: int = -1   # -1 = desconocido


@dataclass
class Resto:
    """Carpeta de AppData o ProgramData sin programa instalado que la reclame."""
    ruta: str
    tam: int
    dias: int
    aviso: str = ""

    @property
    def nombre(self) -> str:
        return os.path.basename(self.ruta)


@dataclass
class Resultado:
    archivos: list[Archivo] = field(default_factory=list)
    errores: int = 0
    segundos: float = 0.0
    cancelado: bool = False
    _total: int = -1

    @property
    def total_bytes(self) -> int:
        if self._total < 0:
            self._total = sum(a.tam for a in self.archivos)
        return self._total

    @property
    def bytes_en_nube(self) -> int:
        """Lo que dicen ocupar los archivos que en realidad no estan bajados."""
        return sum(a.tam for a in self.archivos if a.en_la_nube)


# --------------------------------------------------------------------------
# Utilidades
# --------------------------------------------------------------------------

_UNIDADES = ("B", "KB", "MB", "GB", "TB")


def humano(n: float) -> str:
    """1234567 -> '1,18 MB'"""
    i = 0
    n = float(n)
    while n >= 1024 and i < len(_UNIDADES) - 1:
        n /= 1024
        i += 1
    if i == 0:
        return f"{int(n)} B"
    # Formato espanol: punto para los miles, coma para los decimales.
    return f"{n:,.2f} {_UNIDADES[i]}".replace(",", "@").replace(".", ",").replace("@", ".")


def uso_disco(ruta: str) -> tuple[int, int, int]:
    """Devuelve (total, usado, libre) en bytes."""
    try:
        t, u, l = shutil.disk_usage(ruta)
        return t, u, l
    except OSError:
        return 0, 0, 0


def unidades_disponibles() -> list[str]:
    """Letras de unidad montadas en Windows; puntos de montaje en otros SO."""
    if ES_WINDOWS:
        letras = []
        for c in "CDEFGHIJKLMNOPQRSTUVWXYZ":
            ruta = f"{c}:\\"
            if os.path.exists(ruta):
                letras.append(ruta)
        return letras
    return ["/"]


def _norm(p: str) -> str:
    """Ruta comparable: minusculas, barras normales, sin barra final."""
    return p.replace("\\", "/").rstrip("/").lower()


def _bajo_n(rn: str, bn: str) -> bool:
    """Igual que _bajo pero con las dos rutas ya normalizadas.

    Normalizar la base en cada comparacion costaba 4,7 us por archivo, que
    en un disco de medio millon de archivos son casi tres segundos cada vez
    que se repinta una seccion. Las bases se normalizan una sola vez al
    arrancar y aqui solo se compara.
    """
    return bool(bn) and (rn == bn or rn.startswith(bn + "/"))


def _bajo(ruta: str, base: str) -> bool:
    """True si `ruta` es `base` o cuelga de ella.

    Compara tramos completos, no subcadenas. Es la diferencia entre
    proteger C:\\Windows y proteger cualquier carpeta que se llame
    "MisWindows".
    """
    if not base:
        return False
    r, b = _norm(ruta), _norm(base)
    return r == b or r.startswith(b + "/")


def _entorno(*nombres: str) -> str:
    for n in nombres:
        v = os.environ.get(n)
        if v:
            return v
    return ""


def _unir(base: str, *partes: str) -> str:
    return os.path.join(base, *partes) if base else ""


# --------------------------------------------------------------------------
# Rutas que nunca se tocan
# --------------------------------------------------------------------------

def _rutas_protegidas() -> list[str]:
    base: list[str] = []
    if ES_WINDOWS:
        for var in ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramW6432"):
            v = os.environ.get(var)
            if v:
                base.append(v)
        datos = _entorno("ProgramData")
        if datos:
            # Los instaladores guardan aqui su copia para reparar y para
            # desinstalar. Borrarlo deja programas que ya no se pueden quitar.
            base.append(os.path.join(datos, "Package Cache"))
        local = _entorno("LOCALAPPDATA")
        if local:
            # Estado de las aplicaciones de la Store. Mezcla cache con datos
            # del usuario y no hay forma fiable de separarlos desde fuera.
            base.append(os.path.join(local, "Packages"))
        sistema = _entorno("SystemDrive")
        if sistema:
            base.append(os.path.join(sistema + "\\", "Recovery"))
    else:
        base = ["/bin", "/sbin", "/usr", "/etc", "/boot", "/lib", "/var/lib"]
    return [b for b in base if b]


PROTEGIDAS = _rutas_protegidas()
PROTEGIDAS_N = [_norm(p) for p in PROTEGIDAS]

# Carpetas que ni siquiera merece la pena recorrer: no se pueden limpiar
# y solo ralentizan el escaneo. La papelera se mide aparte con la API de
# Windows, que da el dato exacto sin recorrer nada.
_OMITIR_TRAMOS = (
    "/windows/winsxs/", "/windows/servicing/", "/windows/installer/",
    "/system volume information/", "/$recycle.bin/", "/$windows.~bt/",
    "/$windows.~ws/", "/onedrivetemp/", "/config.msi/", "/.git/objects/",
)

_OMITIR_RAICES = () if ES_WINDOWS else ("/proc", "/sys", "/dev", "/run", "/snap")


def _omitir(carpeta: str) -> bool:
    n = "/" + _norm(carpeta).lstrip("/") + "/"
    if any(t in n for t in _OMITIR_TRAMOS):
        return True
    return any(_bajo(carpeta, r) for r in _OMITIR_RAICES)


def es_protegida(ruta: str) -> bool:
    return es_protegida_n(_norm(ruta))


def es_protegida_n(rn: str) -> bool:
    return any(_bajo_n(rn, p) for p in PROTEGIDAS_N)


# --------------------------------------------------------------------------
# Donde vive la basura de verdad
# --------------------------------------------------------------------------
# Antes bastaba con que la ruta contuviese "\temp\" o que la extension fuese
# .log para darla por borrable, en cualquier punto del disco. Eso marcaba
# como basura los .log de tus proyectos y cualquier carpeta tuya llamada
# "temp". Ahora hay que estar dentro de una carpeta conocida.

CAT_TEMP = "Temporales"
CAT_CACHE = "Cache de aplicaciones"
CAT_LOG = "Registros y volcados"
CAT_RESTOS = "Descargas a medias"
CAT_INSTALADORES = "Instaladores antiguos"

# Lo que los programas rehacen solos: lo unico que se puede borrar sin pasar
# por la papelera. Lo de Descargas lo bajo el usuario y va siempre a ella.
CATS_DEFINITIVAS = (CAT_TEMP, CAT_CACHE, CAT_LOG)


def _raices_basura() -> list[tuple[str, str]]:
    """Carpetas que son basura enteras, con su categoria."""
    fuera: list[tuple[str, str]] = []

    def anadir(ruta: str, cat: str) -> None:
        if ruta and os.path.isdir(ruta):
            fuera.append((ruta, cat))

    if not ES_WINDOWS:
        for r in ("/tmp", "/var/tmp"):
            anadir(r, CAT_TEMP)
        casa = str(Path.home())
        anadir(os.path.join(casa, ".cache"), CAT_CACHE)
        return fuera

    local = _entorno("LOCALAPPDATA")
    roaming = _entorno("APPDATA")

    for t in dict.fromkeys([_entorno("TEMP", "TMP"), _unir(local, "Temp")]):
        anadir(t, CAT_TEMP)

    for rel in ("CrashDumps", "Microsoft\\Windows\\WER"):
        anadir(_unir(local, rel), CAT_LOG)

    for rel in (
        "D3DSCache",
        "NVIDIA\\DXCache",
        "NVIDIA\\GLCache",
        "NVIDIA Corporation\\NV_Cache",
        "AMD\\DxCache",
        "AMD\\GLCache",
        "Intel\\ShaderCache",
        "Microsoft\\Windows\\INetCache",
        "Microsoft\\Windows\\WebCache",
        "Microsoft\\Windows\\Explorer",        # thumbcache_*.db, se rehace solo
        "Microsoft\\Terminal Server Client\\Cache",
        "pip\\cache",
        "Yarn\\Cache",
        "Steam\\htmlcache",
    ):
        anadir(_unir(local, rel), CAT_CACHE)

    for rel in ("npm-cache", "Code\\Cache", "Code\\CachedData",
                "Code\\CachedExtensionVSIXs", "Code\\logs"):
        anadir(_unir(roaming, rel), CAT_CACHE)

    return fuera


# Carpetas de programas conocidos dentro de las cuales SI vale buscar
# subcarpetas de cache por su nombre. Fuera de estas bases no se mira.
def _bases_cache() -> list[str]:
    if not ES_WINDOWS:
        return []
    local = _entorno("LOCALAPPDATA")
    roaming = _entorno("APPDATA")
    bases = [
        _unir(local, "Google\\Chrome\\User Data"),
        _unir(local, "Microsoft\\Edge\\User Data"),
        _unir(local, "BraveSoftware\\Brave-Browser\\User Data"),
        _unir(local, "Chromium\\User Data"),
        _unir(local, "Vivaldi\\User Data"),
        _unir(local, "Opera Software"),
        _unir(local, "Mozilla\\Firefox\\Profiles"),
        _unir(local, "Microsoft\\Teams"),
        _unir(local, "Slack"),
        _unir(local, "Spotify"),
        _unir(local, "JetBrains"),
        _unir(local, "Unity"),
        _unir(local, "Epic Games"),
        _unir(roaming, "discord"),
        _unir(roaming, "Slack"),
        _unir(roaming, "Microsoft\\Teams"),
        _unir(roaming, "Spotify"),
    ]
    return [b for b in bases if b and os.path.isdir(b)]


# Nombres de carpeta que dentro de esas bases significan cache de verdad.
COMPONENTES_CACHE = {
    "cache", "cache2", "cache_data", "caches", "code cache", "gpucache",
    "cachestorage", "cacheddata", "cachedextensions", "cachedextensionvsixs",
    "shadercache", "dawncache", "graphitedawncache", "startupcache",
    "crashpad", "thumbnails", "js cache", "media cache", "application cache",
    "gpu cache", "component_crx_cache",
}

RAICES_BASURA = _raices_basura()
BASES_CACHE = _bases_cache()
RAICES_BASURA_N = [(_norm(b), cat) for b, cat in RAICES_BASURA]
BASES_CACHE_N = [_norm(b) for b in BASES_CACHE]

MARCAS_DESCARGAS = ("downloads", "descargas", "telechargements", "download")
EXT_INSTALADOR = {".exe", ".msi", ".msix", ".appx"}
EXT_REGISTRO = {".log", ".dmp", ".etl", ".chk", ".tmp", ".old", ".temp"}
# .crdownload solo lo usa Chrome y su familia, asi que vale en cualquier
# carpeta. Las demas extensiones las comparten otros programas (una pieza
# de CAD puede ser .part) y solo cuentan sueltas en Descargas. Las de
# torrent (.!ut) no estan a proposito: esas descargas si se reanudan.
EXT_INCOMPLETO = {".crdownload"}
EXT_INCOMPLETO_DESCARGAS = {".part", ".partial", ".download"}
DIAS_INCOMPLETO = 7


def _suelto_en_descargas_n(rn: str) -> bool:
    """True si el archivo esta directamente en Descargas.

    Lo que hay en subcarpetas no cuenta: suele ser un programa portable
    descomprimido o algo que el usuario ha ordenado a mano.
    """
    partes = rn.split("/")
    return len(partes) > 1 and partes[-2] in MARCAS_DESCARGAS


def _parece_instalador(nombre: str, ext: str) -> bool:
    """Un .exe suelto puede ser un programa portable; exige que lo diga."""
    if ext != ".exe":
        return ext in EXT_INSTALADOR
    if "unins" in nombre or "desinstal" in nombre:
        return False
    return any(m in nombre for m in ("setup", "install", "instala"))


def _categoria_basura_n(rn: str, ext: str, dias: int) -> str | None:
    """Categoria de basura, o None si el archivo no es basura reconocible.

    Todo lo que salga de aqui tiene que poder borrarse sin pensar, asi que
    ante la duda se devuelve None.
    """
    for base, cat in RAICES_BASURA_N:
        if _bajo_n(rn, base):
            if cat == CAT_TEMP and dias < 1:
                return None      # de hoy: algun programa puede estar usandolo
            # Dentro de temporales, un .log o un .dmp se cuenta como registro
            # para que el usuario vea agrupado de que se trata.
            if cat == CAT_TEMP and ext in (".log", ".dmp", ".etl"):
                return CAT_LOG
            return cat

    for base in BASES_CACHE_N:
        if _bajo_n(rn, base):
            rel = rn[len(base) + 1:]
            if any(c in COMPONENTES_CACHE for c in rel.split("/")[:-1]):
                return CAT_CACHE
            break

    suelto = _suelto_en_descargas_n(rn)
    if dias >= DIAS_INCOMPLETO and (
            ext in EXT_INCOMPLETO
            or (suelto and ext in EXT_INCOMPLETO_DESCARGAS)):
        # El margen evita cargarse una descarga en curso o en pausa.
        return CAT_RESTOS

    if suelto and dias > 90 and _parece_instalador(rn.rsplit("/", 1)[-1], ext):
        return CAT_INSTALADORES

    return None


def _categoria_basura(ruta: str, ext: str, dias: int) -> str | None:
    return _categoria_basura_n(_norm(ruta), ext, dias)


DESCRIPCION_BASURA = {
    CAT_TEMP:
        "Archivos dentro de las carpetas de temporales del sistema y del "
        "usuario. Los programas los crean para trabajar y deberian borrarlos "
        "solos al cerrarse.",
    CAT_CACHE:
        "Copias que guardan los navegadores y algunos programas conocidos "
        "para abrir mas rapido. Se vuelven a generar solas. Como mucho, la "
        "proxima vez tardan un poco mas.",
    CAT_LOG:
        "Anotaciones de errores pasados e informes de cuelgues, dentro de "
        "las carpetas de temporales y de volcados. Solo sirven para "
        "diagnosticar un problema en el momento en que ocurrio.",
    CAT_RESTOS:
        "Descargas del navegador que se cortaron a mitad y llevan mas de una "
        "semana paradas. No se pueden abrir: hay que volver a bajarlas.",
    CAT_INSTALADORES:
        "Instaladores sueltos en Descargas sin tocar desde hace mas de tres "
        "meses. Son solo la caja: borrarlos no desinstala ningun programa.",
}


# --------------------------------------------------------------------------
# Riesgo: que se puede borrar tranquilamente y que no
# --------------------------------------------------------------------------

SEGURO = "seguro"        # borrarlo no rompe nada
REVISAR = "revisar"      # es tuyo y puede importarte; mira antes
INTOCABLE = "intocable"  # lo usa el sistema o destruye datos; bloqueado

# Archivos que Windows tiene abiertos o necesita para arrancar.
NOMBRES_INTOCABLES = {
    "hiberfil.sys", "pagefile.sys", "swapfile.sys", "bootmgr", "bootnxt",
    "ntuser.dat", "usrclass.dat", "bcd", "dumpstack.log", "dumpstack.log.tmp",
    "desktop.ini", "ntuser.ini",
}

# Discos de maquinas virtuales, WSL y Docker. Parecen archivos enormes
# inutiles y en realidad contienen todo el sistema de invitado dentro.
DISCOS_VIRTUALES = {".vhd", ".vhdx", ".avhdx", ".vdi", ".vmdk", ".qcow2",
                    ".hds", ".pvm", ".ova"}

# Bases de datos de correo y copias de dispositivos: un solo archivo con
# anos de contenido dentro.
DATOS_VALIOSOS = {".pst", ".ost", ".mbox", ".sqlite", ".sqlite3", ".db",
                  ".edb", ".bak", ".kdbx", ".wallet"}


def evaluar(ruta: str, ext: str | None = None, attrs: int = 0,
            dias: int = 0) -> tuple[str, str, str | None]:
    """Devuelve (nivel, motivo, categoria_de_basura).

    Una sola pasada por archivo. Antes la interfaz llamaba a riesgo() y
    luego a clasificar_basura(), que volvia a llamar a riesgo(): el triple
    de trabajo en cada repintado de la lista.
    """
    rn = _norm(ruta)
    nombre = rn.rsplit("/", 1)[-1]
    if ext is None:
        ext = os.path.splitext(rn)[1]

    if nombre in NOMBRES_INTOCABLES:
        return INTOCABLE, "archivo de sistema en uso por Windows", None
    if es_protegida_n(rn):
        return INTOCABLE, "esta dentro de una carpeta del sistema", None
    if ext in (".sys", ".dll", ".drv", ".efi", ".msu", ".cat"):
        return INTOCABLE, "componente del sistema o de un programa", None
    if ext in DISCOS_VIRTUALES:
        return INTOCABLE, ("disco de una maquina virtual, WSL o Docker: "
                           "contiene todo su sistema dentro"), None
    if any(t in rn for t in ("/wsl/", "/docker/", "/.wslconfig")):
        return INTOCABLE, "pertenece a WSL o Docker", None

    if attrs & ATTR_NUBE:
        return REVISAR, ("solo esta en la nube: no ocupa espacio real en el "
                         "disco y abrirlo obligaria a descargarlo"), None

    cat = _categoria_basura_n(rn, ext, dias)
    if cat:
        return SEGURO, "", cat

    if ext in DATOS_VALIOSOS:
        return REVISAR, "puede ser una base de datos, un correo o un llavero", None
    if ext in (".iso", ".zip", ".7z", ".rar", ".tar", ".gz"):
        return REVISAR, "archivo comprimido o imagen de disco: mira que hay dentro", None
    if attrs & ATTR_SPARSE:
        return REVISAR, "archivo disperso: ocupa menos de lo que dice", None
    if "/appdata/" in rn:
        return REVISAR, "datos de un programa instalado", None
    return REVISAR, "", None


def riesgo(ruta: str, ext: str | None = None, attrs: int = 0) -> tuple[str, str]:
    """Version corta para cuando solo se tiene la ruta (acciones de borrado)."""
    nivel, motivo, _ = evaluar(ruta, ext, attrs, 0)
    return nivel, motivo


def clasificar_basura(a: Archivo) -> str | None:
    if a.en_la_nube:
        return None
    _nivel, _motivo, cat = evaluar(a.ruta, a.ext, a.attrs, a.dias_sin_tocar)
    return cat


# --------------------------------------------------------------------------
# Recorrido del disco
# --------------------------------------------------------------------------

# Una union (junction) o un punto de montaje parecen carpetas normales pero
# llevan a otro sitio. Seguirlas cuenta dos veces lo mismo y, peor, haria
# pasar por temporal lo que solo esta enlazado desde una carpeta temporal.
_ETIQUETAS_ENLACE = (0xA0000003, 0xA000000C)      # MOUNT_POINT y SYMLINK


def _es_enlace(st) -> bool:
    return (stat.S_ISLNK(st.st_mode)
            or getattr(st, "st_reparse_tag", 0) in _ETIQUETAS_ENLACE)


class Escaner:
    """Recorre carpetas con os.scandir (mucho mas rapido que os.walk)."""

    def __init__(self) -> None:
        self.cancelado = False

    def cancelar(self) -> None:
        self.cancelado = True

    def recorrer(
        self,
        raices: list[str],
        al_progresar=None,
        omitir_extra: tuple[str, ...] = (),
    ) -> Resultado:
        inicio = refrescar_reloj()
        res = Resultado()
        extra = tuple(o for o in omitir_extra if o)
        pendientes: list[str] = list(raices)
        archivos = res.archivos          # atajo local: evita el punto por archivo
        anadir = archivos.append
        contador = 0

        while pendientes and not self.cancelado:
            carpeta = pendientes.pop()
            if _omitir(carpeta) or any(_bajo(carpeta, e) for e in extra):
                continue
            try:
                with os.scandir(carpeta) as it:
                    for entrada in it:
                        if self.cancelado:
                            break
                        try:
                            if entrada.is_dir(follow_symlinks=False):
                                if ES_WINDOWS and _es_enlace(
                                        entrada.stat(follow_symlinks=False)):
                                    continue
                                pendientes.append(entrada.path)
                            elif entrada.is_file(follow_symlinks=False):
                                st = entrada.stat(follow_symlinks=False)
                                anadir(Archivo(
                                    entrada.path, st.st_size,
                                    st.st_mtime, st.st_atime,
                                    getattr(st, "st_file_attributes", 0)))
                                contador += 1
                                if al_progresar and contador % 5000 == 0:
                                    al_progresar(contador, carpeta)
                        except OSError:
                            res.errores += 1
            except (PermissionError, OSError):
                res.errores += 1

        res.cancelado = self.cancelado
        res.segundos = time.time() - inicio
        if al_progresar:
            al_progresar(contador, "")
        return res


# --------------------------------------------------------------------------
# Analisis sobre el resultado
# --------------------------------------------------------------------------

def mayores(archivos: list[Archivo], n: int = 200) -> list[Archivo]:
    reales = [a for a in archivos if not a.en_la_nube]
    return sorted(reales, key=lambda a: a.tam, reverse=True)[:n]


def olvidados(archivos: list[Archivo], dias: int = 365,
              tam_min: int = 20 * 1024 * 1024, n: int = 300) -> list[Archivo]:
    """Archivos grandes que llevan mucho tiempo sin tocarse."""
    corte = _AHORA - dias * 86400
    cand = [a for a in archivos
            if a.tam >= tam_min and a.ultimo_uso < corte and not a.en_la_nube]
    return sorted(cand, key=lambda a: a.tam, reverse=True)[:n]


def por_extension(archivos: list[Archivo], n: int = 15) -> list[tuple[str, int, int]]:
    """[(extension, bytes, numero de archivos)] ordenado por espacio."""
    acum: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for a in archivos:
        if a.en_la_nube:                  # no ocupa disco de verdad
            continue
        e = a.ext or "(sin extension)"
        v = acum[e]
        v[0] += a.tam
        v[1] += 1
    filas = [(e, v[0], v[1]) for e, v in acum.items()]
    filas.sort(key=lambda f: f[1], reverse=True)
    return filas[:n]


def por_carpeta(archivos: list[Archivo], profundidad: int = 3,
                n: int = 25) -> list[tuple[str, int]]:
    """Agrupa el espacio por carpeta hasta cierta profundidad."""
    sep = os.sep
    acum: dict[str, int] = defaultdict(int)
    for a in archivos:
        if a.en_la_nube:                  # no ocupa disco de verdad
            continue
        partes = a.ruta.split(sep)[:profundidad]
        acum[sep.join(partes)] += a.tam
    filas = sorted(acum.items(), key=lambda f: f[1], reverse=True)
    return filas[:n]


def basura(archivos: list[Archivo]) -> dict[str, list[Archivo]]:
    grupos: dict[str, list[Archivo]] = defaultdict(list)
    for a in archivos:
        cat = clasificar_basura(a)
        if cat:
            grupos[cat].append(a)
    for lista in grupos.values():
        lista.sort(key=lambda a: a.tam, reverse=True)
    return dict(grupos)


# --------------------------------------------------------------------------
# Duplicados
# --------------------------------------------------------------------------

def _hash(ruta: str, limite: int | None = None, parar=None,
          al_leer=None) -> str | None:
    """None si no se pudo leer o si `parar()` pide dejarlo a medias."""
    h = hashlib.blake2b(digest_size=16)
    leido = 0
    try:
        with open(ruta, "rb") as f:
            while True:
                trozo = f.read(1 << 20)
                if not trozo:
                    break
                if parar and parar():
                    return None
                h.update(trozo)
                leido += len(trozo)
                if al_leer:
                    al_leer(len(trozo))
                if limite and leido >= limite:
                    break
    except OSError:
        return None
    return h.hexdigest()


def _sin_enlaces_duros(grupo: list[Archivo]) -> list[Archivo]:
    """Colapsa las rutas que son el mismo archivo fisico.

    Dos enlaces duros al mismo contenido tienen hash identico pero borrar
    uno no libera ni un byte. Ofrecerlo como espacio recuperable es mentir.
    Solo se comprueba en los grupos finales, que son pocos, porque exige un
    os.stat de verdad (DirEntry.stat no trae el numero de nodo en Windows).
    """
    vistos: set[tuple] = set()
    fuera: list[Archivo] = []
    for a in grupo:
        try:
            st = os.stat(a.ruta)
        except OSError:
            continue
        clave = (st.st_dev, st.st_ino) if st.st_ino else None
        if clave is not None:
            if clave in vistos:
                continue
            vistos.add(clave)
        fuera.append(a)
    return fuera


def duplicados(archivos: list[Archivo], tam_min: int = 5 * 1024 * 1024,
               al_progresar=None, cancelado=None,
               al_leer=None) -> list[list[Archivo]]:
    """Tres pasadas: tamano -> primer MB -> archivo completo.
    Asi solo se leen enteros los archivos que de verdad son sospechosos.

    al_progresar(archivos, total) informa de la segunda pasada y
    al_leer(bytes, total) de la tercera, que es con diferencia la mas lenta.
    """
    def parar() -> bool:
        return bool(cancelado and cancelado())

    por_tam: dict[int, list[Archivo]] = defaultdict(list)
    for a in archivos:
        # Los de la nube quedan fuera: leerlos los descargaria enteros.
        if a.tam >= tam_min and not a.en_la_nube:
            por_tam[a.tam].append(a)

    candidatos = [g for g in por_tam.values() if len(g) > 1]
    if not candidatos or parar():
        return []

    por_cabeza: dict[tuple, list[Archivo]] = defaultdict(list)
    total = sum(len(g) for g in candidatos)
    hechos = 0
    for grupo in candidatos:
        if parar():
            return []
        for a in grupo:
            if parar():
                return []
            hh = _hash(a.ruta, limite=1 << 20)
            hechos += 1
            if al_progresar and hechos % 50 == 0:
                al_progresar(hechos, total)
            if hh:
                por_cabeza[(a.tam, hh)].append(a)

    por_leer = sum(a.tam for g in por_cabeza.values()
                   if len(g) > 1 and g[0].tam > (1 << 20) for a in g)
    leidos = 0

    def sumar(n: int) -> None:
        nonlocal leidos
        leidos += n
        if al_leer:
            al_leer(leidos, por_leer)

    finales: list[list[Archivo]] = []
    for grupo in por_cabeza.values():
        if parar():
            break
        if len(grupo) < 2:
            continue
        if grupo[0].tam <= (1 << 20):      # ya se leyo entero
            iguales = [grupo]
        else:
            completo: dict[str, list[Archivo]] = defaultdict(list)
            for a in grupo:
                hh = _hash(a.ruta, parar=parar, al_leer=sumar)
                if hh:
                    completo[hh].append(a)
            iguales = [g for g in completo.values() if len(g) > 1]
        for g in iguales:
            g = _sin_enlaces_duros(g)
            if len(g) > 1:
                g.sort(key=_prioridad_conservar)   # la primera se conserva
                finales.append(g)

    finales.sort(key=lambda g: g[0].tam * (len(g) - 1), reverse=True)
    return finales


def _prioridad_conservar(a: Archivo) -> int:
    """Menor = mejor candidata a quedarse. La copia que se conserva no puede
    ser la que esta en temporales o suelta en Descargas."""
    if clasificar_basura(a):
        return 2
    return 1 if _suelto_en_descargas_n(_norm(a.ruta)) else 0


def _cubierta_por(ruta: str, seleccion_n: dict[str, str]) -> str | None:
    """Elemento de la seleccion que se llevaria `ruta` por delante: ella
    misma o una carpeta que la contiene. Claves ya normalizadas."""
    n = _norm(ruta)
    while n:
        if n in seleccion_n:
            return seleccion_n[n]
        n = n.rpartition("/")[0]
    return None


def esta_en(ruta: str, rutas) -> bool:
    """True si `ruta` es alguna de `rutas` o cuelga de una de ellas."""
    return _cubierta_por(ruta, {_norm(r): r for r in rutas}) is not None


def ultimas_copias(rutas, grupos: list[list[Archivo]]) -> set[str]:
    """Elementos de `rutas` que hay que dejar fuera de un borrado para que
    no desaparezcan todas las copias de un duplicado.

    La seleccion es comun a todas las secciones, asi que bloquear la copia
    buena solo en Duplicados no basta: se podia marcar desde otra lista. Se
    comprueba en el momento de borrar y mirando el disco, porque la copia
    que se daba por conservada puede haber desaparecido desde el analisis.
    """
    seleccion_n = {_norm(r): r for r in rutas}
    fuera: set[str] = set()
    for grupo in grupos:
        cubiertas = [(a, _cubierta_por(a.ruta, seleccion_n)) for a in grupo]
        if not any(c for _a, c in cubiertas):
            continue
        # Si todas son basura reconocida, perderlas todas no importa.
        if all(clasificar_basura(a) for a in grupo):
            continue
        def sigue(a: Archivo) -> bool:
            try:
                return os.path.getsize(a.ruta) == a.tam
            except OSError:
                return False

        # `c in fuera`: ya se salva por otro grupo (una carpeta, p. ej.).
        if any((c is None or c in fuera) and sigue(a) for a, c in cubiertas):
            continue
        vivas = [(a, c) for a, c in cubiertas if c is not None and sigue(a)]
        if vivas:
            fuera.add(min(vivas, key=lambda x: _prioridad_conservar(x[0]))[1])
    return fuera


def espacio_recuperable(grupos: list[list[Archivo]]) -> int:
    """Lo que se libera dejando la primera copia de cada grupo. Las que estan
    bloqueadas no cuentan: no se pueden borrar desde aqui."""
    return sum(a.tam for g in grupos for a in g[1:]
               if riesgo(a.ruta, a.ext, a.attrs)[0] != INTOCABLE)


def total_recuperable(grupos_basura: dict[str, list[Archivo]],
                      grupos: list[list[Archivo]]) -> int:
    """Basura mas duplicados, sin contar dos veces lo que es ambas cosas."""
    sucios = {a.ruta: a.tam for lista in grupos_basura.values() for a in lista}
    aparte = [g[:1] + [a for a in g[1:] if a.ruta not in sucios] for g in grupos]
    return sum(sucios.values()) + espacio_recuperable(aparte)


# --------------------------------------------------------------------------
# Programas instalados (Windows)
# --------------------------------------------------------------------------

def programas_instalados() -> list[Programa]:
    if not ES_WINDOWS:
        return []
    import winreg

    claves = [
        (winreg.HKEY_LOCAL_MACHINE,
         r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE,
         r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_CURRENT_USER,
         r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
    ]
    vistos: dict[tuple[str, str], Programa] = {}

    for raiz, sub in claves:
        try:
            clave = winreg.OpenKey(raiz, sub)
        except OSError:
            continue
        with clave:
            for i in range(winreg.QueryInfoKey(clave)[0]):
                try:
                    nombre_sub = winreg.EnumKey(clave, i)
                except OSError:
                    continue
                try:
                    k = winreg.OpenKey(clave, nombre_sub)
                except OSError:
                    continue
                with k:   # sin esto se quedaban abiertos todos los identificadores
                    def leer(campo, defecto="", _k=k):
                        try:
                            return winreg.QueryValueEx(_k, campo)[0]
                        except OSError:
                            return defecto

                    nombre = str(leer("DisplayName")).strip()
                    if not nombre or leer("SystemComponent", 0) == 1:
                        continue
                    if leer("ParentKeyName") or leer("ReleaseType") in ("Update", "Hotfix"):
                        continue

                    p = Programa(
                        nombre=nombre,
                        version=str(leer("DisplayVersion")),
                        editor=str(leer("Publisher")),
                        ubicacion=str(leer("InstallLocation")).strip('"'),
                        tam_estimado=int(leer("EstimatedSize", 0) or 0) * 1024,
                        instalado=str(leer("InstallDate")),
                        desinstalador=str(leer("UninstallString")),
                    )
                    # Con la version en la clave, dos versiones que se
                    # llaman igual no se tapan la una a la otra.
                    vistos.setdefault((nombre.lower(), p.version), p)

    lista = list(vistos.values())
    for p in lista:
        p.dias_sin_actividad = _dias_sin_actividad(p.ubicacion)
    lista.sort(key=lambda p: p.tam_estimado, reverse=True)
    return lista


def _dias_sin_actividad(carpeta: str, muestra: int = 400) -> int:
    """Aproxima el ultimo uso mirando el archivo mas reciente de la carpeta.
    No es perfecto, pero distingue bien lo vivo de lo abandonado."""
    if not carpeta or not os.path.isdir(carpeta):
        return -1
    reciente = 0.0
    contados = 0
    for raiz, _dirs, ficheros in os.walk(carpeta):
        for f in ficheros:
            try:
                st = os.stat(os.path.join(raiz, f))
            except OSError:
                continue
            reciente = max(reciente, st.st_mtime, st.st_atime)
            contados += 1
            if contados >= muestra:
                break
        if contados >= muestra:
            break
    if reciente == 0:
        return -1
    return int((_AHORA - reciente) / 86400)


# Familias que conviven a proposito: cada version la exige un programa
# distinto y quitar la vieja rompe lo que dependa de ella.
FAMILIAS_QUE_CONVIVEN = (
    "visual c++", "vcredist", "redistributable", ".net", "dotnet",
    "directx", "runtime", "sdk", "driver", "controlador", "java",
    "microsoft edge", "webview", "python launcher", "mono", "openjdk",
)

_RUIDO = re.compile(
    r"\b(x64|x86|64\s*-?\s*bit|32\s*-?\s*bit|64|32|bits?|edition|"
    r"version|ver|v|release|build|update|final|setup)\b")


def _nombre_familia(nombre: str) -> str:
    """Quita versiones y adornos para que 'Python 3.8' y 'Python 3.12'
    acaben siendo la misma cosa.

    Un numero con puntos es una version. Uno suelto suele ser parte del
    nombre ('Far Cry 3' y 'Far Cry 5' son juegos distintos), asi que se
    conserva: mejor no avisar de una repetida que recomendar quitar un
    programa que no lo es.
    """
    n = nombre.lower()
    n = re.sub(r"[\(\)\[\]\-_,]", " ", n)
    n = re.sub(r"\d+(\.\d+)+", " ", n)
    n = _RUIDO.sub(" ", n)
    if any(marca in n for marca in FAMILIAS_QUE_CONVIVEN):
        # Aqui agrupar de mas es inofensivo: solo sirve para decir "no tocar".
        n = re.sub(r"\d+", " ", n)
    return " ".join(n.split())


def _clave_version(p: Programa) -> tuple:
    """Ordena por version, y si no hay version, por fecha de instalacion."""
    numeros = [int(x) for x in re.findall(r"\d+", p.version)[:4]]
    numeros += [0] * (4 - len(numeros))
    fecha = p.instalado if p.instalado.isdigit() else "0"
    return tuple(numeros) + (int(fecha),)


def versiones_repetidas(programas: list[Programa]) -> list[dict]:
    """Agrupa programas que parecen la misma cosa instalada varias veces."""
    grupos: dict[tuple, list] = defaultdict(list)
    for p in programas:
        familia = _nombre_familia(p.nombre)
        if len(familia) < 3:
            continue
        grupos[(familia, (p.editor or "").lower())].append(p)

    salida = []
    for (familia, _editor), lista in grupos.items():
        if len(lista) < 2:
            continue
        convive = any(marca in familia for marca in FAMILIAS_QUE_CONVIVEN)
        ordenados = sorted(lista, key=_clave_version, reverse=True)
        conservar, quitar = ordenados[0], ordenados[1:]

        if convive:
            motivo = ("Es normal tener varias a la vez: cada programa que las "
                      "usa pide su version concreta. No las quites.")
        else:
            usos = [f"{p.version or 'sin version'} lleva "
                    f"{p.dias_sin_actividad} dias sin actividad"
                    for p in quitar if p.dias_sin_actividad > 180]
            motivo = (f"La version {conservar.version or 'mas reciente'} es la "
                      f"mas nueva de las {len(lista)} instaladas.")
            if usos:
                motivo += " " + "; ".join(usos[:2]) + "."

        salida.append({
            "familia": conservar.nombre,
            "conservar": conservar,
            "quitar": quitar,
            "recuperable": sum(p.tam_estimado for p in quitar),
            "convive": convive,
            "motivo": motivo,
        })

    salida.sort(key=lambda g: (g["convive"], -g["recuperable"]))
    return salida


# --------------------------------------------------------------------------
# Restos de programas
# --------------------------------------------------------------------------
# Esta seccion es la de peor relacion riesgo/beneficio de todo el programa:
# una carpeta huerfana puede ser basura o pueden ser tus mundos de Minecraft.
# Por eso ahora hay dos redes: una lista de nombres que nunca se ofrecen, y
# una busqueda de archivos delatores dentro de cada candidata.

NUNCA_HUERFANAS = {
    ".minecraft", ".ssh", ".gnupg", ".aws", ".kube", ".docker", ".config",
    ".vscode", ".android", ".gradle", ".m2", "ethereum", "exodus", "electrum",
    "bitcoin", "monero", "keepass", "keepassxc", "bitwarden", "1password",
    "thunderbird", "mozilla", "signatures", "sticky notes", "my games",
    "saved games", "savedgames", "ea games", "electronic arts", "ubisoft",
    "ubisoft game launcher", "rockstar games", "gog.com", "unity",
    "renpy", "obsidian", "zotero", "anki", "putty", "winscp", "filezilla",
    "authy", "veracrypt", "syncthing", "nextcloud", "dropbox", "megasync",
}

# Si dentro hay uno de estos, la carpeta guarda datos del usuario aunque el
# programa ya no este instalado.
DELATORES = (".kdbx", ".wallet", ".key", ".pem", ".ppk", ".sav", ".save",
             ".sqlite", ".db", ".pst", ".ost", ".dat.bak")


def _inspeccionar_resto(carpeta: str, dias_min: int) -> Resto | None:
    """Recorre la carpeta ENTERA. None si algo dentro se ha usado hace menos
    de `dias_min` dias, o si no hay ningun archivo con el que juzgar.

    Antes se miraba solo una muestra, y un archivo de hoy (o un llavero de
    claves) que quedase fuera de ella pasaba desapercibido. Mirarlo todo
    sale barato: en una carpeta viva se para en el primer archivo reciente,
    y las demas habia que recorrerlas igualmente para saber lo que ocupan.
    """
    corte = _AHORA - dias_min * 86400
    reciente = 0.0
    total = 0
    delator = False
    sin_leer: list[OSError] = []
    for raiz, _d, ficheros in os.walk(carpeta, onerror=sin_leer.append):
        for f in ficheros:
            if os.path.splitext(f)[1].lower() in DELATORES:
                delator = True
            try:
                st = os.stat(os.path.join(raiz, f), follow_symlinks=False)
            except OSError as exc:
                sin_leer.append(exc)
                continue
            uso = max(st.st_mtime, st.st_atime)
            if uso > corte:
                return None
            reciente = max(reciente, uso)
            total += st.st_size
    if reciente == 0:
        return None
    avisos = []
    if delator:
        avisos.append("contiene archivos que parecen datos tuyos "
                      "(partidas, claves o bases de datos)")
    if sin_leer:
        avisos.append("no se ha podido leer entera: puede haber algo mas dentro")
    return Resto(carpeta, total, int((_AHORA - reciente) / 86400),
                 "; ".join(avisos))


def restos_de_programas(dias_min: int = 365,
                        instalados: list[Programa] | None = None) -> list[Resto]:
    """Carpetas en AppData/ProgramData que no corresponden a nada instalado."""
    if not ES_WINDOWS:
        return []

    # Antes esta funcion volvia a leer el registro entero por su cuenta,
    # duplicando un trabajo que la interfaz acababa de hacer.
    if instalados is None:
        instalados = programas_instalados()

    firmas = set()
    for p in instalados:
        for texto in (p.nombre, p.editor):
            for palabra in str(texto).lower().replace("-", " ").split():
                if len(palabra) > 3:
                    firmas.add(palabra)

    bases = [
        _entorno("LOCALAPPDATA"),
        _entorno("APPDATA"),
        _entorno("ProgramData"),
    ]
    ignorar = {"microsoft", "packages", "temp", "cache", "windows", "google",
               "programs", "comms", "connecteddevicesplatform", "crashdumps"}

    sospechosas: list[Resto] = []
    for base in bases:
        if not base or not os.path.isdir(base):
            continue
        try:
            entradas = list(os.scandir(base))
        except OSError:
            continue
        for e in entradas:
            if not e.is_dir(follow_symlinks=False):
                continue
            nombre = e.name.lower()
            if nombre in ignorar or nombre in NUNCA_HUERFANAS:
                continue
            if es_protegida(e.path):
                continue
            if any(f in nombre or nombre in f for f in firmas):
                continue
            resto = _inspeccionar_resto(e.path, dias_min)
            if resto:
                sospechosas.append(resto)

    sospechosas.sort(key=lambda r: r.tam, reverse=True)
    return sospechosas


def _tam_carpeta(carpeta: str) -> int:
    total = 0
    for raiz, _d, ficheros in os.walk(carpeta):
        for f in ficheros:
            try:
                total += os.stat(os.path.join(raiz, f)).st_size
            except OSError:
                pass
    return total


# --------------------------------------------------------------------------
# Papelera de reciclaje
# --------------------------------------------------------------------------
# La papelera se excluye del recorrido (seria contarla dos veces), pero es
# justo lo que mas espacio suele tener y lo mas seguro de vaciar. Se
# consulta con la API de Windows, que da el dato exacto al instante.

_DRIVE_REMOVABLE = 2
_DRIVE_REMOTE = 4
_SHERB_NOCONFIRMATION = 0x01
_SHERB_NOPROGRESSUI = 0x02
_SHERB_NOSOUND = 0x04


class _INFO_PAPELERA(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint32),
                ("i64Size", ctypes.c_int64),
                ("i64NumItems", ctypes.c_int64)]


def papelera_info(unidad: str | None = None) -> tuple[int, int]:
    """(bytes, numero de elementos). unidad=None -> todas las unidades."""
    if not ES_WINDOWS:
        return 0, 0
    info = _INFO_PAPELERA()
    info.cbSize = ctypes.sizeof(_INFO_PAPELERA)
    try:
        res = ctypes.windll.shell32.SHQueryRecycleBinW(
            ctypes.c_wchar_p(unidad), ctypes.byref(info))
    except (AttributeError, OSError):
        return 0, 0
    if res != 0:
        return 0, 0
    return int(info.i64Size), int(info.i64NumItems)


def vaciar_papelera(unidad: str | None = None) -> None:
    if not ES_WINDOWS:
        raise ErrorAccion("Vaciar la papelera solo esta implementado en Windows.")
    bytes_antes, elementos = papelera_info(unidad)
    if elementos == 0:
        return
    try:
        res = ctypes.windll.shell32.SHEmptyRecycleBinW(
            None, ctypes.c_wchar_p(unidad), _SHERB_NOCONFIRMATION | _SHERB_NOSOUND)
    except (AttributeError, OSError) as exc:
        raise ErrorAccion(f"No se pudo vaciar la papelera: {exc}")
    # Algunas versiones devuelven error aunque la hayan vaciado; se
    # comprueba el resultado real en vez de fiarse del codigo.
    if res != 0 and papelera_info(unidad)[1] >= elementos:
        raise ErrorAccion("Windows rechazo vaciar la papelera.")


def _sistema_archivos(raiz: str) -> str:
    if not ES_WINDOWS:
        return ""
    buf = ctypes.create_unicode_buffer(64)
    try:
        ok = ctypes.windll.kernel32.GetVolumeInformationW(
            ctypes.c_wchar_p(raiz), None, 0, None, None, None,
            buf, ctypes.sizeof(buf) // ctypes.sizeof(ctypes.c_wchar))
    except (AttributeError, OSError):
        return ""
    return buf.value if ok else ""


def papelera_disponible(ruta: str) -> bool:
    """False si en ese volumen send2trash borraria de forma definitiva.

    Las unidades de red, las extraibles (memorias USB y tarjetas, aunque
    sean NTFS) y los sistemas FAT/exFAT no tienen papelera: lo que mandes alli desaparece sin vuelta atras, y el programa promete lo
    contrario. Mas vale avisar antes.
    """
    if not ES_WINDOWS:
        return True
    unidad = os.path.splitdrive(os.path.abspath(ruta))[0]
    if not unidad or unidad.startswith("\\\\"):
        return False                      # recurso de red
    raiz = unidad + "\\"
    try:
        tipo = ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(raiz))
    except (AttributeError, OSError):
        return True
    if tipo in (_DRIVE_REMOVABLE, _DRIVE_REMOTE):
        return False
    fs = _sistema_archivos(raiz).upper()
    return not fs or fs.startswith("NTFS") or fs.startswith("REFS")


CUOTA_PAPELERA = 0.05      # por defecto ronda el 5% del volumen


def avisos_papelera(rutas, tamanos: dict[str, int] | None = None) -> list[str]:
    """Casos en los que "va a la papelera" no seria verdad.

    `tamanos` evita volver a medir lo que ya se midio en el analisis. Lo que
    no este ahi se mide, carpetas enteras incluidas.
    """
    tamanos = tamanos or {}
    volumenes: dict[str, list[tuple[str, int]]] = {}
    for r in rutas:
        unidad = os.path.splitdrive(os.path.abspath(r))[0] or "/"
        tam = tamanos[r] if r in tamanos else tam_de(r)
        volumenes.setdefault(unidad, []).append((r, tam))

    avisos: list[str] = []
    for unidad, elementos in volumenes.items():
        raiz = unidad + os.sep if ES_WINDOWS else unidad
        if not papelera_disponible(raiz):
            avisos.append(
                f"{unidad} no tiene papelera (unidad de red, extraible o "
                f"FAT/exFAT): esos {len(elementos)} elementos se borrarian de "
                f"forma definitiva.")
            continue

        cuota = uso_disco(raiz)[0] * CUOTA_PAPELERA
        if not cuota:
            continue
        # Lo que no cabe por si solo se elimina sin pasar por la papelera.
        enormes = [(r, t) for r, t in elementos if t > cuota]
        if enormes:
            r, t = max(enormes, key=lambda x: x[1])
            nombre = os.path.basename(r.rstrip("\\/"))
            otros = f" y {len(enormes) - 1} mas" if len(enormes) > 1 else ""
            verbo = "pueden" if len(enormes) > 1 else "puede"
            avisos.append(
                f"{nombre} ({humano(t)}){otros} {verbo} superar la capacidad "
                f"de la papelera y borrarse de forma definitiva.")
        # Y lo que cabe, si la llena, expulsa a lo mas antiguo.
        resto = sum(t for _r, t in elementos if t <= cuota)
        dentro = papelera_info(raiz)[0]
        if resto and resto + dentro > cuota:
            avisos.append(
                f"En {unidad} la papelera no tiene sitio para todo "
                f"({humano(resto)} nuevos y {humano(dentro)} que ya hay "
                f"dentro): Windows puede eliminar para siempre lo mas antiguo.")
    return avisos


# --------------------------------------------------------------------------
# Diario en disco
# --------------------------------------------------------------------------
# El registro de actividad vivia solo en memoria y se perdia al cerrar. En
# un programa que borra archivos, el registro es justo lo que necesitas
# cuando algo ha salido mal.

def carpeta_datos() -> Path:
    if ES_WINDOWS:
        base = _entorno("LOCALAPPDATA") or str(Path.home())
    else:
        base = os.environ.get("XDG_DATA_HOME") or os.path.join(
            str(Path.home()), ".local", "share")
    p = Path(base) / "Discan"
    try:
        p.mkdir(parents=True, exist_ok=True)
    except OSError:
        return Path(".")
    return p


class Diario:
    """Apunta cada operacion en un JSONL. Nunca lanza: si no puede escribir,
    el programa tiene que seguir funcionando igual."""

    def __init__(self, ruta: Path | None = None) -> None:
        self.ruta = ruta or (carpeta_datos() / "actividad.jsonl")
        self.disponible = True
        self._abierto = None
        self._volcado = 0.0

    @contextmanager
    def seguido(self):
        """Mantiene el archivo abierto mientras dura una operacion. Abrirlo
        y cerrarlo por cada linea son minutos con cientos de miles. Se
        vuelca a disco cada segundo, para no perder el rastro si algo falla."""
        try:
            self._abierto = open(self.ruta, "a", encoding="utf-8")
        except OSError:
            self._abierto = None
        try:
            yield self
        finally:
            f, self._abierto = self._abierto, None
            if f:
                try:
                    f.close()
                except OSError:
                    self.disponible = False

    def anotar(self, accion: str, origen: str, destino: str = "",
               ok: bool = True, detalle: str = "") -> None:
        if not self.disponible:
            return
        linea = {
            "hora": time.strftime("%Y-%m-%d %H:%M:%S"),
            "accion": accion, "origen": origen, "destino": destino,
            "ok": ok, "detalle": detalle,
        }
        texto = json.dumps(linea, ensure_ascii=False) + "\n"
        try:
            if self._abierto:
                self._abierto.write(texto)
                if time.time() - self._volcado > 1:
                    self._volcado = time.time()
                    self._abierto.flush()
                return
            with open(self.ruta, "a", encoding="utf-8") as f:
                f.write(texto)
        except OSError:
            self.disponible = False

    def recortar(self, maximo: int = 20000) -> None:
        """Evita que el diario crezca sin limite."""
        try:
            if not self.ruta.exists() or self.ruta.stat().st_size < 4 << 20:
                return
            lineas = self.ruta.read_text(encoding="utf-8").splitlines()[-maximo:]
            self.ruta.write_text("\n".join(lineas) + "\n", encoding="utf-8")
        except OSError:
            pass


# --------------------------------------------------------------------------
# Acciones: siempre reversibles o verificadas
# --------------------------------------------------------------------------

class ErrorAccion(Exception):
    pass


SUFIJO_PARCIAL = ".discan-parcial"
SUFIJO_BORRAR = ".discan-borrar"
AVISO_RESTOS = "ya esta movida; esto son restos del original sin borrar"


def ruta_larga(ruta: str) -> str:
    r"""Prefijo \\?\ de Windows, que levanta el limite de 260 caracteres.

    Al conservar la estructura de carpetas bajo una raiz nueva las rutas
    crecen, y en cuanto pasan de 260 Windows devuelve un "Invalid argument"
    que no explica nada. Con este prefijo el limite sube a 32767.
    """
    if not ES_WINDOWS:
        return ruta
    ruta = os.path.abspath(ruta)
    if ruta.startswith("\\\\?\\"):
        return ruta
    if ruta.startswith("\\\\"):          # recurso de red \\servidor\carpeta
        return "\\\\?\\UNC" + ruta[1:]
    return "\\\\?\\" + ruta


def explicar_error(exc: Exception) -> str:
    """Traduce los errores de Windows a algo que se entienda."""
    if isinstance(exc, OSError):
        if exc.errno == 22:
            return ("Windows rechazo la ruta. Suele ser por longitud, o por "
                    "un caracter que no admite en un nombre de archivo")
        if exc.errno == 28:
            return "no queda espacio libre en el destino"
        if exc.errno == 13:
            return "permiso denegado: el archivo puede estar abierto en otro programa"
        if exc.errno == 2:
            return "la ruta de destino no existe o es demasiado larga"
        if exc.errno == 39:
            return "la carpeta de destino no esta vacia"
    return str(exc)


def tam_de(ruta: str) -> int:
    """Tamano de un archivo o de una carpeta entera."""
    if os.path.isdir(ruta):
        return _tam_carpeta(ruta)
    try:
        return os.path.getsize(ruta)
    except OSError:
        return 0


def _copiar_con_progreso(origen: str, destino: str, tam: int,
                         al_avanzar=None, previos: int = 0,
                         trozo: int = 4 * 1024 * 1024) -> int:
    """Copia en bloques para poder informar del avance.
    shutil.copy no sirve aqui: es una caja negra que tarda minutos con un
    archivo de varios GB sin dar ninguna senal de vida."""
    hecho = 0
    with open(ruta_larga(origen), "rb") as entrada, \
            open(ruta_larga(destino), "wb") as salida:
        while True:
            datos = entrada.read(trozo)
            if not datos:
                break
            salida.write(datos)
            hecho += len(datos)
            if al_avanzar:
                al_avanzar(previos + hecho, tam)
        salida.flush()
        os.fsync(salida.fileno())
    shutil.copystat(ruta_larga(origen), ruta_larga(destino))
    return hecho


def _copiar_arbol(origen: str, destino: str, tam_total: int, al_avanzar=None) -> int:
    """Copia una carpeta entera informando del avance global en bytes."""
    hechos = 0
    os.makedirs(ruta_larga(destino), exist_ok=True)
    for raiz, dirs, ficheros in os.walk(origen):
        rel = os.path.relpath(raiz, origen)
        actual = destino if rel == "." else os.path.join(destino, rel)
        os.makedirs(ruta_larga(actual), exist_ok=True)
        for f in ficheros:
            o = os.path.join(raiz, f)
            d = os.path.join(actual, f)
            hechos += _copiar_con_progreso(o, d, tam_total, al_avanzar, hechos)
    return hechos


def _destino_libre(carpeta: str, nombre: str) -> str:
    final = os.path.join(carpeta, nombre)
    n = 1
    raiz, ext = os.path.splitext(final)
    while (os.path.exists(ruta_larga(final))
           or os.path.exists(ruta_larga(final + SUFIJO_PARCIAL))):
        final = f"{raiz} ({n}){ext}"
        n += 1
    return final


def a_papelera(rutas, progreso=None, fin_archivo=None, cancelado=None,
               diario: Diario | None = None, lote: int = 100):
    """Nunca borra de verdad: manda a la papelera del sistema.

    Va por lotes porque send2trash acepta listas y en Windows eso es una
    sola llamada al sistema en lugar de una por archivo. Con miles de
    archivos la diferencia es de minutos a segundos. Si un lote falla, se
    reintenta uno a uno para saber cual de ellos dio problemas.

    Devuelve (rutas hechas, mensajes de error).
    """
    if send2trash is None:
        raise ErrorAccion(
            "Falta la libreria send2trash. Instalala con: pip install send2trash"
        )
    hechos, fallos = [], []
    total = len(rutas)

    # Primero se apartan las que ni se intentan.
    validas = []
    for r in rutas:
        nivel, motivo = riesgo(r)
        if nivel == INTOCABLE:
            fallos.append(f"{os.path.basename(r)}: {motivo}")
            if fin_archivo:
                fin_archivo(r, False, f"bloqueado, {motivo}")
        elif not os.path.lexists(ruta_larga(r)):
            fallos.append(f"{os.path.basename(r)}: ya no existe")
            if fin_archivo:
                fin_archivo(r, False, "ya no existe")
        else:
            validas.append(os.path.abspath(r))

    hechas = 0
    for inicio in range(0, len(validas), lote):
        if cancelado and cancelado():
            fallos.append("Cancelado por el usuario")
            break
        grupo = validas[inicio:inicio + lote]
        if progreso:
            progreso(hechas + 1, total, os.path.basename(grupo[0]), 0, 1)

        def apuntar(r: str) -> None:
            hechos.append(r)
            if diario:
                diario.anotar("papelera", r, ok=True)
            if fin_archivo:
                fin_archivo(r, True, "enviado a la papelera")

        try:
            send2trash(grupo)
            for r in grupo:
                apuntar(r)
        except Exception:
            # El lote entero fallo por culpa de alguno: se separan.
            for r in grupo:
                try:
                    # Los que ya se enviaron antes del fallo no estan: son
                    # un exito, no un error.
                    if os.path.lexists(ruta_larga(r)):
                        send2trash(r)
                    apuntar(r)
                except Exception as exc:
                    msg = explicar_error(exc)
                    fallos.append(f"{os.path.basename(r)}: {msg}")
                    if diario:
                        diario.anotar("papelera", r, ok=False, detalle=msg)
                    if fin_archivo:
                        fin_archivo(r, False, msg)
        hechas += len(grupo)
        if progreso:
            progreso(min(hechas, total), total,
                     os.path.basename(grupo[-1]), 1, 1)
    return hechos, fallos


def _raiz_basura(rn: str) -> str:
    """Carpeta conocida de basura de la que cuelga una ruta normalizada."""
    for base, _cat in RAICES_BASURA_N:
        if _bajo_n(rn, base):
            return base
    for base in BASES_CACHE_N:
        if _bajo_n(rn, base):
            return base
    return ""


def limpiar_definitivo(rutas, progreso=None, fin_archivo=None, cancelado=None,
                       diario: Diario | None = None, hilos: int = 8,
                       lote: int = 1000):
    """Borra SIN papelera, y solo temporales, caches y registros.

    La papelera de Windows no esta hecha para cientos de miles de archivos:
    tarda horas y el espacio no se libera hasta vaciarla. Como aqui no hay
    vuelta atras, no se fia de lo que le pasen: cada archivo se vuelve a
    comprobar justo antes, sobre su ruta real, por si algun tramo es un
    enlace que lleva fuera de la carpeta de basura.

    Devuelve (rutas borradas, mensajes de error).
    """
    reales: dict[str, bool] = {}      # carpeta -> sigue dentro de su raiz
    raices: dict[str, str] = {}

    def dentro(carpeta: str) -> bool:
        ok = reales.get(carpeta)
        if ok is None:
            raiz = _raiz_basura(_norm(carpeta))
            if raiz and raiz not in raices:
                raices[raiz] = _norm(os.path.realpath(raiz))
            ok = bool(raiz) and _bajo_n(
                _norm(os.path.realpath(carpeta)),
                raices[raiz] + _norm(carpeta)[len(raiz):])
            reales[carpeta] = ok
        return ok

    def borrar(r: str) -> str:
        """"" si se borro; si no, el motivo."""
        try:
            st = os.lstat(ruta_larga(r))
            # La fecha de acceso no sirve aqui: el propio analisis la cambia.
            fecha = max(st.st_mtime, st.st_ctime) if ES_WINDOWS else st.st_mtime
            nivel, _motivo, cat = evaluar(
                r, None, getattr(st, "st_file_attributes", 0),
                int((time.time() - fecha) / 86400))
            if (nivel != SEGURO or cat not in CATS_DEFINITIVAS
                    or _es_enlace(st) or not dentro(os.path.dirname(r))):
                return "ya no es basura reconocida, no se toca"
            _borrar_archivo(r)
            return ""
        except FileNotFoundError:
            return "ya no existe"
        except OSError as exc:
            return explicar_error(exc)

    hechos, fallos = [], []
    carpetas: set[str] = set()
    total = len(rutas)
    vistos = 0
    with ThreadPoolExecutor(hilos) as grupo:
        for i in range(0, total, lote):
            if cancelado and cancelado():
                fallos.append("Cancelado por el usuario")
                break
            trozo = rutas[i:i + lote]
            # El orden de map es el de entrada: el resto va en un solo hilo.
            for r, error in zip(trozo, grupo.map(borrar, trozo, chunksize=1)):
                if error:
                    fallos.append(f"{os.path.basename(r)}: {error}")
                else:
                    hechos.append(r)
                    carpetas.add(os.path.dirname(r))
                    if diario:
                        diario.anotar("borrar", r)
                if fin_archivo:
                    fin_archivo(r, not error, error or "borrado")
            vistos += len(trozo)
            if progreso:
                progreso(vistos, total, os.path.basename(trozo[-1]), 1, 1)

    # Carpetas que se han quedado vacias. rmdir falla si queda algo dentro,
    # asi que no puede llevarse nada. Las raices se conservan.
    for c in sorted(carpetas, key=len, reverse=True):
        while _raiz_basura(_norm(c)) not in ("", _norm(c)):
            try:
                os.rmdir(ruta_larga(c))
            except OSError:
                break
            c = os.path.dirname(c)
    return hechos, fallos


# Borrar la cache de un programa abierto puede dejar su perfil a medias.
_DUENOS_CACHE = (
    ("chrome.exe", "/google/chrome/", "Chrome"),
    ("msedge.exe", "/microsoft/edge/", "Edge"),
    ("brave.exe", "/bravesoftware/", "Brave"),
    ("vivaldi.exe", "/vivaldi/", "Vivaldi"),
    ("opera.exe", "/opera software/", "Opera"),
    ("firefox.exe", "/mozilla/firefox/", "Firefox"),
    ("discord.exe", "/discord/", "Discord"),
    ("slack.exe", "/slack/", "Slack"),
    ("spotify.exe", "/spotify/", "Spotify"),
    ("code.exe", "/roaming/code/", "Visual Studio Code"),
)


def duenos_abiertos(rutas) -> list[str]:
    """Programas en marcha cuya cache esta entre `rutas`."""
    if not ES_WINDOWS:
        return []
    try:
        salida = subprocess.run(
            ["tasklist", "/fo", "csv", "/nh"], capture_output=True, timeout=15,
            creationflags=0x08000000).stdout.decode("ascii", "ignore").lower()
    except (OSError, subprocess.SubprocessError):
        return []
    return _duenos_en_marcha(rutas, salida)


def _duenos_en_marcha(rutas, procesos: str) -> list[str]:
    activos = [(t, n) for exe, t, n in _DUENOS_CACHE if f'"{exe}"' in procesos]
    if not activos:
        return []
    carpetas = {_norm(r).rpartition("/")[0] + "/" for r in rutas}
    return [n for t, n in activos if any(t in c for c in carpetas)]


# --------------------------------------------------------------------------
# Que se puede mover sin estropear nada
# --------------------------------------------------------------------------

_TIENDAS = (("/steamapps/", "Steam"), ("/epic games/", "Epic Games"),
            ("/xboxgames/", "la aplicacion Xbox"),
            ("/gog galaxy/", "GOG Galaxy"))


def carpetas_de_programas(programas: list[Programa]) -> dict[str, str]:
    """{carpeta normalizada: nombre}. Se ignoran las que no son propias de un
    programa, como la raiz de una unidad: marcarian media unidad como suya."""
    casa = _norm(str(Path.home()))
    fuera = {}
    for p in programas:
        n = _norm(p.ubicacion)
        if n.count("/") >= 1 and not _bajo_n(casa, n):
            fuera[n] = p.nombre
    return fuera


def no_mover(ruta: str, carpetas: dict[str, str]) -> str:
    """Motivo por el que mover ese archivo romperia algo, o ""."""
    rn = _norm(ruta)
    for tramo, tienda in _TIENDAS:
        if tramo in rn:
            return f"es de un juego: muevelo desde {tienda}, no desde aqui"
    n = rn
    while "/" in n:
        n = n.rpartition("/")[0]
        if n in carpetas:
            return f"forma parte de {carpetas[n]}: moverlo lo estropearia"
    if "/appdata/" in rn or "/programdata/" in rn:
        return "lo usa un programa instalado: moverlo puede estropearlo"
    return ""


def mismo_volumen(a: str, b: str) -> bool:
    return (os.path.splitdrive(os.path.abspath(a))[0].upper()
            == os.path.splitdrive(os.path.abspath(b))[0].upper())


def _forzar_borrado(funcion, ruta, _exc) -> None:
    """Windows no borra lo que es de solo lectura: se le quita y se repite."""
    os.chmod(ruta, stat.S_IWRITE)
    funcion(ruta)


def _borrar_arbol(carpeta: str) -> None:
    if sys.version_info >= (3, 12):
        shutil.rmtree(ruta_larga(carpeta), onexc=_forzar_borrado)
    else:
        shutil.rmtree(ruta_larga(carpeta), onerror=_forzar_borrado)


def _borrar_archivo(ruta: str) -> None:
    try:
        os.remove(ruta_larga(ruta))
    except PermissionError as exc:
        if os.stat(ruta_larga(ruta)).st_mode & stat.S_IWRITE:
            raise                         # no es solo lectura: esta en uso
        _forzar_borrado(os.remove, ruta_larga(ruta), exc)


def _mover_uno(origen: str, final: str, aviso=None) -> str:
    """Copia verificada y borrado del origen. Lanza si algo no cuadra, y en
    ese caso el origen sigue entero y en el destino no queda nada.

    Devuelve "" o, si el original de una carpeta no se pudo borrar del todo,
    la ruta donde han quedado sus restos.
    """
    es_carpeta = os.path.isdir(origen)
    tam = tam_de(origen)

    if mismo_volumen(origen, final):
        # Dentro de la misma unidad es instantaneo: no se copia nada.
        os.replace(ruta_larga(origen), ruta_larga(final))
        if aviso:
            aviso(max(tam, 1), max(tam, 1))
        return ""

    copia = final + SUFIJO_PARCIAL
    try:
        if es_carpeta:
            _copiar_arbol(origen, copia, max(tam, 1), aviso)
            copiado = _tam_carpeta(copia)
        else:
            _copiar_con_progreso(origen, copia, max(tam, 1), aviso)
            copiado = os.path.getsize(ruta_larga(copia))
        if copiado != tam:
            raise OSError("el tamano copiado no coincide con el original")
        os.replace(ruta_larga(copia), ruta_larga(final))
        copia = final

        if not es_carpeta:
            _borrar_archivo(origen)
            return ""
        # Una carpeta se borra archivo a archivo, y si uno esta en uso se
        # quedaria a medias. Renombrarla antes es todo o nada: si Windows
        # no deja, el original no se ha tocado y se deshace la copia.
        apartada = _destino_libre(os.path.dirname(origen),
                                  os.path.basename(origen) + SUFIJO_BORRAR)
        os.rename(ruta_larga(origen), ruta_larga(apartada))
    except Exception:
        try:
            if os.path.isdir(ruta_larga(copia)):
                _borrar_arbol(copia)
            elif os.path.exists(ruta_larga(copia)):
                _borrar_archivo(copia)
        except OSError:
            pass
        raise

    try:
        _borrar_arbol(apartada)
    except OSError:
        return apartada                   # la copia buena ya esta en su sitio
    return ""


def mover(rutas, destino_raiz, conservar_estructura=True,
          progreso=None, fin_archivo=None, cancelado=None,
          diario: Diario | None = None):
    """Mueve archivos o carpetas a otra particion conservando la estructura.

    Copia a un nombre temporal, comprueba el tamano, lo renombra al nombre
    definitivo y solo entonces borra el origen. Si algo se corta a mitad no
    queda un archivo incompleto con pinta de bueno.

    Devuelve (rutas movidas, mensajes de error).
    """
    hechos, fallos = [], []
    destino_raiz = os.path.abspath(destino_raiz)
    total = len(rutas)

    try:
        os.makedirs(ruta_larga(destino_raiz), exist_ok=True)
    except OSError as exc:
        raise ErrorAccion(f"No se puede usar la carpeta de destino: {exc}")

    # Comprobar el hueco antes de empezar evita dejar el trabajo a medias
    # con el disco lleno, que es la peor forma de fallar.
    # Lo que ya esta en esa unidad solo se renombra: no necesita hueco.
    necesario = sum(tam_de(r) for r in rutas
                    if not mismo_volumen(r, destino_raiz))
    libre = uso_disco(destino_raiz)[2]
    if libre and necesario > libre:
        raise ErrorAccion(
            f"Hacen falta {humano(necesario)} y en el destino solo quedan "
            f"{humano(libre)} libres.")

    for i, r in enumerate(rutas, 1):
        if cancelado and cancelado():
            fallos.append("Cancelado por el usuario")
            break

        nombre = os.path.basename(r.rstrip("\\/")) or r

        def aviso(hecho, tam_total, _i=i, _n=nombre):
            if progreso:
                progreso(_i, total, _n, hecho, tam_total)

        nivel, motivo = riesgo(r)
        if nivel == INTOCABLE:
            fallos.append(f"{nombre}: {motivo}")
            if fin_archivo:
                fin_archivo(r, False, f"bloqueado, {motivo}")
            continue
        if not os.path.exists(r):
            fallos.append(f"{nombre}: ya no existe")
            if fin_archivo:
                fin_archivo(r, False, "ya no existe")
            continue

        try:
            aviso(0, max(tam_de(r), 1))

            if conservar_estructura:
                unidad, resto = os.path.splitdrive(os.path.abspath(r))
                sub = os.path.dirname(resto).lstrip("\\/")
                carpeta = os.path.join(destino_raiz,
                                       unidad.replace(":", "").upper(), sub)
            else:
                carpeta = destino_raiz

            # Mover una carpeta dentro de si misma deja el sistema en un
            # estado imposible, asi que se rechaza antes de tocar nada.
            if os.path.isdir(r) and _bajo(carpeta, r):
                raise ErrorAccion("el destino esta dentro de la propia carpeta")

            os.makedirs(ruta_larga(carpeta), exist_ok=True)
            final = _destino_libre(carpeta, nombre)

            restos = _mover_uno(r, final, aviso)

            hechos.append(r)
            if diario:
                diario.anotar("mover", r, final, ok=True)
            if fin_archivo:
                fin_archivo(r, True, final)
            if restos:
                fallos.append(f"{restos}: {AVISO_RESTOS}")
                if fin_archivo:
                    fin_archivo(restos, False, AVISO_RESTOS)

        except Exception as exc:
            msg = explicar_error(exc) if isinstance(exc, OSError) else str(exc)
            fallos.append(f"{nombre}: {msg}")
            if diario:
                diario.anotar("mover", r, ok=False, detalle=msg)
            if fin_archivo:
                fin_archivo(r, False, msg)

    return hechos, fallos


def deshacer_movimientos(entradas, progreso=None, fin_archivo=None,
                         cancelado=None, diario: Diario | None = None):
    """Devuelve a su sitio lo movido. `entradas` es [(origen, destino)].

    Es la operacion inversa de mover(): ahora el destino es el origen.
    Solo se intenta si el sitio original sigue libre, para no pisar nada.
    """
    hechos, fallos = [], []
    total = len(entradas)
    for i, (origen, destino) in enumerate(entradas, 1):
        if cancelado and cancelado():
            fallos.append("Cancelado por el usuario")
            break
        nombre = os.path.basename(origen)

        def aviso(hecho, tam_total, _i=i, _n=nombre):
            if progreso:
                progreso(_i, total, _n, hecho, tam_total)

        if not os.path.exists(destino):
            fallos.append(f"{nombre}: la copia movida ya no esta en {destino}")
            if fin_archivo:
                fin_archivo(destino, False, "la copia movida ya no esta")
            continue
        if os.path.exists(origen):
            fallos.append(f"{nombre}: ya hay algo en el sitio original")
            if fin_archivo:
                fin_archivo(destino, False, "ya hay algo en el sitio original")
            continue
        try:
            os.makedirs(ruta_larga(os.path.dirname(origen)), exist_ok=True)
            aviso(0, max(tam_de(destino), 1))
            restos = _mover_uno(destino, origen, aviso)
            hechos.append(destino)
            if diario:
                diario.anotar("deshacer", destino, origen, ok=True)
            if fin_archivo:
                fin_archivo(destino, True, origen)
            if restos:
                fallos.append(f"{restos}: {AVISO_RESTOS}")
                if fin_archivo:
                    fin_archivo(restos, False, AVISO_RESTOS)
        except Exception as exc:
            msg = explicar_error(exc) if isinstance(exc, OSError) else str(exc)
            fallos.append(f"{nombre}: {msg}")
            if diario:
                diario.anotar("deshacer", destino, ok=False, detalle=msg)
            if fin_archivo:
                fin_archivo(destino, False, msg)
    return hechos, fallos


# --------------------------------------------------------------------------
# Modo consola, util para probar sin interfaz
# --------------------------------------------------------------------------

if __name__ == "__main__":
    raices = sys.argv[1:] or [str(Path.home())]
    print(f"Analizando: {', '.join(raices)}\n")

    esc = Escaner()
    r = esc.recorrer(raices, al_progresar=lambda n, c: print(
        f"\r  {n:,} archivos...", end="", flush=True))
    print(f"\r  {len(r.archivos):,} archivos, {humano(r.total_bytes)}, "
          f"{r.segundos:.1f}s, {r.errores} sin acceso")
    if r.bytes_en_nube:
        print(f"  {humano(r.bytes_en_nube)} son archivos solo en la nube "
              f"que no ocupan disco de verdad")
    print()

    print("Lo que mas ocupa por carpeta")
    for ruta, tam in por_carpeta(r.archivos)[:10]:
        print(f"  {humano(tam):>12}  {ruta}")

    print("\nArchivos mas grandes")
    for a in mayores(r.archivos, 10):
        print(f"  {humano(a.tam):>12}  {a.ruta}")

    print("\nGrandes y sin tocar en un ano")
    for a in olvidados(r.archivos)[:10]:
        print(f"  {humano(a.tam):>12}  {a.dias_sin_tocar:>5}d  {a.ruta}")

    print("\nBasura reconocida")
    grupos_basura = basura(r.archivos)
    for cat, lista in sorted(grupos_basura.items(),
                             key=lambda x: sum(a.tam for a in x[1]), reverse=True):
        print(f"  {humano(sum(a.tam for a in lista)):>12}  {cat} ({len(lista)})")
    if not grupos_basura:
        print("  (nada)")

    if ES_WINDOWS:
        tam_pap, n_pap = papelera_info()
        print(f"\nPapelera: {humano(tam_pap)} en {n_pap:,} elementos")

    print("\nBuscando duplicados...")
    g = duplicados(r.archivos)
    print(f"  {len(g)} grupos, {humano(espacio_recuperable(g))} recuperables")
