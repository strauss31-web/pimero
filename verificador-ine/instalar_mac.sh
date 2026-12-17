#!/bin/bash
# Instalador del Verificador INE para Mac.
#
# Se usa pegando esta línea en Terminal:
#   /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/strauss31-web/pimero/claude/sweet-cannon-m57ay7/verificador-ine/instalar_mac.sh)"
#
# Instala Homebrew (si falta), ffmpeg y Python, baja el verificador a
# ~/VerificadorINE y deja un ícono "Verificar spot INE" en el Escritorio.
# Volver a correrlo actualiza el verificador.

RAMA="claude/sweet-cannon-m57ay7"
ORIGEN="${VERIFICADOR_ORIGEN:-https://raw.githubusercontent.com/strauss31-web/pimero/$RAMA/verificador-ine}"
CARPETA="$HOME/VerificadorINE"
LANZADOR="$HOME/Desktop/Verificar spot INE.command"

activar_brew() {
  for b in /opt/homebrew/bin/brew /usr/local/bin/brew; do
    if [ -x "$b" ]; then
      eval "$("$b" shellenv)"
      return 0
    fi
  done
  command -v brew >/dev/null 2>&1
}

fallo() {
  echo
  echo "✕ $1"
  echo "  Copia todo lo que salió en esta ventana y mándaselo a Claude."
  exit 1
}

echo
echo "=== Verificador INE: instalación en Mac ==="
echo

if activar_brew; then
  echo "Paso 1 de 3. Homebrew ya está instalado."
else
  echo "Paso 1 de 3. Instalar Homebrew, el instalador de programas."
  echo "  · Te va a pedir la contraseña de tu Mac. Mientras la escribes no se ve nada: es normal."
  echo "  · Cuando diga \"Press RETURN\", presiona Enter."
  echo "  · Puede tardar de 5 a 15 minutos."
  echo
  /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
  activar_brew || fallo "No se pudo instalar Homebrew."
  if [ -x /opt/homebrew/bin/brew ] && ! grep -q "brew shellenv" "$HOME/.zprofile" 2>/dev/null; then
    echo 'eval "$(/opt/homebrew/bin/brew shellenv)"' >> "$HOME/.zprofile"
  fi
fi

echo
echo "Paso 2 de 3. Instalar ffmpeg y Python. Tarda unos minutos."
PREFIJO="$(brew --prefix)"
[ -x "$PREFIJO/bin/ffmpeg" ] || brew install ffmpeg || fallo "No se pudo instalar ffmpeg."
[ -x "$PREFIJO/bin/python3" ] || brew install python || fallo "No se pudo instalar Python."

echo
echo "Paso 3 de 3. Descargar el verificador."
mkdir -p "$CARPETA" || fallo "No pude crear la carpeta $CARPETA."
curl -fsSL "$ORIGEN/verificador_ine.py" -o "$CARPETA/verificador_ine.py" \
  || fallo "No pude descargar el verificador. Revisa tu conexión a internet."
"$PREFIJO/bin/python3" "$CARPETA/verificador_ine.py" --help >/dev/null \
  || fallo "El verificador no arrancó."

# Prueba rápida con un clip de 2 segundos, para saber si todo quedó funcionando.
echo "  Probando que funcione..."
PRUEBA="$(mktemp -d)"
PRUEBA_OK=no
if "$PREFIJO/bin/ffmpeg" -v error -y \
     -f lavfi -i "testsrc2=s=1280x720:r=30000/1001:d=2" \
     -f lavfi -i "sine=f=440:r=48000:d=2" \
     -c:v prores_ks -c:a pcm_s24le -ac 2 "$PRUEBA/prueba.mov" >"$PRUEBA/registro.txt" 2>&1; then
  PATH="$PREFIJO/bin:$PATH" "$PREFIJO/bin/python3" "$CARPETA/verificador_ine.py" \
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

mkdir -p "$HOME/Desktop"
cat > "$LANZADOR" <<'FIN'
#!/bin/bash
# Verificador INE: doble clic, arrastra tu video y presiona Enter.
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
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
  python3 "$HOME/VerificadorINE/verificador_ine.py" --abrir "${ARCHIVOS[@]}"
done
FIN
chmod +x "$LANZADOR" || fallo "No pude crear el ícono en el Escritorio."

echo
echo "✓ Listo."
echo "  En tu Escritorio quedó el ícono \"Verificar spot INE\"."
echo "  Dale doble clic, arrastra tu video a la ventana y presiona Enter."
echo
open "$LANZADOR" 2>/dev/null || true
