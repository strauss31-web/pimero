#!/bin/bash
# Instalador del Verificador INE para Mac (Intel o Apple Silicon).
#
# Se usa pegando esta línea en Terminal:
#   /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/strauss31-web/pimero/claude/sweet-cannon-m57ay7/verificador-ine/instalar.sh)"
#
# No usa Homebrew ni pide contraseña. Baja a ~/VerificadorINE:
#   · ffmpeg y ffprobe 6.1.1 (binarios estáticos, github.com/eugeneware/ffmpeg-static)
#   · Python 3.13 (github.com/astral-sh/python-build-standalone)
#   · el verificador
# y deja el ícono "Verificar spot INE" en el Escritorio.
# Volver a correrlo actualiza el verificador sin bajar lo demás otra vez.

RAMA="claude/sweet-cannon-m57ay7"
ORIGEN="${VERIFICADOR_ORIGEN:-https://raw.githubusercontent.com/strauss31-web/pimero/$RAMA/verificador-ine}"
CARPETA="$HOME/VerificadorINE"
NOMBRE_ICONO="Verificar spot INE.command"

FF_VERSION="b6.1.1"
FF_BASE="https://github.com/eugeneware/ffmpeg-static/releases/download/$FF_VERSION"
PY_VERSION="3.13.18+20261215"
PY_BASE="https://github.com/astral-sh/python-build-standalone/releases/download/20261215"

fallo() {
  echo
  echo "✕ $1"
  echo "  Copia todo lo que salió en esta ventana y mándaselo a Claude."
  exit 1
}

suma() {
  if command -v shasum >/dev/null 2>&1; then
    shasum -a 256 "$1" | awk '{print $1}'
  else
    openssl dgst -sha256 "$1" | awk '{print $NF}'
  fi
}

# bajar URL DESTINO SUMA: descarga y comprueba que el archivo llegó completo.
bajar() {
  local intento
  for intento in 1 2 3; do
    if curl -fL --connect-timeout 30 --progress-bar "$1" -o "$2" && [ "$(suma "$2")" = "$3" ]; then
      return 0
    fi
    echo "  No llegó completo. Intento otra vez..."
    sleep 3
  done
  return 1
}

echo
echo "=== Verificador INE: instalación en Mac ==="
echo "    No pide contraseña. Tarda de 1 a 5 minutos según tu internet."
echo

[ "$(uname -s)" = "Darwin" ] || fallo "Este instalador es para Mac."

case "$(uname -m)" in
  x86_64)
    FF_ARQ="x64"; PY_ARQ="x86_64"
    SUMA_FFMPEG="929b375c1182d956c51f7ac25e0b2b0411fb01f6f407aa15c9758efeb4242106"
    SUMA_FFPROBE="d4da574d6e2e197bd259b47d69cf262df9e312af24ad960444f6d806d3d4c186"
    SUMA_PYTHON="f42a1c210e73a27dcbecb5bafc0ef6733b5d9f2606c73fc714ecef3e3428cfc0"
    ;;
  arm64)
    FF_ARQ="arm64"; PY_ARQ="aarch64"
    SUMA_FFMPEG="8923876afa8db5585022d7860ec7e589af192f441c56793971276d450ed3bbfa"
    SUMA_FFPROBE="d986a8ec7b030899fe66a8a288ed809a3543338705a3ce178cfb85869c5d80be"
    SUMA_PYTHON="d48c41b0e03bb060c3a87e18b00e4b1947671fb0286fa6c9066e1637f40c82c8"
    ;;
  *)
    fallo "No reconozco el procesador de esta Mac: $(uname -m)."
    ;;
esac

TMP="$CARPETA/.descarga"
mkdir -p "$CARPETA/bin" || fallo "No pude crear la carpeta $CARPETA."
rm -rf "$TMP"
mkdir -p "$TMP" || fallo "No pude crear la carpeta temporal."

# --- Paso 1: ffmpeg y ffprobe -------------------------------------------------
MARCA_FF="$FF_VERSION-$FF_ARQ"
if [ -x "$CARPETA/bin/ffmpeg" ] && [ -x "$CARPETA/bin/ffprobe" ] \
   && [ "$(cat "$CARPETA/bin/.version" 2>/dev/null)" = "$MARCA_FF" ]; then
  echo "Paso 1 de 3. ffmpeg ya está instalado."
else
  echo "Paso 1 de 3. Bajar ffmpeg, el programa que mide el video (50 MB)."
  bajar "$FF_BASE/ffmpeg-darwin-$FF_ARQ.gz" "$TMP/ffmpeg.gz" "$SUMA_FFMPEG" \
    || fallo "No pude bajar ffmpeg. Revisa tu conexión a internet."
  bajar "$FF_BASE/ffprobe-darwin-$FF_ARQ.gz" "$TMP/ffprobe.gz" "$SUMA_FFPROBE" \
    || fallo "No pude bajar ffprobe. Revisa tu conexión a internet."
  gunzip -f "$TMP/ffmpeg.gz" "$TMP/ffprobe.gz" || fallo "No pude descomprimir ffmpeg."
  chmod +x "$TMP/ffmpeg" "$TMP/ffprobe"
  mv -f "$TMP/ffmpeg" "$TMP/ffprobe" "$CARPETA/bin/" || fallo "No pude guardar ffmpeg."
  echo "$MARCA_FF" > "$CARPETA/bin/.version"
fi

# --- Paso 2: Python -----------------------------------------------------------
MARCA_PY="$PY_VERSION-$PY_ARQ"
if [ -x "$CARPETA/python/bin/python3" ] \
   && [ "$(cat "$CARPETA/python/.version" 2>/dev/null)" = "$MARCA_PY" ]; then
  echo "Paso 2 de 3. Python ya está instalado."
else
  echo "Paso 2 de 3. Bajar Python (22 MB)."
  ARCHIVO_PY="cpython-3.13.18%2B20261215-$PY_ARQ-apple-darwin-install_only_stripped.tar.gz"
  bajar "$PY_BASE/$ARCHIVO_PY" "$TMP/python.tar.gz" "$SUMA_PYTHON" \
    || fallo "No pude bajar Python. Revisa tu conexión a internet."
  tar -xzf "$TMP/python.tar.gz" -C "$TMP" || fallo "No pude descomprimir Python."
  rm -rf "$CARPETA/python"
  mv "$TMP/python" "$CARPETA/python" || fallo "No pude guardar Python."
  echo "$MARCA_PY" > "$CARPETA/python/.version"
fi
rm -rf "$TMP"

FFMPEG="$CARPETA/bin/ffmpeg"
PYTHON="$CARPETA/python/bin/python3"

# --- Paso 3: el verificador ---------------------------------------------------
echo "Paso 3 de 3. Bajar el verificador."
curl -fsSL "$ORIGEN/verificador_ine.py" -o "$CARPETA/verificador_ine.py" \
  || fallo "No pude descargar el verificador. Revisa tu conexión a internet."
"$PYTHON" "$CARPETA/verificador_ine.py" --help >/dev/null \
  || fallo "El verificador no arrancó."

# Prueba rápida con un clip de 2 segundos, para saber si todo quedó funcionando.
echo "  Probando que funcione..."
PRUEBA="$(mktemp -d)"
PRUEBA_OK=no
if "$FFMPEG" -v error -y \
     -f lavfi -i "testsrc2=s=1280x720:r=30000/1001:d=2" \
     -f lavfi -i "sine=f=440:r=48000:d=2" \
     -c:v prores_ks -c:a pcm_s24le -ac 2 "$PRUEBA/prueba.mov" >"$PRUEBA/registro.txt" 2>&1; then
  PATH="$CARPETA/bin:$PATH" "$PYTHON" "$CARPETA/verificador_ine.py" \
    --salida "$PRUEBA" "$PRUEBA/prueba.mov" >>"$PRUEBA/registro.txt" 2>&1
  if [ $? -le 1 ] && [ -s "$PRUEBA/prueba_QC_INE.html" ]; then
    PRUEBA_OK=si
  fi
fi
if [ "$PRUEBA_OK" = si ]; then
  echo "  La prueba salió bien."
  rm -rf "$PRUEBA"
else
  echo
  echo "⚠ La prueba interna falló. Esto fue lo que salió:"
  echo "----------------------------------------"
  tail -n 40 "$PRUEBA/registro.txt"
  echo "----------------------------------------"
  echo "  Copia este texto y mándaselo a Claude. Puedes intentar con tu video de todos modos."
fi

# --- Ícono para usarlo --------------------------------------------------------
ICONO="$CARPETA/$NOMBRE_ICONO"
cat > "$ICONO" <<'FIN'
#!/bin/bash
# Verificador INE: doble clic, arrastra tu video y presiona Enter.
export PATH="$HOME/VerificadorINE/bin:$PATH"
clear
echo "=== Verificador INE ==="
while true; do
  echo
  echo "Arrastra aquí tu video (o varios) y presiona Enter."
  echo "Para salir, cierra esta ventana."
  echo
  ARCHIVOS=()
  read -e -a ARCHIVOS || break
  if [ "${#ARCHIVOS[@]}" -eq 0 ]; then
    continue
  fi
  "$HOME/VerificadorINE/python/bin/python3" "$HOME/VerificadorINE/verificador_ine.py" --abrir \
    --historial "$HOME/VerificadorINE/historial" "${ARCHIVOS[@]}"
  echo "  Copia del reporte guardada en la carpeta VerificadorINE/historial."
  echo "  Cuando llegue el dictamen del INE, mándale ese reporte a Claude y dile si fue aceptado o rechazado."
done
FIN
chmod +x "$ICONO" || fallo "No pude crear el ícono."

echo
if mkdir -p "$HOME/Desktop" 2>/dev/null && cp -f "$ICONO" "$HOME/Desktop/$NOMBRE_ICONO" 2>/dev/null; then
  chmod +x "$HOME/Desktop/$NOMBRE_ICONO"
  ICONO="$HOME/Desktop/$NOMBRE_ICONO"
  echo "✓ Listo."
  echo "  En tu Escritorio quedó el ícono \"Verificar spot INE\"."
  echo "  Dale doble clic, arrastra tu video a la ventana y presiona Enter."
else
  echo "✓ Listo, pero no pude poner el ícono en tu Escritorio."
  echo "  Te abro la carpeta VerificadorINE: ahí está \"Verificar spot INE\"."
  echo "  Dale doble clic, arrastra tu video a la ventana y presiona Enter."
  open "$CARPETA" 2>/dev/null || true
fi
echo
open "$ICONO" 2>/dev/null || true
