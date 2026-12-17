#!/bin/bash
# Doble clic para abrir. Arrastra uno o varios videos a la ventana y presiona Enter.
cd "$(dirname "$0")" || exit 1

if ! command -v python3 >/dev/null || ! command -v ffmpeg >/dev/null; then
  echo "Falta instalar Python 3 o ffmpeg. Con Homebrew (https://brew.sh):"
  echo "    brew install python ffmpeg"
  read -n 1 -s -p "Presiona una tecla para cerrar."
  exit 1
fi

if [ "$#" -gt 0 ]; then
  ARCHIVOS=("$@")
else
  echo "Arrastra aquí el video (o varios) y presiona Enter:"
  read -e -a ARCHIVOS
fi

python3 verificador_ine.py --abrir "${ARCHIVOS[@]}"
echo
read -n 1 -s -p "Listo. Presiona una tecla para cerrar."
