#!/bin/bash
# Nombre anterior del instalador. Ahora todo vive en instalar.sh.
RAMA="claude/sweet-cannon-m57ay7"
ORIGEN="${VERIFICADOR_ORIGEN:-https://raw.githubusercontent.com/strauss31-web/pimero/$RAMA/verificador-ine}"
exec /bin/bash -c "$(curl -fsSL "$ORIGEN/instalar.sh")"
