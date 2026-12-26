# Discan

Analizador de espacio en disco para Windows. Te dice qué ocupa tu disco,
qué se puede borrar sin romper nada y qué conviene mover a otra unidad.
Gratis, sin conexión y sin cuentas.

## Descargar e instalar

1. Ve a **[Releases](../../releases/latest)** y baja
   `Discan-x.y.z-windows.zip`.
2. **Descomprímelo entero.** Desde dentro del .zip no funciona.
3. Doble clic en `instalar.bat` y acepta el permiso de administrador.
4. Ábrelo desde el acceso directo del escritorio.

No hace falta tener Python ni ninguna otra cosa instalada. Para quitarlo:
Configuración → Aplicaciones → Discan → Desinstalar.

**Aviso de Windows.** Saldrá "Windows protegió tu PC" porque el programa
no está firmado digitalmente. Pulsa *Más información → Ejecutar de todas
formas*. Algún antivirus puede marcarlo también: es un falso positivo
habitual en programas empaquetados con PyInstaller. Si prefieres no
fiarte, el código está entero aquí y puedes construirlo tú mismo.

**Pide administrador al abrirse** a propósito: sin esos permisos no puede
leer buena parte de `C:\` y el análisis sale incompleto.

## Qué hace

| Sección | Para qué |
|---|---|
| Resumen | Cuánto puedes recuperar, dónde está el peso y cuánto ocupa la papelera, con botón para vaciarla |
| Archivos grandes / Sin abrir hace tiempo | Para mover a otra unidad: eliges cuál y ves cuánto queda libre |
| Duplicados | Archivos idénticos byte a byte |
| Basura reconocida | Temporales, cachés, volcados, descargas a medias e instaladores viejos |
| Programas instalados / Versiones repetidas | Qué ocupa cada programa y cuáles tienes instalados varias veces |
| Restos de programas | Carpetas que dejaron programas ya desinstalados |
| Actividad | Todo lo movido o borrado, con botón para deshacer los movimientos |

Las listas se pueden ordenar por cualquier columna y filtrar con el
buscador, y cada grupo tiene su "Seleccionar todo".

## Lo que nunca hace

- **Borrar tus archivos directamente.** Van a la papelera. Solo los
  temporales, cachés y registros se pueden borrar sin pasar por ella, con un
  botón aparte que lo avisa. Si en algún caso
  Windows no lo permite (unidades de red, memorias USB, discos FAT/exFAT,
  elementos más grandes que la papelera), avisa antes de continuar.
- **Tocar lo del sistema.** Windows, Archivos de programa, archivos en uso
  como `hiberfil.sys`, y los discos de máquinas virtuales, WSL y Docker
  aparecen en las listas pero bloqueados.
- **Dar por basura algo tuyo.** Solo cuenta como basura lo que está dentro
  de carpetas conocidas de temporales y caché, más las descargas cortadas y
  los instaladores viejos de Descargas. Una carpeta tuya llamada `temp` no
  cuenta.
- **Borrar todas las copias de un duplicado.** Aunque las marques todas,
  deja una y te dice cuál (salvo que todas sean basura reconocida).
- **Desinstalar programas.** Te dice cuáles sobran; los quitas tú desde
  Configuración.
- **Conectarse a internet.**

Cada operación queda apuntada en `%LOCALAPPDATA%\Discan\actividad.jsonl`.

## Construirlo desde el código

Necesitas Python 3.10 o superior (recomendado 3.12 de python.org).

```
construir.bat
```

Crea un entorno aislado en `.venv` sin tocar tu Python, instala las
dependencias, empaqueta el programa en `dist\Discan\` y genera el `.zip`
para compartir en `publicar\`. Después, `instalar.bat` lo instala.

Para probar cambios sin empaquetar:

```
.venv\Scripts\python.exe app.py
```

Cómo está hecho, cómo ampliarlo y cómo resolver los errores habituales:
[INSTRUCCIONES.md](INSTRUCCIONES.md).

## Licencia

[MIT](LICENSE). Se entrega tal cual, sin garantía: revisa lo que marcas
antes de confirmar y ten copia de lo que no puedas perder.
