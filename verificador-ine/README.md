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
| `--historial CARPETA` | guarda además una copia fechada de cada reporte en esa carpeta |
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
| Video | Nivel de negro por escena | 0 mV en las escenas con negros |
| Video | Negros por debajo de cero | nada debajo de 0 mV |
| Video | Blancos | 700 mV ±3 % (máximo 721 mV) |
| Video | Croma | ±350 mV ±5 % (máximo ±367.5 mV) |
| Video | Cuadros negros a la mitad, fades | sin black frames, corte directo |
| Audio | Loudness integrado, constante y por escena | -24 LKFS ±2 |
| Audio | Saturación, true peak | nunca 0 dBFS; recomendado -2 dBTP |
| Audio | Fase L/R, mono, agudos, silencios | fase dentro de 90°, estéreo, hasta 16 kHz como mínimo |

El reporte también trae la forma de onda (en mV) y el vectorscopio de los cuadros marcados.

## Cómo leer el resultado

- **Falla**: rompe un límite escrito en el acuerdo del INE o repite algo que el INE ya rechazó. Corrígelo.
- **Revisar**: se sale de lo que el INE ya aceptó sin llegar a lo que rechazó, o es algo que la herramienta
  no puede asegurar.
- **Pasa**: cumple el acuerdo y queda dentro de lo que el INE ya aceptó.

Cada límite dice de dónde sale: **INE** (cifra del acuerdo), **Dictamen** (criterio sin cifra oficial,
ajustado con dictámenes reales) o **Herramienta** (margen propio, que nunca marca falla).

## Calibración

El acuerdo no dice cómo mide el INE el negro "por escena" ni el loudness "constante". Esos criterios se
ajustan con material que ya tiene dictamen, medido con esta misma herramienta. Los casos están en `EVIDENCIA`,
al inicio de `verificador_ine.py`:

| Caso | Dictamen del INE | Lo que se midió |
|---|---|---|
| Spot A, 30 s | Aceptado | Placa de cierre clara: piso típico de 160 mV, nunca baja de 54 mV. Una escena toca 0 mV y su piso sube a 58 mV. Una escena de 3 s en -26.3 LKFS. Instantáneo dentro de rango el 58 % del tiempo |
| Spot B, 30 s | Aceptado | La misma placa. Short-term en -26.5 LKFS durante 2.2 s. Una escena en -26.1 LKFS |
| Spot C, 30 s | Rechazado | Sin medir: el archivo ya no existe. El dictamen dice: negro "llega a 61 mV, debe de llegar a cero mV" y loudness "variable", los dos "en distintas escenas". Se aceptó después de bajarle los negros y nivelarle el audio, con la misma placa de cierre que los spots A y B |

Las versiones 1.0 a 1.2 marcaban falla en los spots A y B, y el INE los aceptó. La regla actual es:

| Criterio | Pasa | Revisar | Falla |
|---|---|---|---|
| Negro por escena | lo más oscuro llega a 7 mV o menos, o es una escena clara sin negros (piso típico de 150 mV o más) | lo más oscuro se queda entre 7 y 60 mV en una escena que no es clara | lo más oscuro se queda en 60 mV o más: el INE rechazó 61 mV |
| Negro que sube | siempre es informativo: la escena sí toca negro | | |
| Loudness constante (short-term) | dentro de -26 a -22 LKFS, o hasta -26.5 LKFS por 2.5 s o menos | más lejos o por más tiempo | |
| Loudness por escena (2 s o más) | de -26.5 a -22 LKFS | fuera de eso | |
| Loudness integrado | de -26 a -22 LKFS | | fuera de eso (límite del acuerdo) |

"Lo más oscuro de la escena" es el piso que alcanzan al menos 3 cuadros o el 5 % de la escena. El "piso
típico" es la mediana del piso de todos sus cuadros.

El ícono del Escritorio guarda una copia de cada reporte en `~/VerificadorINE/historial`. Así, cuando llega
el dictamen de un spot, su reporte sigue ahí aunque el video ya no esté.

Para el loudness variable falta medir un spot rechazado: el dictamen no da cifras. Mientras tanto sale como
**Revisar**. Para afinar: corre la herramienta sobre un material con dictamen,
agrega sus números a `EVIDENCIA` y a `pruebas/probar_calibracion.py`, y ajusta `CRITERIOS`. El reporte guarda
por cuadro el piso y el techo con filtro y pixel por pixel, el percentil 10, el promedio y la croma, y cada
100 ms el loudness instantáneo y short-term, así que un reporte basta para probar otra forma de medir.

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

El limpio debe salir sin fallas. El malo debe marcar falla en cuadros negros, negro levantado en 61 mV, negro
bajo cero, blancos, croma, loudness integrado, saturación y fase, y revisar en loudness variable. El de H.264 debe
fallar en formato y duración.

```bash
python3 pruebas/probar_calibracion.py
```

Esta prueba no necesita video: repite con números los casos que el INE ya aceptó y revisa que la herramienta
los califique igual.
