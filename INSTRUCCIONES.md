# Discan — manual

Analizador de espacio en disco. Todo local, sin conexion ni cuentas.

> **Sin garantia.** Discan borra y mueve archivos. Esta hecho para no
> poder romper nada —todo va a la papelera, los archivos del sistema estan
> bloqueados, cada movimiento se verifica— pero ningun programa es
> infalible. Revisa lo que marcas antes de confirmar, y ten una copia de
> seguridad de lo que no puedas perder. Usalo bajo tu responsabilidad.

---

## 1. Archivos del proyecto

| Archivo | Que es | Lo tocas para |
|---|---|---|
| `motor.py` | Toda la logica: recorrer el disco, agrupar, detectar basura, mover y borrar. No sabe nada de la interfaz. | Cambiar reglas, anadir analisis nuevos |
| `app.py` | La interfaz: pantallas, colores, botones. Llama a `motor.py` pero no calcula nada por su cuenta. | Cambiar el aspecto, anadir secciones |
| `requirements.txt` | Librerias necesarias | Casi nunca |
| `construir.bat` | Genera el ejecutable | Solo la linea `set "PY="` si cambias de Python |
| `instalar.bat` | Instala el programa: lo copia, crea el acceso directo y lo registra en Windows | Nunca |
| `desinstalar.bat` | Lo quita todo | Nunca |
| `instalador.iss` | Opcional: receta para empaquetarlo en un solo `.exe` de instalacion | Nunca |
| `tests/` | Comprobaciones de las reglas que evitan perder datos | Al cambiar reglas de `motor.py` |
| `README.md` | Portada del repositorio en GitHub | Al publicar una version nueva |
| `LICENSE` | Licencia MIT | Nunca |
| `.gitignore` | Lo que no se sube a GitHub (`.venv`, `dist`, `publicar`...) | Nunca |
| `INSTRUCCIONES.md` | Esto | — |

Esa separacion entre `motor.py` y `app.py` es lo que hace que ampliar el
programa sea barato. El apartado 6 lo explica con ejemplos.

---

## 2. Preparar el ordenador (una sola vez)

**Python 3.10 o superior.** Compruebalo con `python -V`. Si da menos de
3.10, o si `pip` y `python` apuntan a instalaciones distintas, instala
Python 3.12 desde python.org marcando "Add python.exe to PATH".

Si prefieres no tocar tu Python actual, abre `construir.bat` y pon la ruta
completa del interprete que quieras usar en la linea `set "PY="`.

Y nada mas. `instalar.bat` usa solo herramientas que Windows ya trae.

---

## 3. Construir el programa

### Paso 1: construir

Doble clic en `construir.bat`. Comprueba el Python, instala las
dependencias en una carpeta `.venv` propia —sin tocar el Python del
sistema— y empaqueta el programa en `dist\Discan\`. La primera vez tarda
varios minutos porque descarga PyInstaller y comprime todo.

Al final genera tambien `publicar\Discan-X.Y.Z-windows.zip`: el programa
ya construido con `instalar.bat`, `desinstalar.bat` y un LEEME. Es lo que
se comparte (apartado 14).

### Paso 2: instalar

Doble clic en `instalar.bat`. Pide permiso de administrador, propone una
carpeta (pulsa Enter o escribe otra), copia el programa, crea el acceso
directo del escritorio y la entrada del menu inicio, y lo registra en
Configuracion > Aplicaciones para que se pueda desinstalar como cualquier
otro programa.

Por defecto propone `C:\Program Files\Discan`. Si en C: quedan menos de
2 GB libres propone la unidad fija con mas espacio, que suele ser justo lo
que hace falta en el ordenador donde uno instala un limpiador de disco.
Cualquier otra ruta vale: escribela y listo. Si no acaba en `Discan` se
crea dentro una carpeta con ese nombre (`D:\Programas` se convierte en
`D:\Programas\Discan`).

El instalador **se niega a instalar sobre la carpeta del proyecto**, que
borraria el codigo fuente, y sobre cualquier carpeta que ya tenga archivos
y no sea una instalacion anterior de Discan.

Para quitarlo: Configuracion > Aplicaciones > Discan > Desinstalar, o el
`desinstalar.bat` que queda dentro de la carpeta instalada. Solo borra los
archivos del programa: si guardaste algo tuyo en esa carpeta, se queda.

> **Si tienes la 1.3.0**, no uses su desinstalador si guardaste otras cosas
> en su carpeta: la borraba entera. Instala antes la version nueva, que lo
> sustituye por el corregido.

### Opcional: un instalador de un solo archivo

Si algun dia quieres un `.exe` unico de instalacion, del tipo que se puede
mandar por correo, instala Inno Setup 6 desde jrsoftware.org y vuelve a
ejecutar `construir.bat`: detectara que esta y generara
`instalador\Discan-X.Y.Z-instalador.exe` usando `instalador.iss`. Es puro
lujo, no hace falta para nada de lo anterior, y solo se necesita en el
ordenador donde construyes, nunca en el que usa el programa.

### Sobre el aviso de Windows

Al abrir el instalador saldra una pantalla azul de "Windows protegio tu
PC". Es normal: el ejecutable no esta firmado digitalmente y Windows
desconfia de todo lo que no lo esta. Pulsa "Mas informacion" y luego
"Ejecutar de todas formas".

Tambien pedira permiso de administrador cada vez que abras Discan. Eso es
a proposito: sin permisos elevados no puede leer buena parte de `C:\` y el
analisis saldria incompleto. Si te molesta y prefieres un analisis parcial
sin ventana de permisos, quita la linea `--uac-admin` de `construir.bat` y
vuelve a construir.

> Si eres un usuario estandar y tienes que escribir credenciales de otra
> cuenta de administrador, el programa se ejecuta **como ese otro usuario**:
> "Solo mi carpeta" analizara el perfil del administrador, no el tuyo. En
> ese caso conviene construir sin `--uac-admin`.

---

## 4. Actualizar a una version nueva

1. Edita lo que quieras en `motor.py` o `app.py`.
2. Sube el numero en la linea `VERSION = "X.Y.Z"` de `app.py`. **Ese es el
   unico sitio donde se toca la version**; todo lo demas la lee de ahi.
3. Doble clic en `construir.bat`.
4. Doble clic en `instalar.bat`, eligiendo la misma carpeta de antes.

**Cierra Discan antes de reinstalar.** Windows no deja sobrescribir un
ejecutable que esta abierto. El instalador lo comprueba y avisa en vez de
dejar la copia a medias.

No hace falta desinstalar primero: el instalador deja `_internal` identica
a la recien construida y borra de ella los restos de la version anterior,
que mezclados con los nuevos daban cuelgues raros al arrancar. Lo demas que
haya en la carpeta no se toca.

### Probar sin construir

Mientras desarrollas no compiles cada vez. Ejecuta directamente:

```
python app.py
```

Arranca en segundos. Construye solo cuando quieras congelar una version.

Y antes de construir, pasa los tests:

```
python -m unittest discover tests
```

---

## 5. Que hace cada seccion

- **Resumen**: espacio recuperable, reparto por carpeta y por tipo, y el
  tamano de la papelera con un boton para vaciarla.
- **Archivos grandes**: los 200 mayores, para llevarlos a otra unidad. Aqui
  y en la seccion siguiente solo se puede mover, no borrar. "Seleccionar
  todo" deja fuera la basura y lo que pertenece a programas y juegos.
- **Sin abrir hace tiempo**: mas de 20 MB y un ano sin actividad. Estos son
  para mover a otra unidad, no para borrar.
- **Duplicados**: comparacion en tres pasadas (tamano, primer MB, archivo
  completo). Solo mira archivos de mas de 5 MB.
- **Basura reconocida**: temporales, caches, registros, descargas a medias
  e instaladores viejos. Ver apartado 8.
- **Programas instalados**: leidos del registro, con estimacion de cuanto
  llevan sin usarse.
- **Restos de programas**: carpetas en AppData y ProgramData sin programa
  que las reclame.
- **Actividad**: registro de todo lo movido y borrado, con la hora y el
  resultado de cada archivo, y el boton para deshacer los movimientos.

### Ordenar y filtrar las listas

Las secciones que listan archivos llevan una cabecera con cuatro columnas
—**Nombre**, **Carpeta**, **Antiguedad** y **Tamano**— y todas se pueden
pulsar para ordenar por ellas. Una flecha marca cual esta activa y en que
sentido; pulsando otra vez se invierte. Por defecto se ordena por tamano
de mayor a menor, que es lo que casi siempre buscas.

En las secciones con grupos (duplicados, basura) el criterio se aplica
**dentro de cada grupo y tambien entre grupos**, para que "de mayor a
menor" signifique lo mismo en los dos niveles.

A la derecha del titulo hay un cuadro de busqueda: escribe parte de un
nombre o de una ruta y la lista se reduce a lo que coincide. Se aplica
sobre la lista completa, no solo sobre lo que se ve en pantalla.

**Cada seccion tiene su propia seleccion.** Lo que marcas para mover en
Archivos grandes no se ve afectado por lo que borres en Basura.

**Solo se dibujan 150 filas de golpe.** Al final de la lista hay un
"Mostrar 150 mas". No es una limitacion: construir miles de filas deja la
ventana pegada durante segundos y nadie las lee. **"Seleccionar todo"
incluye tambien las que no estan dibujadas**, asi que no hace falta ir
cargandolas para marcarlas.

---

## 6. Como esta hecho por dentro

### El flujo de un analisis

```
Pulsas Analizar
   -> app.py lanza un hilo aparte (para que la ventana no se congele)
   -> motor.Escaner().recorrer()   devuelve una lista de objetos Archivo
   -> motor.mayores/olvidados/basura()  clasifica esa lista
   -> motor.duplicados()           agrupa los identicos
   -> motor.programas_instalados() lee el registro de Windows
   -> motor.restos_de_programas()  busca carpetas huerfanas
   -> motor.papelera_info()        consulta la papelera por API
   -> app.py lo guarda todo en un objeto Datos y pinta la seccion activa
```

Todo eso se calcula **una sola vez, al terminar el analisis**. Cambiar de
seccion solo lee de ese objeto: no se vuelve a tocar el disco ni a
recorrer la lista de archivos. Es la diferencia entre un menu instantaneo
y uno que se queda pensando dos segundos en cada clic.

El otro motivo de que la ventana vaya suelta es que ningun cambio pequeno
llama a `page.update()`. Refrescar una etiqueta de progreso reenvia el
arbol entero de la interfaz; refrescar solo esa etiqueta, no. Para eso
esta `seguro_update()` en `app.py`: si vas a tocar la interfaz desde un
bucle o desde un hilo, usalo en vez de `page.update()`.

### Anadir una seccion nueva, por ejemplo estadisticas

**a)** Si necesitas un calculo nuevo, escribelo en `motor.py` como una
funcion suelta que reciba la lista de archivos:

```python
def por_antiguedad(archivos):
    """Cuanto espacio hay en cada franja de edad."""
    franjas = {"menos de 1 mes": 0, "1 a 6 meses": 0,
               "6 a 12 meses": 0, "mas de 1 ano": 0}
    for a in archivos:
        d = a.dias_sin_tocar
        if d < 30:    franjas["menos de 1 mes"] += a.tam
        elif d < 180: franjas["1 a 6 meses"] += a.tam
        elif d < 365: franjas["6 a 12 meses"] += a.tam
        else:         franjas["mas de 1 ano"] += a.tam
    return franjas
```

**b)** En `app.py`, anade una linea a la lista `SECCIONES`:

```python
("estadisticas", "Estadisticas", I.INSIGHTS),
```

**c)** Crea el metodo `_estadisticas` y llamalo desde `pintar_seccion`.
Copia la estructura de `_resumen`, que ya tiene barras de proporcion
hechas y funcionando.

Si la seccion **lista archivos** y quieres que herede la cabecera
ordenable, el buscador y la paginacion, no pintes controles a mano:
devuelve una lista de `Bloque` desde `bloques_de_seccion()` y anade la
clave a `CON_TABLA`. Todo lo demas sale gratis.

### Cambiar los colores

Las constantes del principio de `app.py` (`FONDO`, `PANEL`, `BORDE`,
`TEXTO`, `TENUE`, `ACENTO`, `PELIGRO`, `OK`, `LINEA`) controlan toda la
paleta. No hay ningun color escrito a mano en el resto del archivo.

---

## 7. Mover archivos entre particiones

Mover de una unidad a otra no es un renombrado: hay que copiar el archivo
entero y despues borrar el original. Un archivo de 2 GB tarda minutos. Lo
que veras mientras tanto:

- Una barra de avance medida en bytes, no en numero de archivos, con el
  nombre del que se esta copiando en ese momento.
- Los botones bloqueados hasta que termine, para que no se puedan lanzar
  dos operaciones sobre los mismos archivos a la vez.
- La seccion Actividad, que se abre sola y va anotando cada archivo segun
  se completa.
- Los archivos ya movidos desaparecen de las listas en cuanto terminan.

Cada elemento se copia primero a un nombre acabado en `.discan-parcial`,
se comprueba que el tamano coincide con el original, se renombra al nombre
definitivo y **solo entonces** se borra el origen. Si se corta la luz a
mitad te quedara un `.discan-parcial` suelto, que puedes borrar sin miedo:
el original sigue intacto en su sitio.

Antes de empezar se comprueba que en el destino cabe todo. Tambien
funciona con carpetas enteras, no solo con archivos sueltos.

El boton Cancelar no interrumpe el archivo en curso: termina ese y no
empieza el siguiente. Cortar una copia a mitad dejaria un archivo
incompleto.

---

## 8. Que se considera basura, y por que tan poco

La seccion "Basura reconocida" promete que lo que sale ahi se puede borrar
sin pensar. Para que eso sea verdad, la regla es **por ubicacion, no por
parecido**:

- Se considera basura lo que vive dentro de una carpeta conocida: la de
  temporales del sistema y del usuario, `CrashDumps`, las caches de
  Windows, de NVIDIA/AMD, de pip y npm, y las subcarpetas de cache de los
  navegadores y programas de la lista (`BASES_CACHE` en `motor.py`).
- **Una carpeta tuya llamada `temp` o `cache` no cuenta.** Un `.log` de
  tus proyectos tampoco. Solo cuentan dentro de esas raices.
- Las unicas excepciones que valen en cualquier punto del disco son las
  descargas cortadas de Chrome (`.crdownload`) con mas de una semana de
  antiguedad; el margen evita cargarse una descarga en curso o en pausa.
- Sueltos en Descargas, no en subcarpetas, cuentan tambien los `.part`,
  `.partial` y `.download` de mas de una semana, y los instaladores sin
  tocar desde hace mas de tres meses. Un `.exe` solo cuenta si su nombre
  dice que es un instalador (`setup`, `install`...): si no, puede ser un
  programa portable.
- Los torrents a medias (`.!ut`) no cuentan nunca: se pueden reanudar.

Si quieres anadir una ubicacion nueva, editala en `_raices_basura()` o en
`_bases_cache()` de `motor.py`, no en una lista de subcadenas. Una regla
por subcadena se aplica a **todas** las rutas del disco, y ahi es donde
estos programas se llevan por delante cosas que no debian.

### Borrar definitivamente

La papelera no esta hecha para cientos de miles de archivos: tarda horas y
el espacio no se libera hasta vaciarla. Por eso los temporales, las caches y
los registros tienen ademas un boton que los borra **sin papelera y sin
vuelta atras**, tambien accesible desde el Resumen. Sus limites:

- Solo vale para esas tres categorias. Lo de Descargas va siempre a la
  papelera, y tus archivos tambien.
- Cada archivo se vuelve a comprobar justo antes de borrarlo, siguiendo su
  ruta real: un enlace dentro de Temp no puede llevar a tus documentos.
- Los temporales de menos de un dia no se tocan: puede estar usandolos un
  instalador.
- Lo que este en uso se salta y se cuenta al final.

### Caches de navegador

Borrar la cache de Chrome o Edge con el navegador **abierto** puede dejar
su perfil en un estado raro. Discan te avisa si lo detecta en marcha antes
de un borrado definitivo: cierralo y repite.

---

## 9. Si te has equivocado

Esto es lo primero que hay que leer cuando algo sale mal.

**Has borrado algo que no querias.** Esta en la papelera de reciclaje del
sistema. Abrela, busca el archivo, boton derecho, Restaurar. Vuelve a su
carpeta original. Mientras no vacies la papelera, no se ha perdido nada.

**Has movido algo que no querias.** Ve a la seccion Actividad y pulsa
"Deshacer movimientos": devuelve a su carpeta original todo lo movido en
la sesion. Se salta los que ya no esten en el destino o cuyo sitio
original este ocupado, y te lo dice. Si ya cerraste el programa, el
destino exacto de cada archivo esta apuntado en el diario (abajo).

**Quieres ver que paso exactamente.** Cada operacion queda escrita en:

```
%LOCALAPPDATA%\Discan\actividad.jsonl
```

Una linea JSON por operacion, con hora, accion, origen, destino y el
error si lo hubo. Sobrevive al cierre del programa y a la desinstalacion.

**El espacio no ha bajado.** Normal: lo que Discan "borra" esta en la
papelera y sigue ocupando. Vacia la papelera desde el boton del Resumen o
desde el Explorador. Hasta entonces no se libera ni un byte.

---

## 10. Lo que el programa nunca hace

- **No borra tus archivos directamente**: van a la papelera del sistema. Lo
  unico que se puede borrar sin papelera son temporales, caches y registros,
  y solo si pulsas ese boton (apartado 8). Hay ademas dos
  excepciones que no dependen de Discan sino de Windows, y que el programa
  detecta y te avisa antes de continuar:
  - en **unidades de red, memorias USB y discos FAT32/exFAT** no hay
    papelera, asi que ahi el borrado es definitivo;
  - un archivo o carpeta **mas grande que la capacidad de la papelera** se
    elimina sin preguntar, y si el conjunto la llena, Windows elimina lo
    mas antiguo que hubiera dentro. La capacidad se estima en el 5% del
    disco, que es el valor habitual.
- **No borra todas las copias de un duplicado a la vez**, aunque las marques
  desde secciones distintas: deja una fuera y te dice cual. La excepcion es
  cuando todas son basura reconocida.
- **No toca `C:\Windows` ni `Archivos de programa`**, ni `Package Cache`
  de ProgramData, ni `AppData\Local\Packages`, ni la carpeta `Recovery`:
  estan bloqueados y rechaza cualquier accion sobre ellos. **El resto de
  `ProgramData` y de `AppData` si es accesible**, y de hecho la seccion
  "Restos de programas" propone carpetas de ahi: revisalas una por una.
- No desinstala programas. Te dice cuales sobran; desinstalar lo haces tu
  desde Configuracion, que es donde no se rompe nada.
- No mueve programas instalados. Si quieres uno en otra unidad,
  desinstalalo y reinstalalo alli eligiendo la carpeta.
- No toca el registro de Windows salvo para leer la lista de programas
  instalados.
- No envia nada a internet.

---

## 11. Tres datos que no son exactos, y por que

**"Dias sin tocar" de un archivo.** Windows suele traer desactivada la
actualizacion de la fecha de ultimo acceso en NTFS, por rendimiento.
Discan usa la mas reciente entre acceso y modificacion. Es una buena
aproximacion, no un dato fiable al dia.

**"Dias sin actividad" de un programa.** No existe un campo fiable en el
registro de Windows. Se estima mirando el archivo mas reciente de su
carpeta de instalacion. Distingue bien lo abandonado de lo vivo, pero
comprueba antes de desinstalar algo por esa cifra.

**El total analizado no cuadra con el del Explorador, a proposito.**
Quedan fuera la papelera (se mide aparte, en el Resumen), las carpetas del
sistema y lo que no se pudo leer por permisos. Ademas, los archivos de
OneDrive "solo en linea" dicen ocupar su tamano completo y en realidad
ocupan cero: Discan los marca aparte, no los cuenta como espacio
recuperable y **no los lee al buscar duplicados**, porque leerlos
obligaria a OneDrive a descargarlos enteros.

---

## 12. Si algo falla

| Sintoma | Causa casi segura |
|---|---|
| `ModuleNotFoundError: flet` al hacer `python app.py` | `pip` y `python` son instalaciones distintas. Usa siempre `python -m pip install -r requirements.txt` |
| `"flet" no se reconoce` | El CLI no esta en el PATH. Usa `python -m flet_cli.cli pack` |
| Muchos "sin permiso de lectura" | Normal al escanear C:. Abre como administrador para reducirlos |
| `instalar.bat` dice que no encuentra el .exe | No has ejecutado `construir.bat` antes |
| `instalar.bat` dice que Discan esta abierto | Cierralo y repite: Windows no sobrescribe un .exe en uso |
| `desinstalar.bat` dice que la carpeta no es una instalacion | Lo estas ejecutando desde el proyecto y no desde la carpeta instalada. Es la red de seguridad: ahi borraria el codigo fuente |
| La carpeta sigue ahi despues de desinstalar | Contiene archivos que no son de Discan. Miralos antes de borrarla a mano |
| Hay una carpeta `.discan-borrar` | Son restos del original de una carpeta que ya se movio entera. Compruebalo y borrala |
| Hay archivos `.discan-parcial` sueltos | Una copia se corto a mitad. Borralos: el original sigue en su sitio |
| El instalador de un solo archivo no se genera | Falta Inno Setup 6, que es opcional. Usa `instalar.bat` |
| Error compilando: no encuentra `Spanish.isl` | Borra la seccion `[Languages]` de `instalador.iss` |

---

## 13. Lo siguiente que le falta

Por orden de utilidad, para cuando te apetezca seguir:

1. **Mas tests.** `tests/` cubre las reglas que evitan perder datos; falta
   casi todo lo demas, empezando por `motor.mover()`.
2. **Lista de exclusiones** editable por el usuario y guardada entre
   sesiones (carpetas que nunca se analizan ni se ofrecen).
3. **Leer la MFT de NTFS** en vez de recorrer con `scandir`. Es lo que
   hace que WizTree tarde segundos donde esto tarda minutos. Ya se pide
   administrador, que es el unico requisito.
4. **Treemap** del reparto del disco: es la vista que hace que se entienda
   de un vistazo.
5. **Exportar el informe** a CSV o HTML.
6. **Firmar el ejecutable.** Sin firma, SmartScreen lo marca al abrirlo y
   algun antivirus puede dar un falso positivo. Un certificado de firma de
   codigo es de pago.

---

## 14. Publicar una version en GitHub

El codigo y el programa construido van por separado: el codigo en el
repositorio, el `.zip` en las **Releases**.

1. Sube el numero de `VERSION` en `app.py` y ejecuta `construir.bat`.
2. En el repositorio, sube los archivos del codigo que hayas cambiado
   (Add file > Upload files). **Nunca** `.venv`, `dist`, `build`,
   `publicar` ni el `.spec`: se regeneran solos y pesan cientos de MB.
   El `.spec` ademas lleva rutas de tu usuario de Windows.
3. Releases > Draft a new release > tag `vX.Y.Z` > arrastra el `.zip` de
   `publicar\` > Publish release.
