#!/usr/bin/env python3
"""Prueba de calibración: lo que el INE ya aceptó debe pasar, sin necesidad de video.

Reproduce con números los casos reales medidos (ver EVIDENCIA en verificador_ine.py) y revisa que la
herramienta los califique igual que el INE. Si cambias un criterio y esta prueba truena, el criterio
nuevo contradice un dictamen real.

    python3 pruebas/probar_calibracion.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import verificador_ine as v  # noqa: E402

FPS = 30000 / 1001
tc = v.Timecode(FPS)


def escena(pisos):
    cuadros = [{"piso": p, "techo": 650.0, "croma": 100.0} for p in pisos]
    e = {"ini": 0, "fin": len(pisos) - 1, "n": 1}
    v.calificar_escena(e, cuadros)
    return e


def loudness(short_term, por_escena=None):
    """short_term: lista de (segundos, LKFS) seguidos, de 3 a 30 s. por_escena: {(t0, t1): LKFS}."""
    bloques, t = [], 0.0
    plan = [(3.0, -24.0)] + list(short_term)
    for dur, s in plan:
        for _ in range(int(round(dur * 10))):
            t = round(t + 0.1, 1)
            m = -24.0
            for (a, b), lk in (por_escena or {}).items():
                if a < t <= b:
                    m = lk
            bloques.append({"t": t - 0.1, "fin": t, "M": m, "S": s})
    escenas = [{"ini": int(round(a * FPS)), "fin": int(round(b * FPS)) - 1, "n": i + 1}
               for i, (a, b) in enumerate(por_escena or {})]
    revs = {r["id"]: r["estado"] for r in v.revisiones_loudness(bloques, escenas, 0.0, 30.0, FPS, tc)}
    return revs, escenas


casos = []


def caso(nombre, obtenido, esperado):
    casos.append((nombre, obtenido, esperado))


# ---- negro: aceptados por el INE
placa = [377.0] * 12 + [300.0, 200.0, 61.0, 58.0, 54.0, 61.0, 61.0, 61.0, 90.0, 130.0] + [160.0] * 97
e = escena(placa)
caso("placa clara aceptada (piso típico 160 mV)", (e["clase_negro"], e["est_negro"]), ("clara", v.PASA))
e = escena([0.0] * 52 + [30.0, 40.0, 50.0, 58.0, 55.0] * 4 + [45.0, 30.0, 25.0])
caso("escena aceptada que toca 0 mV y sube a 58 mV", (e["clase_negro"], e["est_negro"], e["est_piso"]),
     ("llega", v.PASA, v.INFO))
e = escena([0.0] * 90)
caso("escena en negro", (e["est_negro"], e["est_piso"]), (v.PASA, v.PASA))
# ---- negro: lo que el INE rechazó es falla; entre lo aceptado y lo rechazado, revisar
e = escena([v.y_mv(35, 8)] * 150)    # código 35 en 8 bits: los 61 mV del dictamen
caso("negro levantado en 61 mV (rechazado por el INE)", (e["clase_negro"], e["est_negro"]), ("levantado", v.FALLA))
e = escena([90.0] * 150)
caso("negro levantado en 90 mV", e["est_negro"], v.FALLA)
e = escena([30.0] * 150)
caso("negro levantado en 30 mV (sin dictamen)", e["est_negro"], v.REVISAR)

# ---- loudness: aceptados por el INE
r, _ = loudness([(7.5, -24.0), (2.2, -26.5), (17.3, -24.0)])
caso("short-term en -26.5 LKFS durante 2.2 s (aceptado)", r["loud_constante"], v.PASA)
r, es = loudness([(27.0, -24.0)], {(5.0, 8.0): -26.3, (8.0, 12.0): -22.4})
caso("escenas en -26.3 y -22.4 LKFS (aceptadas)", [x["est_loud"] for x in es], [v.PASA, v.PASA])
caso("...y el integrado sigue dentro", r["loud_integrado"], v.PASA)
# ---- loudness: más lejos de lo aceptado se marca, y el límite oficial sigue siendo falla
r, _ = loudness([(7.5, -24.0), (2.2, -27.5), (17.3, -24.0)])
caso("short-term en -27.5 LKFS", r["loud_constante"], v.REVISAR)
r, _ = loudness([(7.5, -24.0), (4.0, -26.4), (15.5, -24.0)])
caso("short-term en -26.4 LKFS durante 4 s", r["loud_constante"], v.REVISAR)
r, _ = loudness([(7.5, -24.0), (2.0, -21.5), (17.5, -24.0)])
caso("short-term en -21.5 LKFS (hacia arriba no hay nada aceptado)", r["loud_constante"], v.REVISAR)
r, es = loudness([(27.0, -24.0)], {(5.0, 8.0): -27.0})
caso("escena en -27.0 LKFS", es[0]["est_loud"], v.REVISAR)
r, _ = loudness([(27.0, -24.0)], {(0.0, 30.0): -20.0})
caso("integrado en -20 LKFS (límite del acuerdo)", r["loud_integrado"], v.FALLA)

malos = 0
for nombre, obtenido, esperado in casos:
    bien = obtenido == esperado
    malos += not bien
    print(("  ✓ " if bien else "  ✕ ") + nombre + ("" if bien else f": salió {obtenido}, se esperaba {esperado}"))
print(f"\n{len(casos) - malos} de {len(casos)} casos coinciden con el INE.")
sys.exit(1 if malos else 0)
