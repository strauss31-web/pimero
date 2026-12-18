#!/usr/bin/env python3
"""Verificador de spots de TV para el INE.

Mide un archivo de video con ffmpeg y arma un reporte HTML, escena por escena,
contra las especificaciones del acuerdo INE/ACRT/23/2025: formato del archivo,
duración activa, nivel de negro, blancos, croma, loudness, picos, fase y
silencios.

Uso:
    python3 verificador_ine.py SPOT.mov
    python3 verificador_ine.py spot1.mov spot2.mov --salida reportes
    python3 verificador_ine.py SPOT.mov --json

Necesita Python 3.8 o más nuevo y ffmpeg/ffprobe instalados.
Código de salida: 0 sin fallas, 1 con alguna FALLA, 2 error.
"""

import argparse
import base64
import datetime
import html
import json
import math
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import webbrowser
from pathlib import Path

VERSION = "1.5"

# ---------------------------------------------------------------------------
# Límites del acuerdo INE/ACRT/23/2025 (materiales de televisión, págs. 26-34)
# ---------------------------------------------------------------------------
INE = {
    "acuerdo": "INE/ACRT/23/2025",
    "duracion_s": 30.0,
    "peso_max_bytes": 500_000_000,
    "bitrate_mbps": (100.0, 120.0),
    "fps": 30000 / 1001,
    "ancho": 1280,
    "alto": 1080,
    "audio_hz": 48000,
    "audio_bits": 24,
    "audio_canales": 2,
    "blanco_mv": 700.0,
    "blanco_tol": 0.03,       # 700 mV ±3 %   -> techo 721 mV
    "negro_mv": 0.0,
    "croma_mv": 350.0,
    "croma_tol": 0.05,        # ±350 mV ±5 %  -> ±367.5 mV
    "lkfs": -24.0,
    "lkfs_tol": 2.0,          # -24 LKFS ±2
}
BLANCO_MAX_MV = INE["blanco_mv"] * (1 + INE["blanco_tol"])
CROMA_MAX_MV = INE["croma_mv"] * (1 + INE["croma_tol"])
LK_MIN = INE["lkfs"] - INE["lkfs_tol"]
LK_MAX = INE["lkfs"] + INE["lkfs_tol"]

# ---------------------------------------------------------------------------
# Evidencia: material real con dictamen del INE, medido con esta herramienta.
# Los criterios que el acuerdo no cifra salen de aquí. Regla de calificación:
#   FALLA   = rompe un límite escrito en el acuerdo, o repite lo que el INE ya rechazó.
#   REVISAR = se sale de lo que el INE ya aceptó, sin llegar a lo que rechazó.
#   PASA    = cumple el acuerdo y queda dentro de lo que el INE ya aceptó.
# Cada material nuevo con dictamen (aceptado o rechazado) se agrega aquí.
# ---------------------------------------------------------------------------
EVIDENCIA = {
    "fecha": "diciembre de 2026",
    "aceptados": 2,               # spots de 30 s que el INE aceptó
    "rechazados_medidos": 0,      # del rechazado solo se tiene el texto del dictamen
    "negro_rechazado_mv": 61.0,   # dictamen: "nivel de negro llega a 61 mV, debe de llegar a cero mV"
    # Ese spot se aceptó después de bajarle los negros y nivelarle el audio (dicho por quien lo corrigió).
    # La placa de cierre era la misma en la versión rechazada y en la aceptada, así que la placa nunca fue
    # la causa: los 61 mV del dictamen son negros levantados en escenas con imagen.
    "placa_piso_tipico_mv": 160.0,  # aceptado: placa clara de 4 s, piso típico 160 mV, nunca baja de 54 mV
    "piso_sube_mv": 58.0,         # aceptado: escena que toca 0 mV y cuyo piso sube a 58 mV (23 cuadros)
    "st_min_lkfs": -26.5,         # aceptado: short-term más bajo
    "st_fuera_s": 2.2,            # aceptado: tiempo seguido fuera de -26 a -22
    "escena_min_lkfs": -26.3,     # aceptado: escena de 3 s más baja
    "momentaneo_dentro_pct": 58,  # aceptado: el instantáneo solo estuvo en rango el 58 % del tiempo
}

# ---------------------------------------------------------------------------
# Criterios de esta herramienta: márgenes de medición y los bordes de lo que
# el INE ya aceptó (ver EVIDENCIA).
# ---------------------------------------------------------------------------
CRITERIOS = {
    "negro_ok_mv": 7.0,          # piso hasta 1 % arriba de 0 mV: la escena llega a negro
    "piso_alto_mv": 21.0,        # piso arriba de 3 %: se cuenta como "negro que sube"
    "escena_clara_mv": 150.0,    # piso típico desde aquí: escena clara sin negros (placa aceptada: 160)
    "negro_falla_mv": 60.0,      # negros que se quedan aquí o más arriba: lo que el INE rechazó (61 mV)
    "subnegro_mv": -7.0,         # piso por debajo de -1 %: falla
    "cuadros_falla": 10,         # cuadros fuera de norma en una escena para FALLA
    "umbral_corte": 10.0,        # sensibilidad del detector de cortes (scdet)
    "escena_min_cuadros": 3,
    "negro_cuadro_mv": 70.0,     # cuadro negro: 90 % de los pixeles bajo 10 %
    "negro_cuadro_prom_mv": 42.0,
    "st_revisar_s": 0.3,         # tramos más cortos fuera de rango no se reportan
    "lk_aceptado_min": -26.5,    # el INE aceptó short-term y escenas hasta aquí
    "st_aceptado_s": 2.5,        # ...durante este tiempo seguido (medido: 2.2 s)
    "escena_loud_min_s": 2.0,    # escenas más cortas no se califican por loudness
    "pico_momentaneo": LK_MAX + 4.0,
    "tp_recomendado": -2.0,
    "silencio_db": -45.0,
    "silencio_info_s": 1.0,
    "silencio_subtitulo_s": 4.0,
    "agudos_rel_db": 65.0,
    "max_imagenes": 12,
}

PASA, REVISAR, FALLA, INFO = "PASA", "REVISAR", "FALLA", "INFO"
ORDEN = {FALLA: 0, REVISAR: 1, INFO: 2, PASA: 3}


class ErrorVerificador(Exception):
    pass


# ---------------------------------------------------------------------------
# Utilidades
# ---------------------------------------------------------------------------
def correr(cmd, cwd=None):
    try:
        r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
    except FileNotFoundError:
        raise ErrorVerificador(f"No encontré '{cmd[0]}'. Instala ffmpeg (incluye ffprobe).")
    if r.returncode != 0:
        raise ErrorVerificador(f"{cmd[0]} falló:\n{r.stderr[-2500:]}")
    return r


def ffmpeg(args, cwd=None):
    return correr(["ffmpeg", "-hide_banner", "-nostats", "-nostdin", "-y", *args], cwd=cwd).stderr


def fraccion(txt):
    try:
        if "/" in str(txt):
            a, b = str(txt).split("/")
            return float(a) / float(b) if float(b) else None
        return float(txt)
    except (TypeError, ValueError):
        return None


def y_mv(v, bits):
    s = 2 ** (bits - 8)
    return (v - 16 * s) / (219 * s) * 700.0


def c_mv(v, bits):
    s = 2 ** (bits - 8)
    return (v - 128 * s) / (112 * s) * 350.0


def mv_a_pct(mv):
    return mv / 7.0


def dbfs(lineal):
    return 20 * math.log10(lineal) if lineal and lineal > 0 else -math.inf


class Timecode:
    def __init__(self, fps, inicio=None):
        self.fps = fps
        self.nom = max(1, round(fps))
        self.drop = abs(fps - 29.97) < 0.01 or abs(fps - 59.94) < 0.01
        self.offset = 0
        if inicio:
            self.drop = ";" in inicio or ("." in inicio and self.drop)
            try:
                self.offset = self._a_cuadros(inicio)
            except ValueError:
                self.offset = 0

    def _a_cuadros(self, tc):
        hh, mm, ss, ff = (int(x) for x in re.split(r"[:;.,]", tc.strip()))
        total = ((hh * 3600) + mm * 60 + ss) * self.nom + ff
        if self.drop:
            dpm = 2 * (self.nom // 30)
            minutos = hh * 60 + mm
            total -= dpm * (minutos - minutos // 10)
        return total

    def __call__(self, n):
        n = int(n) + self.offset
        if self.drop:
            dpm = 2 * (self.nom // 30)
            por10 = self.nom * 600 - dpm * 9
            por1 = self.nom * 60 - dpm
            d, m = divmod(n, por10)
            n += dpm * 9 * d + (dpm * ((m - dpm) // por1) if m > dpm else 0)
        ff = n % self.nom
        s = n // self.nom
        sep = ";" if self.drop else ":"
        return f"{s // 3600:02d}:{s // 60 % 60:02d}:{s % 60:02d}{sep}{ff:02d}"


def redondo(x):
    return None if x is None else round(x, 1)


def revision(id_, grupo, nombre, estado, medido, limite, detalle="", origen="INE"):
    return {"id": id_, "grupo": grupo, "nombre": nombre, "estado": estado,
            "medido": medido, "limite": limite, "detalle": detalle, "origen": origen}


def peor(estados):
    estados = [e for e in estados if e]
    return min(estados, key=lambda e: ORDEN[e]) if estados else PASA


# ---------------------------------------------------------------------------
# 1. Formato del archivo
# ---------------------------------------------------------------------------
def leer_formato(ruta):
    r = correr(["ffprobe", "-v", "error", "-print_format", "json",
                "-show_format", "-show_streams", str(ruta)])
    info = json.loads(r.stdout)
    video = [s for s in info.get("streams", []) if s.get("codec_type") == "video"
             and not s.get("disposition", {}).get("attached_pic")]
    audio = [s for s in info.get("streams", []) if s.get("codec_type") == "audio"]
    if not video:
        raise ErrorVerificador("El archivo no tiene pista de video.")
    campo = {}
    try:
        r = correr(["ffprobe", "-v", "error", "-select_streams", "v:0", "-read_intervals", "%+#1",
                    "-show_entries", "frame=interlaced_frame,top_field_first",
                    "-print_format", "json", str(ruta)])
        cuadros = json.loads(r.stdout).get("frames", [])
        campo = cuadros[0] if cuadros else {}
    except ErrorVerificador:
        pass
    return info, video[0], audio, campo


def revisar_formato(ruta, info, v, audios, campo):
    out = []
    fmt = info.get("format", {})
    tags = {k.lower(): val for k, val in fmt.get("tags", {}).items()}

    codec = v.get("codec_name", "?")
    tag = v.get("codec_tag_string", "")
    ok = codec == "dvvideo" and v.get("width") == 1280 and v.get("height") == 1080
    out.append(revision("codec", "Archivo", "Códec de video", PASA if ok else FALLA,
                        f"{codec} ({tag})" if tag else codec, "DVCPRO HD 1080i60 (dvh6)",
                        "" if ok else "El INE solo acepta DVCPRO HD; cualquier otro códec se rechaza."))

    es_mov = "mov" in fmt.get("format_name", "") and ruta.suffix.lower() == ".mov" \
        and tags.get("major_brand", "qt  ").strip() in ("qt", "")
    out.append(revision("wrapper", "Archivo", "Contenedor", PASA if es_mov else FALLA,
                        f"{ruta.suffix.lower() or '?'} ({fmt.get('format_long_name', '?')})",
                        "QuickTime .mov self-contained"))

    fps = fraccion(v.get("r_frame_rate")) or fraccion(v.get("avg_frame_rate")) or 0
    out.append(revision("fps", "Archivo", "Frame rate", PASA if abs(fps - INE["fps"]) < 0.005 else FALLA,
                        f"{fps:.3f} fps", "29.97 fps"))

    w, h = v.get("width"), v.get("height")
    out.append(revision("resolucion", "Archivo", "Resolución",
                        PASA if (w, h) == (INE["ancho"], INE["alto"]) else FALLA,
                        f"{w}x{h}", "1280x1080 nativo"))

    orden = v.get("field_order", "unknown")
    entrelazado = campo.get("interlaced_frame") == 1 or orden in ("tt", "tb", "bb", "bt")
    superior = campo.get("top_field_first") == 1 if "top_field_first" in campo else orden in ("tt", "tb")
    if not entrelazado:
        est, med = FALLA, "progresivo"
    elif superior:
        est, med = PASA, f"entrelazado, campo superior primero ({orden})"
    else:
        est, med = FALLA, f"entrelazado, campo inferior primero ({orden})"
    out.append(revision("escaneo", "Archivo", "Escaneo y campo dominante", est, med,
                        "Entrelazado, superior primario"))

    br = fraccion(v.get("bit_rate"))
    if not br and fraccion(fmt.get("duration")):
        br = int(fmt.get("size", 0)) * 8 / fraccion(fmt["duration"])
    lo, hi = INE["bitrate_mbps"]
    mbps = (br or 0) / 1e6
    out.append(revision("bitrate", "Archivo", "Bit rate de video", PASA if lo <= mbps <= hi else FALLA,
                        f"{mbps:.1f} Mbps", "100-120 Mbps"))

    pix = v.get("pix_fmt", "?")
    sub_ok = any(pix.startswith(p) for p in ("yuv422p", "yuv420p", "yuvj422p", "yuvj420p"))
    out.append(revision("croma_muestreo", "Archivo", "Muestreo de color", PASA if sub_ok else FALLA,
                        pix, "4:2:0 o 4:2:2"))

    dar = v.get("display_aspect_ratio")
    dar_v = fraccion(dar.replace(":", "/")) if dar and dar != "0:1" else None
    if not dar_v and w and h:
        sar = fraccion((v.get("sample_aspect_ratio") or "1:1").replace(":", "/")) or 1
        dar_v = w * sar / h
    out.append(revision("aspecto", "Archivo", "Relación de aspecto",
                        PASA if dar_v and abs(dar_v - 16 / 9) < 0.02 else FALLA,
                        dar or (f"{dar_v:.3f}" if dar_v else "?"), "16:9"))

    rango = v.get("color_range", "")
    if rango == "pc" or pix.startswith("yuvj"):
        out.append(revision("rango", "Archivo", "Rango de color", REVISAR, "completo (full range)",
                            "rango de video (16-235)",
                            "Las mediciones convierten a rango de video. Exporta en rango de video.",
                            "Herramienta"))

    if not audios:
        out.append(revision("audio_codec", "Archivo", "Audio", FALLA, "sin pista de audio",
                            "PCM 48 kHz 24 bits estéreo"))
    else:
        a = audios[0]
        pcm = a.get("codec_name", "").startswith("pcm_")
        out.append(revision("audio_codec", "Archivo", "Códec de audio", PASA if pcm else FALLA,
                            a.get("codec_name", "?"), "PCM"))
        hz = int(a.get("sample_rate", 0) or 0)
        bits = int(a.get("bits_per_raw_sample") or a.get("bits_per_sample") or 0)
        ok = hz == INE["audio_hz"] and bits == INE["audio_bits"]
        out.append(revision("audio_muestreo", "Archivo", "Muestreo de audio", PASA if ok else FALLA,
                            f"{hz / 1000:g} kHz, {bits or '?'} bits", "48 kHz, 24 bits"))
        ch = int(a.get("channels", 0))
        ok = ch == 2 and len(audios) == 1
        med = f"{len(audios)} pista(s); la primera con {ch} canal(es)"
        out.append(revision("audio_canales", "Archivo", "Canales de audio", PASA if ok else FALLA, med,
                            "1 capa estéreo (L-R)",
                            "" if ok else "Debe ser una sola pista con izquierdo y derecho."))

    peso = int(fmt.get("size", 0) or 0)
    out.append(revision("peso", "Archivo", "Peso del archivo",
                        PASA if peso <= INE["peso_max_bytes"] else FALLA,
                        f"{peso / 1e6:.1f} MB", "máximo 500 MB"))
    return out


# ---------------------------------------------------------------------------
# 2. Video: niveles por cuadro y cortes de escena
# ---------------------------------------------------------------------------
def leer_metadata(ruta):
    cuadros, actual = [], None
    with open(ruta, encoding="utf-8", errors="replace") as f:
        for linea in f:
            linea = linea.strip()
            if linea.startswith("frame:"):
                m = re.search(r"pts_time:(\S+)", linea)
                actual = {"t": float(m.group(1)) if m and m.group(1) not in ("NOPTS", "nan") else None}
                cuadros.append(actual)
            elif "=" in linea and actual is not None:
                k, val = linea.split("=", 1)
                try:
                    actual[k.rsplit(".", 1)[-1] if "signalstats" in k or "scd" in k else k] = float(val)
                except ValueError:
                    pass
    return cuadros


def filtro_entrada(v):
    """Lleva cualquier entrada a YUV en rango de video. Regresa (filtros, bits)."""
    pix = v.get("pix_fmt", "")
    alta = any(x in pix for x in ("10", "12", "14", "16", "48", "64"))
    bits = 10 if alta else 8
    destino = "yuv444p10le" if alta else "yuv444p"
    if pix.startswith(("rgb", "bgr", "gbr", "argb", "abgr", "rgba", "bgra", "0rgb", "pal", "gray", "x2rgb")):
        return f"scale=out_color_matrix=bt709:out_range=tv,format={destino},", bits
    if pix.startswith("yuvj") or v.get("color_range") == "pc":
        return f"scale=in_range=pc:out_range=tv,format={destino},", bits
    if pix.startswith("yuva") or not alta and not pix.startswith(("yuv420p", "yuv422p", "yuv444p", "yuv411p")):
        return f"format={destino},", bits
    if alta:
        return "format=yuv422p10le,", 10
    return "", 8


def analizar_video(ruta, v, tmp, sin_filtro):
    entrada, bits = filtro_entrada(v)
    # Primero se mide pixel por pixel (crudo.txt, para calibrar contra el INE) y luego con el filtro
    # que ignora detalles de uno o dos pixeles (video.txt, con lo que se califica).
    pre = "" if sin_filtro else ("signalstats,metadata=mode=print:file=crudo.txt,"
                                 "scale=iw/2:ih/2:flags=area,median=radius=1,")
    vf = f"{entrada}{pre}signalstats,scdet=threshold=100,metadata=mode=print:file=video.txt"
    ffmpeg(["-i", str(ruta.resolve()), "-map", "0:v:0", "-vf", vf, "-f", "null", "-"], cwd=tmp)
    cuadros = leer_metadata(tmp / "video.txt")
    if not cuadros:
        raise ErrorVerificador("No pude leer ningún cuadro del video.")
    crudos = cuadros if sin_filtro else leer_metadata(tmp / "crudo.txt")
    if len(crudos) != len(cuadros):
        crudos = [None] * len(cuadros)
    for c, cr in zip(cuadros, crudos):
        c["crudo_min"] = y_mv(cr["YMIN"], bits) if cr and "YMIN" in cr else None
        c["crudo_max"] = y_mv(cr["YMAX"], bits) if cr and "YMAX" in cr else None
        c["p10"] = y_mv(c["YLOW"], bits) if "YLOW" in c else None
        # Ojo: YBITDEPTH de signalstats es la profundidad "usada" por el cuadro, no la del formato.
        c["piso"] = y_mv(c["YMIN"], bits)
        c["techo"] = y_mv(c["YMAX"], bits)
        c["p90"] = y_mv(c["YHIGH"], bits)
        c["prom"] = y_mv(c["YAVG"], bits)
        c["croma"] = max(abs(c_mv(c[k], bits)) for k in ("UMIN", "UMAX", "VMIN", "VMAX"))
        c["negro"] = c["p90"] <= CRITERIOS["negro_cuadro_mv"] and c["prom"] <= CRITERIOS["negro_cuadro_prom_mv"]
    return cuadros


def armar_escenas(cuadros):
    escenas = []
    minimo = CRITERIOS["escena_min_cuadros"]
    for i, c in enumerate(cuadros):
        cambia_negro = i > 0 and c["negro"] != cuadros[i - 1]["negro"]
        # Un corte justo después de otro suele ser el mismo corte (el detector lo ve dos veces).
        por_imagen = i > 0 and c.get("score", 0) >= CRITERIOS["umbral_corte"] \
            and i - escenas[-1]["ini"] >= minimo
        if i == 0 or cambia_negro or por_imagen:
            escenas.append({"ini": i, "fin": i, "negro": c["negro"]})
        else:
            escenas[-1]["fin"] = i
    # Junta escenas muy cortas con la anterior del mismo tipo.
    juntas = []
    for e in escenas:
        largo = e["fin"] - e["ini"] + 1
        if juntas and largo < CRITERIOS["escena_min_cuadros"] and juntas[-1]["negro"] == e["negro"]:
            juntas[-1]["fin"] = e["fin"]
        else:
            juntas.append(e)
    return juntas


def calificar_escena(e, cuadros):
    sel = cuadros[e["ini"]:e["fin"] + 1]
    pisos = [c["piso"] for c in sel]
    techos = [c["techo"] for c in sel]
    cromas = [c["croma"] for c in sel]
    n_lim = CRITERIOS["cuadros_falla"]

    def estado(cuenta):
        return FALLA if cuenta >= min(n_lim, len(sel)) and cuenta else (REVISAR if cuenta else PASA)

    # "Lo más oscuro" de la escena es el piso que alcanzan al menos 3 cuadros o el 5 % de la escena,
    # para que un cuadro suelto (por ejemplo, uno mezclado con la toma vecina) no decida solo.
    orden = sorted(pisos)
    k = max(3, int(round(0.05 * len(orden))))
    altos = sum(p > CRITERIOS["piso_alto_mv"] for p in pisos)
    e["negro_min"] = orden[min(len(orden), k) - 1]
    e["negro_llega"] = max(pisos)
    e["negro_tipico"] = statistics.median(pisos)
    e["negro_cuadros"] = altos
    if e["negro_min"] <= CRITERIOS["negro_ok_mv"]:
        e["clase_negro"], e["est_negro"] = "llega", PASA
    elif e["negro_tipico"] >= CRITERIOS["escena_clara_mv"]:
        # Escena clara sin negros, como la placa de cierre que el INE aceptó.
        e["clase_negro"], e["est_negro"] = "clara", PASA
    else:
        # Negros que no bajan. Desde el valor que el INE rechazó (61 mV) es falla; entre el margen y
        # ese valor no hay ningún dictamen, así que se marca para revisar.
        rechazado = e["negro_min"] >= CRITERIOS["negro_falla_mv"] and len(sel) >= n_lim
        e["clase_negro"], e["est_negro"] = "levantado", FALLA if rechazado else REVISAR
    cerca = min(range(len(pisos)), key=lambda i: abs(pisos[i] - e["negro_min"]))
    e["cuadro_negro"] = e["ini"] + cerca
    # La escena sí toca negro, pero el piso se queda arriba un rato: el INE ya aceptó una así.
    sube = e["clase_negro"] == "llega" and altos >= min(n_lim, len(sel)) and altos > 0
    e["est_piso"] = INFO if sube else PASA
    e["cuadro_piso"] = e["ini"] + pisos.index(max(pisos))

    bajos = sum(p < CRITERIOS["subnegro_mv"] for p in pisos)
    e["sub_min"] = min(pisos)
    e["sub_cuadros"] = bajos
    e["est_sub"] = estado(bajos)
    e["cuadro_sub"] = e["ini"] + pisos.index(min(pisos))

    claros = sum(t > BLANCO_MAX_MV for t in techos)
    e["blanco_max"] = max(techos)
    e["blanco_cuadros"] = claros
    e["est_blanco"] = estado(claros)
    e["cuadro_blanco"] = e["ini"] + techos.index(max(techos))

    sat = sum(c > CROMA_MAX_MV for c in cromas)
    e["croma_max"] = max(cromas)
    e["croma_cuadros"] = sat
    e["est_croma"] = estado(sat)
    e["cuadro_croma"] = e["ini"] + cromas.index(max(cromas))


def revisiones_negro(reales, tc):
    """Las dos revisiones de nivel de negro, a partir de escenas ya calificadas."""
    ev = EVIDENCIA
    levantadas = [e for e in reales if e["clase_negro"] == "levantado"]
    claras = [e for e in reales if e["clase_negro"] == "clara"]
    textos = [f"escena {e['n']} ({tc(e['ini'])}): lo más oscuro queda en {e['negro_min']:.0f} mV"
              + (f", igual o más alto que el negro que el INE rechazó ({ev['negro_rechazado_mv']:.0f} mV)"
                 if e["est_negro"] == FALLA else "")
              for e in levantadas]
    textos += [f"escena {e['n']} ({tc(e['ini'])}): escena clara sin negros (piso típico "
               f"{e['negro_tipico']:.0f} mV), como la placa que el INE ya aceptó" for e in claras]
    if levantadas:
        peor_negro = max(levantadas, key=lambda e: e["negro_min"])
        medido = f"{len(levantadas)} escena(s) no llegan a negro (peor: {peor_negro['negro_min']:.0f} mV)"
    elif claras:
        medido = "sin negros levantados"
    else:
        medido = "todas llegan a negro"
    explicacion = (f"El INE rechazó un spot cuyo negro se quedaba en {ev['negro_rechazado_mv']:.0f} mV y lo aceptó "
                   "cuando se le bajaron los negros a 0 mV. Entre "
                   f"{CRITERIOS['negro_ok_mv']:.0f} y {ev['negro_rechazado_mv']:.0f} mV no hay dictámenes: "
                   "baja a 0 mV las sombras de esas escenas para no arriesgar.")
    salida = [revision(
        "negro", "Video", "Nivel de negro por escena", peor(e["est_negro"] for e in reales), medido,
        "0 mV en las escenas con negros",
        ("; ".join(textos) + "." + (" " + explicacion if levantadas else "")) if textos else "", "Dictamen")]

    suben = [e for e in reales if e["est_piso"] != PASA]
    salida.append(revision(
        "piso", "Video", "Negro que sube dentro de una escena", INFO if suben else PASA,
        f"{len(suben)} escena(s)" if suben else "ninguna escena", "Informativo",
        ("; ".join(f"escena {e['n']} ({tc(e['ini'])}): sube hasta {e['negro_llega']:.0f} mV "
                   f"({e['negro_cuadros']} cuadros arriba de {CRITERIOS['piso_alto_mv']:.0f} mV)" for e in suben)
         + f". Estas escenas sí llegan a negro. El INE aceptó una que subía a {ev['piso_sube_mv']:.0f} mV."
         if suben else ""),
        "Dictamen"))
    return salida


# ---------------------------------------------------------------------------
# 3. Audio: loudness, picos, fase, canales, espectro, silencios
# ---------------------------------------------------------------------------
def leer_bloque_resumen(log, titulo, clave):
    m = re.search(titulo + r":\s*\n\s*" + clave + r":\s*(-?[\d.]+|-inf)", log)
    return float(m.group(1)) if m and m.group(1) != "-inf" else None


def leer_astats(log):
    canales, actual = {}, None
    for linea in log.splitlines():
        m = re.search(r"\] Channel: (\d+)", linea)
        if m:
            actual = int(m.group(1))
            canales[actual] = {}
            continue
        if re.search(r"\] Overall", linea):
            actual = "total"
            canales[actual] = {}
            continue
        m = re.search(r"\] (Peak level dB|RMS level dB): (-?[\d.]+|-inf)", linea)
        if m and actual is not None:
            canales[actual][m.group(1)] = -math.inf if m.group(2) == "-inf" else float(m.group(2))
    return canales


def integrar(momentaneos):
    """Loudness integrado BS.1770 a partir de bloques de 400 ms (con compuertas)."""
    bloques = [m for m in momentaneos if m is not None and m > -70]
    if not bloques:
        return None

    def media(vals):
        return -0.691 + 10 * math.log10(sum(10 ** ((x + 0.691) / 10) for x in vals) / len(vals))

    relativo = media(bloques) - 10
    bloques = [m for m in bloques if m > relativo]
    return media(bloques) if bloques else None


def analizar_audio(ruta, tmp):
    ffmpeg(["-i", str(ruta.resolve()), "-map", "0:a:0", "-c:a", "pcm_f32le", "audio.wav"], cwd=tmp)
    log = ffmpeg(["-i", "audio.wav", "-af",
                  "ebur128=metadata=1:peak=true+sample,aphasemeter=video=0,"
                  "ametadata=mode=print:file=loud.txt", "-f", "null", "-"], cwd=tmp)
    bloques = []
    for c in leer_metadata(tmp / "loud.txt"):
        m, s = c.get("lavfi.r128.M"), c.get("lavfi.r128.S")
        bloques.append({
            "t": c["t"], "fin": c["t"] + 0.1,
            "M": m if m is not None and m > -70 else None,
            "S": s if s is not None and s > -70 else None,
            "fase": c.get("lavfi.aphasemeter.phase"),
            "pico": c.get("lavfi.r128.sample_peak"),
            "tp": c.get("lavfi.r128.true_peak"),
        })
    a = {
        "bloques": bloques,
        "I_archivo": leer_bloque_resumen(log, "Integrated loudness", "I"),
        "LRA": leer_bloque_resumen(log, "Loudness range", "LRA"),
        "pico_muestra": leer_bloque_resumen(log, "Sample peak", "Peak"),
        "pico_real": leer_bloque_resumen(log, "True peak", "Peak"),
    }
    a["canales"] = leer_astats(ffmpeg(["-i", "audio.wav", "-af",
                                       "astats=measure_perchannel=RMS_level+Peak_level:"
                                       "measure_overall=RMS_level+Peak_level", "-f", "null", "-"], cwd=tmp))
    n_canales = len([k for k in a["canales"] if k != "total"])
    if n_canales >= 2:
        a["diferencia"] = leer_astats(ffmpeg(["-i", "audio.wav", "-af",
                                              "pan=mono|c0=0.5*c0-0.5*c1,astats=measure_perchannel=none:"
                                              "measure_overall=RMS_level+Peak_level",
                                              "-f", "null", "-"], cwd=tmp)).get("total", {})
    a["agudos"] = leer_astats(ffmpeg(["-i", "audio.wav", "-af",
                                      "highpass=f=16000:poles=2,highpass=f=16000:poles=2,"
                                      "highpass=f=16000:poles=2,astats=measure_perchannel=none:"
                                      "measure_overall=RMS_level+Peak_level",
                                      "-f", "null", "-"], cwd=tmp)).get("total", {})
    log = ffmpeg(["-i", "audio.wav", "-af",
                  f"silencedetect=n={CRITERIOS['silencio_db']}dB:d={CRITERIOS['silencio_info_s']}",
                  "-f", "null", "-"], cwd=tmp)
    silencios, ini = [], None
    for linea in log.splitlines():
        m = re.search(r"silence_start: (-?[\d.]+)", linea)
        if m:
            ini = float(m.group(1))
        m = re.search(r"silence_end: (-?[\d.]+)", linea)
        if m and ini is not None:
            silencios.append((ini, float(m.group(1))))
            ini = None
    if ini is not None:
        silencios.append((ini, bloques[-1]["fin"] if bloques else ini))
    a["silencios"] = silencios
    return a


def bloques_en(bloques, t0, t1):
    return [b for b in bloques if b["fin"] - 0.4 >= t0 - 1e-6 and b["fin"] <= t1 + 1e-6]


def tramos(bloques, condicion):
    """Tramos seguidos de bloques que cumplen la condición: [(ini, fin, bloques)]."""
    out, actual = [], []
    for b in bloques:
        if condicion(b):
            actual.append(b)
        elif actual:
            out.append(actual)
            actual = []
    if actual:
        out.append(actual)
    return [(t[0]["fin"] - 0.1, t[-1]["fin"], t) for t in out]


# ---------------------------------------------------------------------------
# 4. Imágenes: miniaturas por escena y monitores de las escenas con falla
# ---------------------------------------------------------------------------
def extraer_cuadros(ruta, v, indices, tmp, prefijo, cadena):
    if not indices:
        return {}
    unicos = sorted(set(indices))
    expr = "+".join(f"eq(n\\,{i})" for i in unicos)
    patron = f"{prefijo}_%03d.jpg"
    filtro = f"{filtro_entrada(v)[0]}select='{expr}',{cadena}"
    cmd = ["-i", str(ruta.resolve()), "-filter_complex", f"[0:v:0]{filtro}[o]", "-map", "[o]", "-q:v", "4"]
    try:
        ffmpeg(cmd + ["-fps_mode", "passthrough", patron], cwd=tmp)
    except ErrorVerificador:
        ffmpeg(cmd + ["-vsync", "0", patron], cwd=tmp)
    out = {}
    for k, i in enumerate(unicos, start=1):
        f = tmp / (patron % k)
        if f.exists():
            out[i] = "data:image/jpeg;base64," + base64.b64encode(f.read_bytes()).decode("ascii")
    return out


def cadena_miniatura(ancho, alto):
    return f"scale={ancho}:{alto}:flags=area,setsar=1,format=yuvj420p"


def cadena_monitores(ancho, alto):
    return (f"format=yuv422p,split=3[a][b][c];"
            f"[a]scale={ancho}:{alto}:flags=area,setsar=1,format=yuv444p[img];"
            f"[b]format=yuv444p,vectorscope=mode=color3:graticule=color:flags=name:envelope=instant:"
            f"bgopacity=1,scale={alto}:{alto},setsar=1,format=yuv444p[vs];"
            f"[c]scale={ancho + alto}:540:flags=area,waveform=scale=millivolts:graticule=green:"
            f"flags=numbers+dots:intensity=0.15:display=overlay:components=1,"
            f"scale={ancho + alto}:300,setsar=1,format=yuv444p[wf];"
            f"[img][vs]hstack=2[arriba];[arriba][wf]vstack=2,format=yuvj444p")


# ---------------------------------------------------------------------------
# 5. Revisión completa de un archivo
# ---------------------------------------------------------------------------
def verificar(ruta, sin_filtro=False, con_imagenes=True):
    ruta = Path(ruta)
    if not ruta.exists():
        raise ErrorVerificador(f"No existe el archivo: {ruta}")
    info, v, audios, campo = leer_formato(ruta)
    revisiones = revisar_formato(ruta, info, v, audios, campo)

    fps = fraccion(v.get("r_frame_rate")) or fraccion(v.get("avg_frame_rate")) or INE["fps"]
    tags = {k.lower(): val for k, val in info.get("format", {}).get("tags", {}).items()}
    tc_ini = v.get("tags", {}).get("timecode") or tags.get("timecode")
    if not tc_ini:
        for s in info.get("streams", []):
            tc_ini = tc_ini or s.get("tags", {}).get("timecode")
    tc = Timecode(fps, tc_ini)

    tmp = Path(tempfile.mkdtemp(prefix="verificador_ine_"))
    try:
        cuadros = analizar_video(ruta, v, tmp, sin_filtro)
        escenas = armar_escenas(cuadros)
        activos = [i for i, c in enumerate(cuadros) if not c["negro"]]
        if not activos:
            raise ErrorVerificador("Todo el video es negro.")
        a_ini, a_fin = activos[0], activos[-1]
        t0, t1 = a_ini / fps, (a_fin + 1) / fps

        # ---- duración y negros
        n_act = a_fin - a_ini + 1
        dur = n_act / fps
        ok = abs(dur - INE["duracion_s"]) <= 1 / fps + 1e-6
        revisiones.append(revision("duracion", "Duración", "Duración activa", PASA if ok else FALLA,
                                   f"{dur:.3f} s ({n_act} cuadros)", "30 segundos exactos",
                                   f"Del primer cuadro con imagen ({tc(a_ini)}) al último ({tc(a_fin)})."
                                   " Los negros de inicio y fin no cuentan."))
        cola = []
        if a_ini > 0:
            cola.append(f"{a_ini} cuadros al inicio")
        if a_fin < len(cuadros) - 1:
            cola.append(f"{len(cuadros) - 1 - a_fin} cuadros al final")
        revisiones.append(revision("negros_orilla", "Duración", "Negros al inicio o al final",
                                   REVISAR if cola else PASA,
                                   ", ".join(cola) if cola else "ninguno",
                                   "Sin pizarra, barras, conteos ni negros",
                                   "No cuentan para la duración, pero el INE pide el archivo sin negros."
                                   if cola else ""))
        medio = [e for e in escenas if e["negro"] and a_ini < e["ini"] and e["fin"] < a_fin]
        revisiones.append(revision("black_frames", "Video", "Cuadros negros a la mitad",
                                   FALLA if medio else PASA,
                                   ", ".join(f"{tc(e['ini'])} ({e['fin'] - e['ini'] + 1} cuadros)"
                                             for e in medio) or "ninguno",
                                   "Sin black frames durante el promocional",
                                   "Si es una toma muy oscura a propósito, súbele el nivel: el INE la marca"
                                   " como cuadro negro." if medio else ""))

        # ---- fade in / fade out (aviso)
        prom = [max(c["prom"], 0.0) for c in cuadros]
        avisos = []
        if a_fin - a_ini > 40:
            ini, ref = prom[a_ini], prom[a_ini + 15]
            if ref > 70 and ini < 0.4 * ref and all(prom[a_ini + k] <= prom[a_ini + k + 1] + 3 for k in range(8)):
                avisos.append(f"posible fade in en {tc(a_ini)}")
            fin, ref = prom[a_fin], prom[a_fin - 15]
            if ref > 70 and fin < 0.4 * ref and all(prom[a_fin - k] <= prom[a_fin - k - 1] + 3 for k in range(8)):
                avisos.append(f"posible fade out en {tc(a_fin)}")
        revisiones.append(revision("fades", "Video", "Corte directo (sin fades)",
                                   REVISAR if avisos else PASA, "; ".join(avisos) or "no se detectan",
                                   "Inicio y final en corte directo",
                                   "Revísalo a ojo: la herramienta solo ve que la imagen sube o baja"
                                   " desde negro." if avisos else "", "Herramienta"))

        # ---- niveles por escena
        reales = [e for e in escenas if not e["negro"]]
        for n, e in enumerate(reales, start=1):
            e["n"] = n
            calificar_escena(e, cuadros)

        def resumen(clave_est, texto):
            malas = [e for e in reales if e[clave_est] != PASA]
            return peor(e[clave_est] for e in reales), "; ".join(
                f"escena {e['n']} ({tc(e['ini'])}): {texto(e)}" for e in malas)

        revisiones.extend(revisiones_negro(reales, tc))

        est, det = resumen("est_sub", lambda e: f"baja a {e['sub_min']:.0f} mV")
        peor_sub = min(reales, key=lambda e: e["sub_min"])
        revisiones.append(revision(
            "subnegro", "Video", "Negros por debajo de 0 mV", est,
            f"lo más bajo: {peor_sub['sub_min']:.0f} mV", "nada debajo de 0 mV",
            (det + ". " if det else "") + f"Tolerancia de la herramienta: {CRITERIOS['subnegro_mv']:.0f} mV.",
            "INE"))

        est, det = resumen("est_blanco", lambda e: f"sube a {e['blanco_max']:.0f} mV")
        peor_bl = max(reales, key=lambda e: e["blanco_max"])
        revisiones.append(revision(
            "blanco", "Video", "Amplitud de video (blancos)", est,
            f"pico: {peor_bl['blanco_max']:.0f} mV ({mv_a_pct(peor_bl['blanco_max']):.1f} %)",
            f"700 mV ±3 % (máximo {BLANCO_MAX_MV:.0f} mV)", det))

        est, det = resumen("est_croma", lambda e: f"llega a ±{e['croma_max']:.0f} mV")
        peor_cr = max(reales, key=lambda e: e["croma_max"])
        revisiones.append(revision(
            "croma", "Video", "Nivel de croma", est, f"máximo: ±{peor_cr['croma_max']:.0f} mV",
            f"±350 mV ±5 % (máximo ±{CROMA_MAX_MV:.1f} mV)", det))

        # ---- audio
        audio = None
        if audios:
            audio = analizar_audio(ruta, tmp)
            revisiones += revisar_audio(audio, reales, t0, t1, fps, tc)

        # ---- imágenes
        miniaturas, monitores = {}, {}
        if con_imagenes:
            dar = 16 / 9
            alto = 108
            ancho = int(round(alto * dar / 2)) * 2
            miniaturas = extraer_cuadros(ruta, v, [(e["ini"] + e["fin"]) // 2 for e in reales],
                                         tmp, "mini", cadena_miniatura(ancho, alto))
            pedidos = []
            for e in reales:
                for clave, cuadro, texto in (
                        ("est_negro", "cuadro_negro", f"lo más oscuro queda en {e['negro_min']:.0f} mV"),
                        ("est_piso", "cuadro_piso", f"el negro sube a {e['negro_llega']:.0f} mV"),
                        ("est_sub", "cuadro_sub", f"negro en {e['sub_min']:.0f} mV"),
                        ("est_blanco", "cuadro_blanco", f"blanco en {e['blanco_max']:.0f} mV"),
                        ("est_croma", "cuadro_croma", f"croma en ±{e['croma_max']:.0f} mV")):
                    if e[clave] in (FALLA, REVISAR):
                        pedidos.append((e[cuadro], f"Escena {e['n']}, {tc(e[cuadro])}: {texto}"))
            pedidos = pedidos[:CRITERIOS["max_imagenes"]]
            imgs = extraer_cuadros(ruta, v, [p[0] for p in pedidos], tmp, "monitor",
                                   cadena_monitores(640, 360))
            for cuadro, texto in pedidos:
                if cuadro in imgs:
                    monitores.setdefault(cuadro, {"img": imgs[cuadro], "textos": []})["textos"].append(texto)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    estados = [r["estado"] for r in revisiones]
    if FALLA in estados:
        veredicto = FALLA
    elif REVISAR in estados:
        veredicto = REVISAR
    else:
        veredicto = PASA
    return {
        "archivo": ruta.name, "ruta": str(ruta.resolve()), "fecha": datetime.datetime.now().isoformat(timespec="seconds"),
        "version": VERSION, "acuerdo": INE["acuerdo"], "veredicto": veredicto, "filtro": not sin_filtro,
        "fps": fps, "tc_inicio": tc(0), "activo": [a_ini, a_fin], "revisiones": revisiones,
        "escenas": [resumen_escena(e, tc, fps) for e in reales],
        "negros": [{"ini": e["ini"], "fin": e["fin"], "tc": tc(e["ini"])} for e in escenas if e["negro"]],
        # Por cuadro: segundo, piso y techo (con filtro), timecode, cuadro negro y, para calibrar contra
        # dictámenes del INE, piso y techo pixel por pixel, percentil 10, promedio y croma.
        "serie_video": [[round(i / fps, 3), round(c["piso"], 1), round(c["techo"], 1), tc(i), int(c["negro"]),
                         redondo(c["crudo_min"]), redondo(c["crudo_max"]), redondo(c["p10"]),
                         redondo(c["prom"]), redondo(c["croma"])]
                        for i, c in enumerate(cuadros)],
        "evidencia": EVIDENCIA,
        "serie_audio": [[round(b["fin"], 2), None if b["M"] is None else round(b["M"], 1),
                         None if b["S"] is None else round(b["S"], 1)] for b in (audio or {}).get("bloques", [])],
        "audio": None if not audio else {k: audio[k] for k in ("I_archivo", "LRA", "pico_muestra", "pico_real")},
        "miniaturas": {str(k): val for k, val in miniaturas.items()},
        "monitores": [{"cuadro": k, **val} for k, val in sorted(monitores.items())],
    }


def resumen_escena(e, tc, fps):
    return {
        "n": e["n"], "ini": e["ini"], "fin": e["fin"], "tc_ini": tc(e["ini"]), "tc_fin": tc(e["fin"]),
        "t_ini": e["ini"] / fps, "t_fin": (e["fin"] + 1) / fps, "dur": (e["fin"] - e["ini"] + 1) / fps,
        "negro": round(e["negro_llega"], 1), "est_negro": e["est_negro"],
        "negro_min": round(e["negro_min"], 1), "est_piso": e["est_piso"],
        "negro_tipico": round(e["negro_tipico"], 1), "clase_negro": e["clase_negro"],
        "sub": round(e["sub_min"], 1), "est_sub": e["est_sub"],
        "blanco": round(e["blanco_max"], 1), "est_blanco": e["est_blanco"],
        "croma": round(e["croma_max"], 1), "est_croma": e["est_croma"],
        "loud": None if e.get("loud") is None else round(e["loud"], 1), "est_loud": e.get("est_loud", INFO),
        "fase": None if e.get("fase") is None else round(e["fase"], 2),
        "estado": peor(x for x in (e["est_negro"], e["est_piso"], e["est_sub"], e["est_blanco"], e["est_croma"],
                                   e.get("est_loud")) if x != INFO),
        "mini": (e["ini"] + e["fin"]) // 2,
    }


def revisiones_loudness(bloques, escenas, t0, t1, fps, tc, i_archivo=None):
    """Las cuatro revisiones de loudness. Anota en cada escena su loudness y su estado."""
    out = []
    ev = EVIDENCIA
    activos = bloques_en(bloques, t0, t1)
    seg = lambda t: tc(int(round(t * fps)))
    acept = CRITERIOS["lk_aceptado_min"]
    oficial = lambda x: x is not None and LK_MIN <= x <= LK_MAX
    aceptado = lambda x: x is not None and acept <= x <= LK_MAX   # hacia arriba no hay nada aceptado fuera

    I = integrar([b["M"] for b in activos])
    out.append(revision("loud_integrado", "Audio", "Loudness integrado", PASA if oficial(I) else FALLA,
                        f"{I:.1f} LKFS" if I is not None else "sin señal",
                        "-24 LKFS ±2 (de -26 a -22)",
                        f"Archivo completo según ffmpeg: {i_archivo:.1f} LKFS." if i_archivo is not None else ""))

    # short-term con la ventana de 3 s completa
    st = [b for b in activos if b["fin"] >= t0 + 3.0 - 1e-6]
    fuera = tramos(st, lambda b: not oficial(b["S"]))
    malos = [t for t in fuera if t[1] - t[0] >= CRITERIOS["st_revisar_s"]]
    inicio = integrar([b["M"] for b in bloques_en(bloques, t0, t0 + 3.0)])
    textos, lejos = [], 0
    if not oficial(inicio):
        if aceptado(inicio):
            textos.append(f"arranque (primeros 3 s): {inicio:.1f} LKFS, dentro de lo que el INE ya aceptó")
        else:
            lejos += 1
            textos.append(f"arranque (primeros 3 s): {inicio:.1f} LKFS" if inicio is not None
                          else "arranque (primeros 3 s): sin señal")
    for ini, fin, bs in malos:
        vals = [b["S"] for b in bs if b["S"] is not None]
        rango = f"{min(vals):.1f} a {max(vals):.1f} LKFS" if vals else "silencio"
        cerca = (len(vals) == len(bs) and aceptado(min(vals)) and aceptado(max(vals))
                 and fin - ini <= CRITERIOS["st_aceptado_s"] + 1e-6)
        lejos += not cerca
        textos.append(f"{seg(ini)} a {seg(fin)} ({fin - ini:.1f} s): {rango}"
                      + (", dentro de lo que el INE ya aceptó" if cerca else ""))
    if not malos:
        medido = "siempre dentro"
    elif lejos:
        medido = f"{len(malos)} tramo(s) fuera"
    else:
        medido = f"{len(malos)} tramo(s) apenas fuera"
    out.append(revision("loud_constante", "Audio", "Loudness constante en todo el spot",
                        REVISAR if lejos else PASA, medido, "-26 a -22 LKFS todo el tiempo",
                        "; ".join(textos) + (". " if textos else "")
                        + f"Medido en short-term (3 s). El INE aceptó un spot que bajó a {ev['st_min_lkfs']:.1f} LKFS "
                        f"durante {ev['st_fuera_s']:.1f} s; más lejos de eso faltan datos.",
                        "Dictamen"))

    # por escena
    calificadas = []
    for e in escenas:
        dur = (e["fin"] - e["ini"] + 1) / fps
        lo = integrar([b["M"] for b in bloques_en(bloques, e["ini"] / fps, (e["fin"] + 1) / fps)])
        e["loud"] = lo
        if dur < CRITERIOS["escena_loud_min_s"] or lo is None:
            e["est_loud"] = INFO
        else:
            e["est_loud"] = PASA if aceptado(lo) else REVISAR
            calificadas.append(e)
    malas = [e for e in calificadas if e["est_loud"] == REVISAR]
    justas = [e for e in calificadas if e["est_loud"] == PASA and not oficial(e["loud"])]
    if not calificadas:
        medido = "sin escenas largas"
    elif malas:
        medido = f"{len(malas)} de {len(calificadas)} escenas fuera"
    elif justas:
        medido = f"{len(justas)} de {len(calificadas)} escenas apenas fuera"
    else:
        medido = f"las {len(calificadas)} escenas dentro"
    out.append(revision("loud_escenas", "Audio", "Loudness por escena", REVISAR if malas else PASA, medido,
                        "-24 LKFS ±2 en cada escena",
                        "; ".join([f"escena {e['n']} ({e_tc(e, tc)}): {e['loud']:.1f} LKFS" for e in malas]
                                  + [f"escena {e['n']} ({e_tc(e, tc)}): {e['loud']:.1f} LKFS, dentro de lo que "
                                     "el INE ya aceptó" for e in justas])
                        + (". " if malas or justas else "")
                        + f"Solo califica escenas de {CRITERIOS['escena_loud_min_s']:.0f} s o más. El INE aceptó "
                        f"una escena en {ev['escena_min_lkfs']:.1f} LKFS.",
                        "Dictamen"))

    # momentáneo
    con_senal = [b for b in activos if b["M"] is not None and b["M"] > -40]
    dentro = sum(LK_MIN <= b["M"] <= LK_MAX for b in con_senal)
    picos = [t for t in tramos(activos, lambda b: b["M"] is not None and b["M"] > CRITERIOS["pico_momentaneo"])
             if t[1] - t[0] >= 0.4]
    out.append(revision("loud_momentaneo", "Audio", "Loudness instantáneo (400 ms)",
                        REVISAR if picos else INFO,
                        f"{100 * dentro / len(con_senal):.0f} % del tiempo dentro" if con_senal else "sin señal",
                        "-26 a -22 LKFS",
                        ("Picos arriba de " + f"{CRITERIOS['pico_momentaneo']:.0f} LKFS: "
                         + "; ".join(f"{seg(i)} ({max(b['M'] for b in bs):.1f})" for i, _, bs in picos) + ". "
                         if picos else "")
                        + "La voz sube y baja palabra por palabra, así que esta medida no califica sola: el INE "
                        f"aceptó un spot que solo estuvo en rango el {ev['momentaneo_dentro_pct']} % del tiempo.",
                        "Dictamen"))
    return out


def revisar_audio(a, escenas, t0, t1, fps, tc):
    bloques = a["bloques"]
    activos = bloques_en(bloques, t0, t1)
    seg = lambda t: tc(int(round(t * fps)))
    out = revisiones_loudness(bloques, escenas, t0, t1, fps, tc, a["I_archivo"])
    for e in escenas:
        fases = [b["fase"] for b in bloques_en(bloques, e["ini"] / fps, (e["fin"] + 1) / fps)
                 if b["fase"] is not None and b["M"] is not None]
        e["fase"] = statistics.mean(fases) if fases else None

    pm, tp = a["pico_muestra"], a["pico_real"]
    if pm is not None and pm >= -0.05:
        primero = next((b for b in bloques if b["pico"] and dbfs(b["pico"]) >= -0.05), None)
        out.append(revision("saturacion", "Audio", "Saturación (0 dBFS)", FALLA, f"{pm:.1f} dBFS",
                            "Nunca llegar a 0 dBFS",
                            f"Primera saturación cerca de {seg(primero['t'])}." if primero else ""))
    else:
        out.append(revision("saturacion", "Audio", "Saturación (0 dBFS)", PASA,
                            f"{pm:.1f} dBFS" if pm is not None else "?", "Nunca llegar a 0 dBFS"))
    if tp is not None:
        out.append(revision("true_peak", "Audio", "Pico real (true peak)",
                            REVISAR if tp > CRITERIOS["tp_recomendado"] else PASA, f"{tp:.1f} dBTP",
                            f"Recomendado: {CRITERIOS['tp_recomendado']:.0f} dBTP o menos",
                            "El INE no fija un true peak; es margen para el transcodeo." if tp > CRITERIOS["tp_recomendado"] else "",
                            "Herramienta"))
    if a.get("LRA") is not None:
        out.append(revision("lra", "Audio", "Rango de loudness (LRA)", INFO, f"{a['LRA']:.1f} LU", "",
                            "Un LRA muy bajo (menos de 3 LU) suele indicar compresión excesiva, que el INE"
                            " también rechaza.", "Herramienta"))

    # fase y canales
    fases = [b["fase"] for b in activos if b["fase"] is not None and b["M"] is not None]
    if fases:
        media = statistics.mean(fases)
        negativas = [e for e in escenas if e.get("fase") is not None and e["fase"] < 0]
        invertidas = [e for e in negativas if e["fase"] < -0.2]
        est = FALLA if media < 0 or invertidas else (REVISAR if negativas else PASA)
        out.append(revision("fase", "Audio", "Fase entre L y R", est, f"correlación media {media:+.2f}",
                            "No más de 90° entre canales (correlación de 0 o más)",
                            "; ".join(f"escena {e['n']} ({e_tc(e, tc)}): {e['fase']:+.2f}" for e in negativas)
                            + (". Abajo de -0.2 casi siempre es un canal con la fase invertida." if negativas else ""),
                            "INE"))
    ch = a["canales"]
    nums = sorted(k for k in ch if k != "total")
    if len(nums) >= 2:
        rms = [ch[k].get("RMS level dB", -math.inf) for k in nums[:2]]
        dif = a.get("diferencia", {}).get("RMS level dB", -math.inf)
        if min(rms) < -70 < max(rms):
            out.append(revision("mono", "Audio", "Audio monoaural", FALLA,
                                f"canal {'izquierdo' if rms[0] < rms[1] else 'derecho'} vacío",
                                "Estéreo con señal en los dos canales"))
        elif dif < max(rms) - 60:
            out.append(revision("mono", "Audio", "Audio monoaural", INFO, "dual mono (L y R iguales)",
                                "Estéreo; dual mono permitido si está en fase",
                                "El acuerdo acepta dual mono en fase coherente."))
        else:
            out.append(revision("mono", "Audio", "Audio monoaural", PASA, "estéreo", "Estéreo"))

    total = ch.get("total", {}).get("RMS level dB")
    agudo = a.get("agudos", {}).get("RMS level dB")
    if total is not None and agudo is not None and total > -70:
        rel = total - agudo
        out.append(revision("espectro", "Audio", "Agudos arriba de 16 kHz",
                            REVISAR if rel > CRITERIOS["agudos_rel_db"] else PASA,
                            f"{rel:.0f} dB por debajo del total" if rel < 200 else "sin señal",
                            "Rango de 20 Hz a 20 kHz (mínimo 20 Hz a 16 kHz)",
                            "Casi no hay señal arriba de 16 kHz: puede ser audio que pasó por MP3 o AAC."
                            if rel > CRITERIOS["agudos_rel_db"] else "", "INE"))

    largos = [(max(i, t0), min(f, t1)) for i, f in a["silencios"] if min(f, t1) - max(i, t0) >= CRITERIOS["silencio_info_s"]]
    sub = [s for s in largos if s[1] - s[0] >= CRITERIOS["silencio_subtitulo_s"]]
    out.append(revision("silencios", "Audio", "Silencios", REVISAR if sub else (INFO if largos else PASA),
                        ", ".join(f"{seg(i)} ({f - i:.1f} s)" for i, f in largos) or "ninguno de 1 s o más",
                        "Silencios de 4 s o más llevan subtítulo",
                        f"Umbral: {CRITERIOS['silencio_db']:.0f} dBFS.", "INE"))
    return out


def e_tc(e, tc):
    return tc(e["ini"])


# ---------------------------------------------------------------------------
# 6. Reporte HTML
# ---------------------------------------------------------------------------
REVISION_HUMANA = [
    ("Subtítulos", "en español, sincronizados y fieles al audio; música, efectos o silencios de 4 s o más"
                   " también van subtitulados"),
    ("Área segura", "subtítulos, legales, gráficos y logos dentro del 90 % de la pantalla"),
    ("Lip sync", "el audio no puede adelantarse ni atrasarse más de 1 cuadro"),
    ("Pizarra, barras y conteo", "el archivo no debe traerlos"),
    ("Imagen", "sin macroblocking, pixelado, interpolación, flicker ni imágenes fuera de aspecto"),
    ("Audio", "sin seseo, popeo, hum, hiss, clics, reverberación excesiva, compresión multibanda fuerte ni"
              " música más alta que la voz"),
    ("Contenido", "mencionar en audio y en pantalla la calidad de precandidatura, candidatura o coalición;"
                  " lenguaje incluyente"),
]

PLANTILLA = r"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITULO__</title>
<style>
.viz-root{color-scheme:light;--surface-1:#ffffff;--page:#f9f9f9;--text-primary:#191919;--text-secondary:#666666;
--grid:#e7e7e7;--axis:#c2c2c2;--border:rgba(11,11,11,.10);--series-1:#257de0;--series-2:#f47230;
--good:#0aac23;--warning:#fbb315;--critical:#dc3c3d;--good-ink:#006c10;--wash:rgba(25,25,25,.06)}
@media (prefers-color-scheme:dark){:root:where(:not([data-theme="light"])) .viz-root{color-scheme:dark;
--surface-1:#191919;--page:#0b0b0b;--text-primary:#efefef;--text-secondary:#9c9c9c;--grid:#303030;--axis:#474747;
--border:rgba(255,255,255,.10);--series-1:#338ced;--series-2:#e76624;--good-ink:#53c556;--wash:rgba(239,239,239,.07)}}
:root[data-theme="dark"] .viz-root{color-scheme:dark;--surface-1:#191919;--page:#0b0b0b;--text-primary:#efefef;
--text-secondary:#9c9c9c;--grid:#303030;--axis:#474747;--border:rgba(255,255,255,.10);--series-1:#338ced;
--series-2:#e76624;--good-ink:#53c556;--wash:rgba(239,239,239,.07)}
*{box-sizing:border-box}
body{margin:0}
.viz-root{font-family:system-ui,-apple-system,"Segoe UI",sans-serif;background:var(--page);color:var(--text-primary);
min-height:100vh;padding:32px 20px 64px;line-height:1.45}
.wrap{max-width:1100px;margin:0 auto}
h1{font-size:22px;margin:0 0 4px;font-weight:600;word-break:break-all}
h2{font-size:17px;margin:36px 0 12px;font-weight:600}
.sub{color:var(--text-secondary);font-size:13px}
.card{background:var(--surface-1);border:1px solid var(--border);border-radius:12px;padding:20px}
.hero{display:flex;gap:20px;align-items:center;flex-wrap:wrap;margin-top:20px;clear:both}
.verdict{display:flex;align-items:center;gap:14px}
.verdict .big{font-size:40px;font-weight:650;line-height:1}
.verdict .ico{width:44px;height:44px;border-radius:50%;display:grid;place-items:center;color:#fff;font-size:24px;font-weight:700}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;margin-top:16px}
.tile .lab{font-size:12px;color:var(--text-secondary)}
.tile .val{font-size:22px;font-weight:600;margin-top:2px}
.tile .note{font-size:12px;color:var(--text-secondary);margin-top:2px}
table{width:100%;border-collapse:collapse;font-size:13px}
th{font-weight:600;text-align:left;color:var(--text-secondary);font-size:12px;border-bottom:1px solid var(--axis);padding:8px 8px}
td{border-bottom:1px solid var(--grid);padding:8px;vertical-align:top}
td.num,th.num{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.tc{font-variant-numeric:tabular-nums;white-space:nowrap}
.badge{display:inline-flex;align-items:center;gap:6px;font-weight:600;font-size:12px;white-space:nowrap}
.dot{width:18px;height:18px;border-radius:50%;display:inline-grid;place-items:center;color:#fff;font-size:11px;font-weight:700}
.s-FALLA .dot,.ico.s-FALLA{background:var(--critical)}
.s-REVISAR .dot,.ico.s-REVISAR{background:var(--warning);color:#0b0b0b}
.s-PASA .dot,.ico.s-PASA{background:var(--good)}
.s-INFO .dot{background:var(--text-secondary)}
.origen{font-size:11px;color:var(--text-secondary)}
.det{color:var(--text-secondary);font-size:12px;margin-top:3px}
.mini{width:96px;height:54px;border-radius:4px;display:block;object-fit:cover;background:#000}
.cell-flag{display:inline-flex;align-items:center;gap:4px}
.cell-flag .dot{width:14px;height:14px;font-size:9px}
.chart{position:relative}
.chart svg{display:block;width:100%;height:auto;overflow:visible}
.ctitle{font-size:13px;font-weight:600;margin:0 0 6px}
.legend{display:flex;gap:18px;flex-wrap:wrap;font-size:12px;color:var(--text-secondary);margin:0 0 8px}
.legend .key{display:inline-block;width:16px;height:2px;vertical-align:middle;margin-right:6px;border-radius:1px}
.legend .key.dash{height:0;border-top:1.5px dashed var(--text-secondary);background:none}
.legend .key.area{height:10px;border-radius:2px}
.tip{position:absolute;pointer-events:none;background:var(--surface-1);border:1px solid var(--border);
border-radius:8px;padding:8px 10px;font-size:12px;box-shadow:0 4px 16px rgba(0,0,0,.12);display:none;min-width:150px;z-index:2}
.tip .row{display:flex;align-items:center;gap:8px;margin-top:3px}
.tip .row b{font-variant-numeric:tabular-nums}
.tip .k{display:inline-block;width:12px;height:2px;border-radius:1px}
.tip .h{color:var(--text-secondary)}
.monitores{display:grid;grid-template-columns:repeat(auto-fit,minmax(420px,1fr));gap:16px}
.monitores figure{margin:0}
.monitores img{width:100%;border-radius:8px;display:block;background:#000}
.monitores figcaption{font-size:12px;color:var(--text-secondary);margin-top:6px}
details summary{cursor:pointer;color:var(--text-secondary);font-size:13px;margin-top:10px}
.scroll{max-height:320px;overflow:auto;margin-top:8px}
ul.manual{margin:0;padding-left:18px;font-size:13px}
ul.manual li{margin:4px 0}
.nota{font-size:12px;color:var(--text-secondary);margin-top:10px}
.acciones{float:right;margin-left:16px;text-align:right;max-width:250px}
.btn{font:inherit;font-size:13px;font-weight:600;padding:8px 14px;border-radius:8px;border:1px solid var(--axis);
background:var(--surface-1);color:var(--text-primary);cursor:pointer}
.btn:hover{background:var(--wash)}
.acciones .sub{font-size:11px;margin-top:6px}
@media print{
@page{size:letter;margin:14mm 12mm}
:root .viz-root{color-scheme:light;--surface-1:#ffffff;--page:#ffffff;--text-primary:#191919;--text-secondary:#666666;
--grid:#e7e7e7;--axis:#c2c2c2;--border:rgba(11,11,11,.10);--series-1:#257de0;--series-2:#f47230;--good-ink:#006c10;
--wash:rgba(25,25,25,.06);background:#fff;padding:0;min-height:0;
-webkit-print-color-adjust:exact;print-color-adjust:exact}
.wrap{max-width:none;zoom:.8}
.acciones,details,.tip{display:none!important}
h1{font-size:20px}
h2{break-after:avoid;margin:26px 0 8px}
h2.pag{break-before:page;margin-top:0}
.card,.tile,figure,.nota,tr,#sec-monitores{break-inside:avoid}
.card.larga{break-inside:auto}
thead{display:table-header-group}
.tiles{grid-template-columns:repeat(5,1fr);gap:8px}
.tile.card{padding:12px}
.tile .val{font-size:14px}
#revisiones td{padding:4px 8px}
#escenas td{padding:6px 8px}
.mini{width:80px;height:45px}
.monitores{grid-template-columns:1fr 1fr}
}
</style>
</head>
<body>
<div class="viz-root"><div class="wrap">
<div class="acciones"><button class="btn" type="button" onclick="window.print()">Guardar como PDF</button>
<div class="sub">En la ventana que se abre elige PDF y luego Guardar como PDF.</div></div>
<div class="sub">Verificador INE v__VERSION__ · acuerdo __ACUERDO__ · __FECHA__</div>
<h1>__ARCHIVO__</h1>
<div class="hero card">
  <div class="verdict"><div class="ico s-__VEREDICTO__">__ICONO__</div>
  <div><div class="big">__VEREDICTO_TXT__</div><div class="sub">__VEREDICTO_SUB__</div></div></div>
</div>
<div class="tiles" id="tiles"></div>

<h2>Revisiones</h2>
<div class="card larga" style="padding:8px 12px"><table id="revisiones"><thead><tr>
<th>Estado</th><th>Revisión</th><th>Medido</th><th>Límite</th></tr></thead><tbody></tbody></table>
<div class="nota"><b>Falla</b> = rompe un límite del acuerdo o repite lo que el INE ya rechazó. <b>Revisar</b> = se
sale de lo que el INE ya aceptó, sin llegar a lo rechazado. <b>Pasa</b> = dentro del acuerdo y de lo ya aceptado.
__CALIBRACION__</div>
<div class="nota">Origen del límite: <b>INE</b> = acuerdo __ACUERDO__; <b>Dictamen</b> = criterio sin cifra oficial,
ajustado con dictámenes reales del INE; <b>Herramienta</b> = margen propio, que nunca marca falla.</div></div>

<h2>Niveles de video en el tiempo</h2>
<div class="card"><div class="ctitle">Piso de negro de cada cuadro</div><div class="chart" id="ch-negro"></div>
<div class="ctitle" style="margin-top:22px">Pico de blanco de cada cuadro</div><div class="chart" id="ch-blanco"></div>
<div class="nota">Medidos con un filtro pasabajos que ignora picos de uno o dos pixeles. Las líneas punteadas son
los límites; las bandas de color, escenas con falla (rojo) o por revisar (ámbar). Los cuadros negros no se dibujan
en la gráfica de blancos.</div>
<details><summary>Ver datos por segundo</summary><div class="scroll"><table id="tb-video"></table></div></details></div>

<h2>Loudness en el tiempo</h2>
<div class="card"><div class="legend" id="leg-audio"></div><div class="chart" id="ch-audio"></div>
<div class="nota">Instantáneo = ventana de 400 ms; short-term = ventana de 3 s. Los huecos son silencio. Las bandas
ámbar son escenas con el loudness fuera de lo que el INE ya aceptó.</div>
<details><summary>Ver datos por segundo</summary><div class="scroll"><table id="tb-audio"></table></div></details></div>

<h2 class="pag">Escenas</h2>
<div class="card" style="padding:8px 12px;overflow-x:auto"><table id="escenas"><thead><tr>
<th></th><th>#</th><th>Entrada</th><th class="num">Duración</th><th class="num">Negro más bajo</th>
<th class="num">Piso más alto</th><th class="num">Blanco máx.</th><th class="num">Croma máx.</th>
<th class="num">Loudness</th><th>Estado</th></tr></thead><tbody></tbody></table>
<div class="nota">Valores en mV (0 mV = negro, 700 mV = blanco) y LKFS. Negro más bajo: lo más oscuro que alcanza
la escena. Una escena con sombras o negros debe tocar 0 mV; una escena clara sin negros, como una placa, no lo
necesita. Piso más alto: el cuadro donde el negro queda más arriba.</div></div>

<div id="sec-monitores"><h2>Forma de onda y vectorscopio de los cuadros marcados</h2>
<div class="monitores" id="monitores"></div></div>

<h2>Lo que revisa una persona</h2>
<div class="card"><ul class="manual" id="manual"></ul>
<div class="nota">Esta herramienta no sustituye el dictamen del INE. Mide con ffmpeg los parámetros técnicos que
el acuerdo marca con lupa; los que marca con ojo u oído se revisan viendo y escuchando.</div></div>
</div></div>

<script>
const D = __DATOS__;
const LIM = __LIMITES__;
const ICON = {FALLA:"✕", REVISAR:"!", PASA:"✓", INFO:"i"};
const TXT = {FALLA:"Falla", REVISAR:"Revisar", PASA:"Pasa", INFO:"Info"};
function el(tag, attrs, kids){const e=document.createElement(tag);for(const k in (attrs||{})){
  if(k==="text")e.textContent=attrs[k];else if(k==="cls")e.className=attrs[k];else e.setAttribute(k,attrs[k]);}
  (kids||[]).forEach(c=>c&&e.appendChild(c));return e;}
function badge(st, small){const b=el("span",{cls:(small?"cell-flag":"badge")+" s-"+st});
  b.appendChild(el("span",{cls:"dot",text:ICON[st]}));if(!small)b.appendChild(el("span",{text:TXT[st]}));return b;}
const svgNS="http://www.w3.org/2000/svg";
function s(tag, attrs){const e=document.createElementNS(svgNS,tag);for(const k in attrs)e.setAttribute(k,attrs[k]);return e;}

// tiles
(function(){
  const t=document.getElementById("tiles");
  const r=id=>D.revisiones.find(x=>x.id===id);
  [["duracion","Duración activa"],["loud_integrado","Loudness integrado"],["negro","Nivel de negro"],
   ["blanco","Blancos"],["croma","Croma"]].forEach(([id,lab])=>{
    const x=r(id); if(!x)return;
    const c=el("div",{cls:"tile card"});
    c.appendChild(el("div",{cls:"lab",text:lab}));
    const v=el("div",{cls:"val"}); v.appendChild(badge(x.estado,true));
    v.appendChild(document.createTextNode(" "+x.medido.replace(/^(peor escena: |pico: |máximo: )/,"")));
    c.appendChild(v); c.appendChild(el("div",{cls:"note",text:"Límite: "+x.limite})); t.appendChild(c);});
})();

// revisiones
(function(){
  const tb=document.querySelector("#revisiones tbody");
  const orden={FALLA:0,REVISAR:1,INFO:2,PASA:3};
  const grupos=["Archivo","Duración","Video","Audio"];
  [...D.revisiones].sort((a,b)=>orden[a.estado]-orden[b.estado]||grupos.indexOf(a.grupo)-grupos.indexOf(b.grupo))
  .forEach(r=>{
    const tr=el("tr");
    tr.appendChild(el("td",{},[badge(r.estado)]));
    const td=el("td"); td.appendChild(el("div",{text:r.grupo+" · "+r.nombre}));
    if(r.detalle)td.appendChild(el("div",{cls:"det",text:r.detalle})); tr.appendChild(td);
    tr.appendChild(el("td",{text:r.medido}));
    const tl=el("td"); tl.appendChild(el("div",{text:r.limite||"—"}));
    tl.appendChild(el("div",{cls:"origen",text:r.origen})); tr.appendChild(tl);
    tb.appendChild(tr);});
})();

// escenas
(function(){
  const tb=document.querySelector("#escenas tbody");
  const f=(v,st,pre)=>{const td=el("td",{cls:"num"});if(v===null||v===undefined){td.textContent="—";return td;}
    if(st&&st!=="PASA"&&st!=="INFO"){td.appendChild(badge(st,true));td.appendChild(document.createTextNode(" "));}
    td.appendChild(document.createTextNode((pre||"")+v.toFixed(0)));return td;};
  D.escenas.forEach(e=>{
    const tr=el("tr");
    const tdm=el("td"); const src=D.miniaturas[String(e.mini)];
    if(src)tdm.appendChild(el("img",{cls:"mini",src:src,alt:"Escena "+e.n})); tr.appendChild(tdm);
    tr.appendChild(el("td",{text:String(e.n)}));
    tr.appendChild(el("td",{cls:"tc",text:e.tc_ini}));
    tr.appendChild(el("td",{cls:"num",text:e.dur.toFixed(2)+" s"}));
    const tn=e.est_sub&&e.est_sub!=="PASA"?f(e.sub,e.est_sub):f(e.negro_min,e.est_negro);
    if(e.clase_negro==="clara")tn.appendChild(el("span",{cls:"origen",text:" clara"}));
    tr.appendChild(tn);
    tr.appendChild(f(e.negro,e.est_piso));
    tr.appendChild(f(e.blanco,e.est_blanco)); tr.appendChild(f(e.croma,e.est_croma,"±"));
    const tl=f(e.loud,e.est_loud); if(e.loud!==null)tl.lastChild.textContent=e.loud.toFixed(1); tr.appendChild(tl);
    tr.appendChild(el("td",{},[badge(e.estado)]));
    tb.appendChild(tr);});
})();

// monitores
(function(){
  const box=document.getElementById("monitores");
  if(!D.monitores.length){document.getElementById("sec-monitores").style.display="none";return;}
  D.monitores.forEach(m=>{const fig=el("figure");
    fig.appendChild(el("img",{src:m.img,alt:m.textos.join("; ")}));
    fig.appendChild(el("figcaption",{text:m.textos.join(" · ")})); box.appendChild(fig);});
})();

// revisión humana
(function(){const ul=document.getElementById("manual");
  LIM.manual.forEach(([a,b])=>{const li=el("li");li.appendChild(el("b",{text:a+": "}));
    li.appendChild(document.createTextNode(b));ul.appendChild(li);});})();

// gráficas
function pasos(lo,hi,paso){const t=[];for(let v=Math.ceil(lo/paso)*paso;v<=hi+1e-9;v+=paso)t.push(v);return t;}
function grafica(cfg){
  const box=document.getElementById(cfg.id); const leg=cfg.leyenda?document.getElementById(cfg.leyenda):null;
  if(leg)cfg.series.forEach(se=>{const sp=el("span");const k=el("span",{cls:"key"});k.style.background=se.color;
    sp.appendChild(k);sp.appendChild(document.createTextNode(se.nombre));leg.appendChild(sp);});
  leg&&(cfg.refs||[]).length&&(()=>{const sp=el("span");sp.appendChild(el("span",{cls:"key dash"}));
    sp.appendChild(document.createTextNode("Límites"));leg.appendChild(sp);})();
  if(leg&&cfg.banda){const sp=el("span");const k=el("span",{cls:"key area"});k.style.background="var(--wash)";
    k.style.border="1px solid var(--axis)";sp.appendChild(k);sp.appendChild(document.createTextNode(cfg.banda.nombre));leg.appendChild(sp);}
  const tip=el("div",{cls:"tip"}); box.appendChild(tip);
  function dibujar(ancho){
    box.querySelectorAll("svg").forEach(x=>x.remove());
    const W=ancho||Math.max(320,box.clientWidth), H=cfg.alto, m={l:52,r:96,t:10,b:28};
    const pw=W-m.l-m.r, ph=H-m.t-m.b;
    const x0=0, x1=Math.max(1,cfg.datos.length?cfg.datos[cfg.datos.length-1][0]:1);
    const [y0,y1]=cfg.dominio;
    const X=v=>m.l+(v-x0)/(x1-x0)*pw, Y=v=>m.t+(1-(Math.max(y0,Math.min(y1,v))-y0)/(y1-y0))*ph;
    const svg=s("svg",{width:W,height:H,viewBox:`0 0 ${W} ${H}`,role:"img","aria-label":cfg.aria});
    (cfg.fallas||[]).forEach(([a,b,st])=>svg.appendChild(s("rect",{x:X(a),y:m.t,width:Math.max(1,X(b)-X(a)),height:ph,
      fill:st==="REVISAR"?"var(--warning)":"var(--critical)","fill-opacity":st==="REVISAR"?"0.14":"0.08"})));
    if(cfg.banda)svg.appendChild(s("rect",{x:m.l,y:Y(cfg.banda.hi),width:pw,height:Y(cfg.banda.lo)-Y(cfg.banda.hi),fill:"var(--wash)"}));
    cfg.ticks.forEach(v=>{svg.appendChild(s("line",{x1:m.l,x2:m.l+pw,y1:Y(v),y2:Y(v),stroke:"var(--grid)","stroke-width":1}));
      const t=s("text",{x:m.l-8,y:Y(v)+4,"text-anchor":"end","font-size":11,fill:"var(--text-secondary)",
        "style":"font-variant-numeric:tabular-nums"});t.textContent=v;svg.appendChild(t);});
    const yl=s("text",{x:12,y:m.t+ph/2,"font-size":11,fill:"var(--text-secondary)",transform:`rotate(-90 12 ${m.t+ph/2})`,
      "text-anchor":"middle"});yl.textContent=cfg.unidad;svg.appendChild(yl);
    (cfg.cortes||[]).forEach(t=>svg.appendChild(s("line",{x1:X(t),x2:X(t),y1:m.t,y2:m.t+ph,stroke:"var(--grid)","stroke-width":1})));
    svg.appendChild(s("line",{x1:m.l,x2:m.l+pw,y1:m.t+ph,y2:m.t+ph,stroke:"var(--axis)","stroke-width":1}));
    const paso=x1>60?10:5;
    for(let v=0;v<=x1+1e-9;v+=paso){const t=s("text",{x:X(v),y:H-8,"text-anchor":"middle","font-size":11,
      fill:"var(--text-secondary)"});t.textContent=v+" s";svg.appendChild(t);}
    const etq=[];
    (cfg.refs||[]).forEach(r=>{svg.appendChild(s("line",{x1:m.l,x2:m.l+pw,y1:Y(r.v),y2:Y(r.v),stroke:"var(--text-secondary)",
      "stroke-width":1.5,"stroke-dasharray":"6 4"}));
      const t=s("text",{x:m.l+pw+6,y:Y(r.v)+4,"font-size":11,fill:"var(--text-secondary)"});t.textContent=r.n;svg.appendChild(t);
      etq.push(t);});
    etq.sort((a,b)=>a.getAttribute("y")-b.getAttribute("y"));
    for(let i=1;i<etq.length;i++){const a=+etq[i-1].getAttribute("y"),b=+etq[i].getAttribute("y");
      if(b-a<13){const d=(13-(b-a))/2;etq[i-1].setAttribute("y",a-d);etq[i].setAttribute("y",b+d);}}
    cfg.series.forEach((se,k)=>{let d="",pen=false;cfg.datos.forEach(p=>{const v=p[se.col];
      if(v===null||v===undefined){pen=false;return;}d+=(pen?"L":"M")+X(p[0]).toFixed(1)+" "+Y(v).toFixed(1);pen=true;});
      svg.appendChild(s("path",{d:d,fill:"none",stroke:se.color,"stroke-width":se.grosor||2,"stroke-linejoin":"round",
        "stroke-linecap":"round","stroke-opacity":se.opacidad||1}));});
    const cross=s("line",{y1:m.t,y2:m.t+ph,stroke:"var(--text-secondary)","stroke-width":1,visibility:"hidden"});
    svg.appendChild(cross);
    const hit=s("rect",{x:m.l,y:m.t,width:pw,height:ph,fill:"transparent",tabindex:0});svg.appendChild(hit);
    function mostrar(px){const t=x0+(px-m.l)/pw*(x1-x0);let lo=0,hi=cfg.datos.length-1;
      while(lo<hi){const mid=(lo+hi)>>1;if(cfg.datos[mid][0]<t)lo=mid+1;else hi=mid;}
      const p=cfg.datos[lo];if(!p)return;cross.setAttribute("x1",X(p[0]));cross.setAttribute("x2",X(p[0]));
      cross.setAttribute("visibility","visible");tip.replaceChildren();
      tip.appendChild(el("div",{cls:"h",text:cfg.etiqueta(p)}));
      cfg.series.forEach(se=>{const r=el("div",{cls:"row"});const k=el("span",{cls:"k"});k.style.background=se.color;
        r.appendChild(k);r.appendChild(el("b",{text:p[se.col]===null?(cfg.nulo||"sin dato"):p[se.col].toFixed(se.dec)+" "+cfg.unidad}));
        r.appendChild(el("span",{cls:"h",text:se.nombre}));tip.appendChild(r);});
      tip.style.display="block";const bx=X(p[0])+12;tip.style.left=(bx+170>W?X(p[0])-182:bx)+"px";tip.style.top=(m.t+8)+"px";}
    hit.addEventListener("pointermove",ev=>{const r=svg.getBoundingClientRect();mostrar(ev.clientX-r.left);});
    hit.addEventListener("pointerleave",()=>{tip.style.display="none";cross.setAttribute("visibility","hidden");});
    let foco=0;hit.addEventListener("keydown",ev=>{if(ev.key!=="ArrowRight"&&ev.key!=="ArrowLeft")return;
      foco=Math.max(0,Math.min(cfg.datos.length-1,foco+(ev.key==="ArrowRight"?Math.ceil(cfg.datos.length/60):-Math.ceil(cfg.datos.length/60))));
      mostrar(X(cfg.datos[foco][0]));ev.preventDefault();});
    hit.addEventListener("blur",()=>{tip.style.display="none";cross.setAttribute("visibility","hidden");});
    box.appendChild(svg);}
  dibujar(); let to; window.addEventListener("resize",()=>{clearTimeout(to);to=setTimeout(()=>dibujar(),120);});
  window.addEventListener("beforeprint",()=>dibujar(860));
  window.addEventListener("afterprint",()=>dibujar());
}
function tabla(id, cab, filas){const t=document.getElementById(id);const tr=el("tr");
  cab.forEach((c,i)=>tr.appendChild(el("th",{cls:i?"num":"",text:c})));t.appendChild(el("thead",{},[tr]));
  const tb=el("tbody");filas.forEach(f=>{const r=el("tr");f.forEach((c,i)=>r.appendChild(el("td",{cls:i?"num":"tc",text:c})));
  tb.appendChild(r);});t.appendChild(tb);}

const cortes=D.escenas.slice(1).map(e=>e.t_ini);
const marca=(e,ks)=>ks.some(k=>e[k]==="FALLA")?"FALLA":(ks.some(k=>e[k]==="REVISAR")?"REVISAR":null);
const bandas=ks=>D.escenas.map(e=>[e.t_ini,e.t_fin,marca(e,ks)]).filter(x=>x[2]);
const pisos=D.serie_video.map(p=>p[1]);
const nlo=Math.floor(Math.min(-25,...pisos)/25)*25, nhi=Math.ceil(Math.max(100,...pisos)/25)*25;
grafica({id:"ch-negro",alto:210,aria:"Piso de negro por cuadro",unidad:"mV",datos:D.serie_video,
  dominio:[nlo,nhi],ticks:pasos(nlo,nhi,(nhi-nlo)>250?50:25),
  series:[{nombre:"Piso de negro",col:1,color:"var(--series-1)",dec:0}],
  refs:[{v:0,n:"Negro: 0 mV"}],
  cortes:cortes,fallas:bandas(["est_negro","est_sub"]),
  etiqueta:p=>p[3]+" · "+p[0].toFixed(2)+" s"});
const blancos=D.serie_video.map(p=>[p[0],p[1],p[4]?null:p[2],p[3]]);
const vb=blancos.map(p=>p[2]).filter(v=>v!==null);
const blo=Math.floor(Math.min(600,...vb)/50)*50, bhi=Math.ceil(Math.max(760,...vb)/50)*50;
grafica({id:"ch-blanco",alto:210,aria:"Pico de blanco por cuadro",unidad:"mV",datos:blancos,nulo:"cuadro negro",
  dominio:[blo,bhi],ticks:pasos(blo,bhi,(bhi-blo)>300?100:50),
  series:[{nombre:"Pico de blanco",col:2,color:"var(--series-1)",dec:0}],
  refs:[{v:LIM.blanco_max,n:"Máx. "+LIM.blanco_max.toFixed(0)+" mV"}],
  cortes:cortes,fallas:bandas(["est_blanco"]),
  etiqueta:p=>p[3]+" · "+p[0].toFixed(2)+" s"});
const fallasA=bandas(["est_loud"]);
const amin=Math.min(-45,...D.serie_audio.flatMap(p=>[p[1],p[2]]).filter(v=>v!==null));
const amax=Math.max(-10,...D.serie_audio.flatMap(p=>[p[1],p[2]]).filter(v=>v!==null));
const atk=[];for(let v=Math.ceil(amin/5)*5;v<=Math.floor(amax/5)*5;v+=5)atk.push(v);
grafica({id:"ch-audio",leyenda:"leg-audio",alto:280,aria:"Loudness instantáneo y short-term",unidad:"LKFS",
  datos:D.serie_audio,dominio:[Math.floor(amin/5)*5,Math.ceil(amax/5)*5],ticks:atk,
  series:[{nombre:"Instantáneo (400 ms)",col:1,color:"var(--series-1)",dec:1,grosor:1.5,opacidad:.75},
          {nombre:"Short-term (3 s)",col:2,color:"var(--series-2)",dec:1}],
  banda:{lo:LIM.lk_min,hi:LIM.lk_max,nombre:"Rango INE -26 a -22"},refs:[{v:LIM.lkfs,n:"-24 LKFS"}],
  cortes:cortes,fallas:fallasA,nulo:"silencio",etiqueta:p=>p[0].toFixed(1)+" s"});
const porSeg=(serie,cols)=>{const out=[];let sig=0;serie.forEach(p=>{if(p[0]+1e-9>=sig){out.push(p);sig=Math.floor(p[0])+1;}});return out;};
tabla("tb-video",["Timecode","Segundo","Piso de negro (mV)","Pico de blanco (mV)"],
  porSeg(D.serie_video).map(p=>[p[3],p[0].toFixed(2),p[1].toFixed(0),p[2].toFixed(0)]));
tabla("tb-audio",["Segundo","Instantáneo (LKFS)","Short-term (LKFS)"],
  porSeg(D.serie_audio).map(p=>[p[0].toFixed(1),p[1]===null?"—":p[1].toFixed(1),p[2]===null?"—":p[2].toFixed(1)]));
</script>
</body>
</html>
"""


def reporte_html(r):
    titulos = {
        FALLA: ("NO ÓPTIMO probable", "Rompe un límite del acuerdo del INE o repite algo que el INE ya rechazó."
                                      " Corrígelo antes de subir el material."),
        REVISAR: ("Revisar antes de enviar", "No rompe límites del acuerdo, pero tiene valores fuera de lo que"
                                             " el INE ya aceptó o puntos que conviene revisar a ojo."),
        PASA: ("Sin fallas medibles", "Cumple los límites del acuerdo y queda dentro de lo que el INE ya aceptó."
                                      " Falta la revisión a ojo y oído."),
    }
    tit, sub = titulos[r["veredicto"]]
    ev = r.get("evidencia") or EVIDENCIA
    calibracion = (f"Calibrado con {ev['aceptados']} spots que el INE aceptó y un dictamen de rechazo "
                   f"({ev['fecha']}). El negro falla desde {ev['negro_rechazado_mv']:.0f} mV, el valor que el INE "
                   "rechazó. Para el loudness falta un spot rechazado que fije desde dónde es falla.")
    limites = {"blanco_max": BLANCO_MAX_MV, "lk_min": LK_MIN,
               "lk_max": LK_MAX, "lkfs": INE["lkfs"], "manual": REVISION_HUMANA}
    datos = json.dumps(r, ensure_ascii=False).replace("</", "<\\/")
    reemplazos = {
        "__TITULO__": html.escape(f"QC INE · {r['archivo']}"),
        "__VERSION__": VERSION, "__ACUERDO__": html.escape(r["acuerdo"]),
        "__FECHA__": html.escape(r["fecha"].replace("T", " ")),
        "__ARCHIVO__": html.escape(r["archivo"]),
        "__VEREDICTO__": r["veredicto"], "__ICONO__": {FALLA: "✕", REVISAR: "!", PASA: "✓"}[r["veredicto"]],
        "__VEREDICTO_TXT__": html.escape(tit), "__VEREDICTO_SUB__": html.escape(sub),
        "__LIMITES__": json.dumps(limites, ensure_ascii=False),
        "__CALIBRACION__": html.escape(calibracion),
        "__DATOS__": datos,
    }
    out = PLANTILLA
    for k, val in reemplazos.items():
        out = out.replace(k, str(val))
    return out


# ---------------------------------------------------------------------------
# 7. Consola
# ---------------------------------------------------------------------------
def imprimir(r, destino):
    marcas = {FALLA: "✕ FALLA  ", REVISAR: "! REVISAR", PASA: "✓ pasa   ", INFO: "i info   "}
    print(f"\n{r['archivo']}")
    print("=" * len(r["archivo"]))
    for rev in sorted(r["revisiones"], key=lambda x: ORDEN[x["estado"]]):
        if rev["estado"] in (PASA, INFO):
            continue
        print(f"  {marcas[rev['estado']]}  {rev['nombre']}: {rev['medido']}  (límite: {rev['limite']})")
        if rev["detalle"]:
            print(f"               {rev['detalle']}")
    pasan = sum(x["estado"] == PASA for x in r["revisiones"])
    print(f"  {pasan} revisiones pasan.")
    texto = {FALLA: "NO ÓPTIMO probable", REVISAR: "Revisar antes de enviar", PASA: "Sin fallas medibles"}
    print(f"\n  Resultado: {texto[r['veredicto']]}")
    print(f"  Reporte:   {destino}\n")


def main(argv=None):
    p = argparse.ArgumentParser(description="Verifica spots de TV contra las especificaciones técnicas del INE.")
    p.add_argument("archivos", nargs="+", help="videos a revisar (.mov DVCPRO HD, o cualquier formato para pre-revisar)")
    p.add_argument("--salida", help="carpeta para los reportes (por defecto, junto a cada video)")
    p.add_argument("--json", action="store_true", help="guarda también los datos en JSON")
    p.add_argument("--sin-filtro", action="store_true",
                   help="mide pixel por pixel, sin el filtro que ignora picos de uno o dos pixeles")
    p.add_argument("--sin-imagenes", action="store_true", help="no extrae miniaturas ni monitores (más rápido)")
    p.add_argument("--abrir", action="store_true", help="abre cada reporte en el navegador al terminar")
    p.add_argument("--historial", metavar="CARPETA",
                   help="guarda además una copia fechada de cada reporte en esta carpeta, para tenerla a la"
                        " mano cuando llegue el dictamen del INE aunque el video ya no esté")
    args = p.parse_args(argv)

    for flujo in (sys.stdout, sys.stderr):      # consolas de Windows sin UTF-8
        try:
            flujo.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    for herramienta in ("ffmpeg", "ffprobe"):
        if not shutil.which(herramienta):
            print(f"No encontré {herramienta}. Instálalo:\n"
                  "  Mac:     brew install ffmpeg\n"
                  "  Windows: winget install ffmpeg\n"
                  "  Linux:   sudo apt install ffmpeg", file=sys.stderr)
            return 2

    codigo = 0
    for archivo in args.archivos:
        ruta = Path(archivo)
        print(f"Revisando {ruta.name}...", flush=True)
        try:
            r = verificar(ruta, sin_filtro=args.sin_filtro, con_imagenes=not args.sin_imagenes)
        except ErrorVerificador as e:
            print(f"  Error: {e}", file=sys.stderr)
            codigo = 2
            continue
        carpeta = Path(args.salida) if args.salida else ruta.resolve().parent
        carpeta.mkdir(parents=True, exist_ok=True)
        destino = carpeta / f"{ruta.stem}_QC_INE.html"
        destino.write_text(reporte_html(r), encoding="utf-8")
        if args.json:
            datos = {k: val for k, val in r.items() if k not in ("miniaturas", "monitores")}
            (carpeta / f"{ruta.stem}_QC_INE.json").write_text(
                json.dumps(datos, ensure_ascii=False, indent=1), encoding="utf-8")
        imprimir(r, destino)
        if args.historial:
            try:
                historial = Path(args.historial).expanduser()
                historial.mkdir(parents=True, exist_ok=True)
                sello = datetime.datetime.now().strftime("%Y-%m-%d_%H%M")
                shutil.copyfile(destino, historial / f"{sello}_{destino.name}")
            except OSError as e:
                print(f"  No pude guardar la copia en el historial: {e}", file=sys.stderr)
        if args.abrir:
            webbrowser.open(destino.resolve().as_uri())
        if r["veredicto"] == FALLA and codigo == 0:
            codigo = 1
    return codigo


if __name__ == "__main__":
    sys.exit(main())
