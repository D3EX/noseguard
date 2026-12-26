#!/usr/bin/env bash
# Cree : mots de passe (passwd), autorite de certification locale + certificat serveur, fichier .env
# Usage : cd 02_Code_Source/fog && bash setup_security.sh
# Les secrets (.env, passwd, *.key) sont ignores par git (.gitignore) : ne jamais les committer
# et ne jamais les mettre dans le projet Wokwi public.
set -euo pipefail
cd "$(dirname "$0")"
CFG=mosquitto/config
CERTS=$CFG/certs
mkdir -p "$CERTS" mosquitto/data mosquitto/log

rand() { openssl rand -hex 8; }   # 16 caracteres hexadecimaux
EDGE_PASS="${EDGE_PASS:-$(rand)}"
FOG_PASS="${FOG_PASS:-$(rand)}"

# --- 1. mots de passe (mosquitto_passwd local, sinon via Docker)
rm -f "$CFG/passwd"; touch "$CFG/passwd"
if command -v mosquitto_passwd >/dev/null 2>&1; then
  mosquitto_passwd -b "$CFG/passwd" edge07 "$EDGE_PASS"
  mosquitto_passwd -b "$CFG/passwd" fog07  "$FOG_PASS"
else
  docker run --rm -v "$PWD/$CFG:/cfg" eclipse-mosquitto:2 sh -c \
    "mosquitto_passwd -b /cfg/passwd edge07 '$EDGE_PASS' && mosquitto_passwd -b /cfg/passwd fog07 '$FOG_PASS'"
fi

# --- 2. certificats TLS (CA locale + certificat serveur avec SAN)
if [ ! -f "$CERTS/ca.crt" ]; then
  openssl genrsa -out "$CERTS/ca.key" 2048 2>/dev/null
  openssl req -x509 -new -key "$CERTS/ca.key" -days 365 -subj "/CN=NoseGuard-CA" -out "$CERTS/ca.crt"
  openssl genrsa -out "$CERTS/server.key" 2048 2>/dev/null
  openssl req -new -key "$CERTS/server.key" -subj "/CN=localhost" -out "$CERTS/server.csr"
  printf "subjectAltName=DNS:localhost,IP:127.0.0.1" > "$CERTS/san.ext"
  openssl x509 -req -in "$CERTS/server.csr" -CA "$CERTS/ca.crt" -CAkey "$CERTS/ca.key" \
    -CAcreateserial -days 365 -extfile "$CERTS/san.ext" -out "$CERTS/server.crt" 2>/dev/null
fi

# --- 3. droits : lisibles par l'utilisateur 'mosquitto' du conteneur (poste de developpement)
chmod 644 "$CFG/passwd" "$CFG/acl" "$CERTS"/*.crt "$CERTS"/server.key
chmod 600 "$CERTS/ca.key"

# --- 4. .env lu par fog_bridge.py, edge_emulator.py et test_security.py
cat > .env <<EOF
EDGE_USER=edge07
EDGE_PASS=$EDGE_PASS
FOG_USER=fog07
FOG_PASS=$FOG_PASS
CA_FILE=$PWD/$CERTS/ca.crt
EOF
echo "OK : passwd, certificats et .env crees dans $(pwd)"
echo "Suite : docker compose up -d"
