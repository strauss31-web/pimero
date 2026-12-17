#!/usr/bin/env python3
"""Genera clips sintéticos para probar el verificador.

  prueba_buena.mov    DVCPRO HD, 30 s, niveles y loudness dentro de norma.
  prueba_mala.mov     DVCPRO HD con fallas conocidas en escenas concretas.
  prueba_formato.mp4  H.264 de 31 s: falla de formato y de duración.

Uso: python3 generar_clips_prueba.py [carpeta_de_salida]
"""

import re
import subprocess
import sys
from pathlib import Path

FPS = "30000/1001"
CUADROS_ESCENA = 150           # 6 escenas x 150 = 900 cuadros = 30.03 s
SEG_CUADRO = 1001 / 30000

FUENTES = [
    "testsrc2=size=1920x1080:rate={fps}",
    "colorchart=rate={fps},scale=1920:1080:flags=neighbor,setsar=1",
    "mandelbrot=size=1920x1080:rate={fps}",
    "testsrc=size=1920x1080:rate={fps}",
    "gradients=size=1920x1080:rate={fps}:seed=3",
    "testsrc2=size=1920x1080:rate={fps},hue=h=120:s=0.8",
]

# Cajas negra (0 mV) y blanca (700 mV) para que cada escena tenga referencias.
CAJAS = ("drawbox=x=60:y=60:w=220:h=160:color=black:t=fill,"
         "drawbox=x=1640:y=60:w=220:h=160:color=white:t=fill")


def ffmpeg(*args):
    cmd = ["ffmpeg", "-hide_banner", "-nostats", "-y", *args]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f"ffmpeg falló:\n{r.stderr[-3000:]}")
    return r.stderr


def loudness_rosa(duracion):
    """Mide el loudness del ruido rosa estéreo sin ganancia."""
    log = ffmpeg("-f", "lavfi", "-i", ruido_estereo(duracion), "-af", "ebur128", "-f", "null", "-")
    return float(re.findall(r"I:\s+(-?[\d.]+) LUFS", log)[-1])


def ruido_estereo(duracion):
    """Ruido rosa estéreo con correlación de ~0.6 entre canales, como una mezcla real."""
    fuentes = "".join(f"anoisesrc=color=pink:amplitude=0.25:sample_rate=48000:seed={s}:duration={duracion}[n{k}];"
                      for k, s in enumerate((11, 29, 47)))
    return (fuentes + "[n0][n1][n2]join=inputs=3:channel_layout=3.0,"
            "pan=stereo|c0=0.8*c0+0.6*c1|c1=0.8*c0+0.6*c2")


def generar(salida, ajustes_video, ajustes_audio, cuadros_negros_inicio=0, extra=None):
    total_cuadros = cuadros_negros_inicio + CUADROS_ESCENA * len(FUENTES)
    duracion = total_cuadros * SEG_CUADRO
    ganancia = -24.0 - loudness_rosa(duracion)

    entradas, partes = [], []
    idx = 0
    if cuadros_negros_inicio:
        entradas += ["-f", "lavfi", "-i", f"color=black:size=1920x1080:rate={FPS}"]
        partes.append(f"[{idx}:v]trim=end_frame={cuadros_negros_inicio},setpts=PTS-STARTPTS,"
                      f"format=yuv422p[v{idx}]")
        idx += 1
    for n, fuente in enumerate(FUENTES):
        entradas += ["-f", "lavfi", "-i", fuente.format(fps=FPS)]
        ajuste = ajustes_video.get(n, "")
        ajuste = ("," + ajuste) if ajuste else ""
        partes.append(f"[{idx}:v]trim=end_frame={CUADROS_ESCENA},setpts=PTS-STARTPTS,"
                      f"setsar=1,format=yuv422p,{CAJAS}{ajuste}[v{idx}]")
        idx += 1
    etiquetas = "".join(f"[v{i}]" for i in range(idx))
    partes.append(f"{etiquetas}concat=n={idx}:v=1:a=0,scale=1280:1080:flags=area,setsar=3/2,"
                  "setfield=tff,format=yuv422p[vout]")

    filtros_audio = [f"volume={ganancia:.2f}dB"] + ajustes_audio
    partes.append(ruido_estereo(duracion) + "," + ",".join(filtros_audio)
                  + f",atrim=end={duracion:.4f}[aout]")

    salida = Path(salida)
    if salida.suffix == ".mov":
        codec = ["-c:v", "dvvideo", "-flags", "+ildct+ilme", "-top", "1",
                 "-c:a", "pcm_s24le"]
    else:
        codec = ["-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p",
                 "-c:a", "aac", "-b:a", "192k"]
    ffmpeg(*entradas, "-filter_complex", ";".join(partes),
           "-map", "[vout]", "-map", "[aout]", *codec, *(extra or []), str(salida))
    print(f"listo: {salida}  ({total_cuadros} cuadros, ganancia {ganancia:+.1f} dB)")


def inicio_escena(n, negros=0):
    return (negros + n * CUADROS_ESCENA) * SEG_CUADRO


def main():
    carpeta = Path(sys.argv[1] if len(sys.argv) > 1 else ".")
    carpeta.mkdir(parents=True, exist_ok=True)

    generar(carpeta / "prueba_buena.mov", {}, [])

    # Fallas a propósito (escenas numeradas desde 1 en el reporte):
    #   esc 2: 6 cuadros negros a la mitad
    #   esc 3: negros levantados a 61 mV y audio a -31 LKFS
    #   esc 4: blancos a ~765 mV
    #   esc 5: negros a ~-25 mV, audio a -17 LKFS y un golpe saturado
    #   esc 6: croma fuera de ±367 mV y canal derecho con fase invertida
    #   inicio: 15 cuadros negros en silencio
    negros = 15
    video = {
        1: "drawbox=x=0:y=0:w=iw:h=ih:color=black:t=fill:enable='between(n,60,65)'",
        2: "lutyuv=y='35+(val-16)*200/219'",
        3: "lutyuv=y='clip(16+(val-16)*1.08,0,255)'",
        4: "lutyuv=y='clip(val-8,0,255)'",
        5: "lutyuv=u='clip(128+(val-128)*1.6,0,255)':v='clip(128+(val-128)*1.6,0,255)'",
    }
    t = lambda n: inicio_escena(n, negros)
    golpe = t(4) + 2.0
    audio = [
        f"volume=0:enable='lt(t,{t(0):.4f})'",
        f"volume=-7dB:enable='between(t,{t(2):.4f},{t(3):.4f})'",
        f"volume=7dB:enable='between(t,{t(4):.4f},{t(5):.4f})'",
        f"volume=20dB:enable='between(t,{golpe:.4f},{golpe + 0.05:.4f})'",
        f"aeval='val(0)|if(between(t,{t(5):.4f},{t(6):.4f}),-val(0),val(1))':c=same",
    ]
    generar(carpeta / "prueba_mala.mov", video, audio, cuadros_negros_inicio=negros)

    # 31 s en H.264: formato equivocado y duración de más.
    global CUADROS_ESCENA
    CUADROS_ESCENA = 155
    generar(carpeta / "prueba_formato.mp4", {}, [])


if __name__ == "__main__":
    main()
