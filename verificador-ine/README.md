# Verificador INE

Revisa un spot de TV contra las especificaciones técnicas del acuerdo **INE/ACRT/23/2025** antes de subirlo al
Sistema de Recepción de Materiales. Mide el archivo en tu computadora (no se sube a ningún lado) y arma un
reporte HTML con el resultado escena por escena.

Un spot de 30 segundos en DVCPRO HD (unos 440 MB) tarda cerca de 20 segundos.

## Instalación (una sola vez)

**Mac, la forma fácil.** Abre Terminal (Cmd + Espacio, escribe `Terminal`, Enter), pega esta línea y presiona Enter:

```bash
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/strauss31-web/pimero/claude/sweet-cannon-m57ay7/verificador-ine/instalar.sh)"
```

Funciona en Mac Intel y Apple Silicon, sin Homebrew y sin contraseña. Baja a `~/VerificadorINE` ffmpeg 6.1.1,
Python 3.13 y el verificador (unos 75 MB), y deja el ícono **Verificar spot INE** en el Escritorio.
Volver a correr la misma línea actualiza el verificador.

**A mano.** Necesitas Python 3.8 o más nuevo y ffmpeg.

Mac con Apple Silicon, usando [Homebrew](https://brew.sh) (Homebrew ya no se instala en Mac Intel):

```bash
brew install python ffmpeg
```

Windows, en PowerShell:

```bash
winget install Python.Python.3.12 Gyan.FFmpeg
```

## Uso

**Arrastrando el video**

- Mac: doble clic en el ícono **Verificar spot INE** del Escritorio, arrastra el video a la ventana y presiona Enter.
  Si instalaste a mano, usa `Verificar spot (Mac).command`; la primera vez macOS puede bloquearlo: clic derecho, Abrir.
- Windows: arrastra el video sobre `Verificar spot (Windows).bat`.

Al terminar se abre el reporte en el navegador. El archivo queda junto al video como `NOMBRE_QC_INE.html`.

**Desde la terminal**

```bash
python3 verificador_ine.py SPOT.mov --abrir
```

Opciones:

| Opción | Para qué |
|---|---|
| `--abrir` | abre el reporte en el navegador |
| `--salida CARPETA` | guarda los reportes en otra carpeta |
| `--json` | guarda también los datos en JSON |
| `--sin-filtro` | mide pixel por pixel, sin ignorar picos de uno o dos pixeles |
| `--sin-imagenes` | no extrae miniaturas ni monitores (más rápido) |

Acepta varios archivos a la vez. También sirve para pre-revisar un ProRes o un H.264 antes del export final:
las revisiones de formato fallarán, pero los niveles y el loudness sí se miden.

## Qué revisa

| Grupo | Revisión | Límite |
|---|---|---|
| Archivo | Códec, contenedor, fps, resolución, campos, bit rate, muestreo, aspecto, audio, peso | DVCPRO HD 1080i60 en .mov, 29.97 fps, 1280x1080, campo superior primero, 100-120 Mbps, PCM 48 kHz 24 bits estéreo, máximo 500 MB |
| Duración | Duración activa, negros al inicio o al final | 30 segundos exactos, sin negros |
| Video | Nivel de negro por escena | 0 mV en cada escena |
| Video | Negros por debajo de cero | nada debajo de 0 mV |
| Video | Blancos | 700 mV ±3 % (máximo 721 mV) |
| Video | Croma | ±350 mV ±5 % (máximo ±367.5 mV) |
| Video | Cuadros negros a la mitad, fades | sin black frames, corte directo |
| Audio | Loudness integrado, constante y por escena | -24 LKFS ±2 |
| Audio | Saturación, true peak | nunca 0 dBFS; recomendado -2 dBTP |
| Audio | Fase L/R, mono, agudos, silencios | fase dentro de 90°, estéreo, hasta 16 kHz como mínimo |

El reporte también trae la forma de onda (en mV) y el vectorscopio de los cuadros que fallan.

## Cómo leer el resultado

- **Falla**: el INE probablemente lo rechaza. Corrígelo.
- **Revisar**: zona dudosa o algo que la herramienta no puede asegurar.
- **Pasa**: dentro de norma.

Cada límite dice de dónde sale: **INE** (cifra del acuerdo), **Dictamen** (criterio que el INE aplicó en un
dictamen real) o **Herramienta** (margen propio).

### Criterios propios

El INE publica el nivel de negro como "0 mV" sin tolerancia. Un dictamen real rechazó un spot porque el negro
"llega a 61 mV". La herramienta usa estos márgenes, que están en `CRITERIOS` al inicio de `verificador_ine.py`:

| Criterio | Valor |
|---|---|
| Negro pasa | lo más oscuro de la escena llega a 7 mV (1 %) o menos |
| Negro falla | la escena nunca baja de 21 mV (3 %) |
| Negro que sube (revisar) | la escena sí toca negro, pero el piso pasa de 21 mV en 10 cuadros o más |
| Negro bajo cero falla | piso por debajo de -7 mV |
| Loudness constante falla | short-term fuera de -26 a -22 LKFS por 1 segundo seguido |
| Loudness por escena | solo califica escenas de 2 segundos o más |

"Lo más oscuro de la escena" es el piso que alcanzan al menos 3 cuadros o el 5 % de la escena, para que un
cuadro suelto no esconda la falla.

El criterio de negro se ajustó con dos spots reales medidos el 17 de diciembre de 2026: su placa final, con
fondo claro y logotipo oscuro, solo bajaba a unos 58 mV, que coincide con los 61 mV del dictamen. Los márgenes
de loudness siguen siendo propios.

Los niveles se miden a media resolución con un filtro de mediana, para ignorar el rebote de uno o dos pixeles
que mete la compresión en bordes duros. Con `--sin-filtro` se mide cada pixel.

## Lo que no revisa

Lo que el acuerdo marca para revisión visual o auditiva sigue siendo de una persona: subtítulos, área segura,
lip sync, pizarra o barras, macroblocking, pixelado, flicker, seseo, popeo, hum, reverberación y compresión
excesiva. El reporte trae esa lista al final.

Esta herramienta no sustituye el dictamen del INE ni su predictamen en línea.

## Pruebas

`pruebas/generar_clips_prueba.py` genera tres clips sintéticos: uno limpio, uno con fallas plantadas en
escenas conocidas (negros en 61 mV, blancos altos, croma alta, loudness variable, saturación, fase invertida,
cuadros negros) y uno en H.264 de 31 segundos.

```bash
python3 pruebas/generar_clips_prueba.py /tmp/clips
```

```bash
python3 verificador_ine.py /tmp/clips/prueba_buena.mov /tmp/clips/prueba_mala.mov /tmp/clips/prueba_formato.mp4
```

El limpio debe salir sin fallas y los otros dos deben marcar cada falla plantada.
