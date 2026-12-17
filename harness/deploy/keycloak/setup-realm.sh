#!/usr/bin/env bash
# One-shot realm setup after the realm import (keycloak-setup service).
#
# realm-example.json deliberately carries no secrets: this script sets the
# client secrets and the sample user passwords from the environment (the
# compose file wires them from harness/deploy/.env). Idempotent: re-running
# just overwrites the same values.
#
# Runs inside the keycloak image; talks to keycloak on the internal network.

set -euo pipefail

SERVER="http://keycloak:8080"
REALM="siebel-example"
KCADM="/opt/keycloak/bin/kcadm.sh"

echo "waiting for ${SERVER} ..."
# The compose depends_on health check covers most of the wait; this guards a
# restart race (server up but realm import still finishing). kcadm needs the
# admin realm named explicitly when --no-config is used.
for i in $(seq 1 60); do
  if "${KCADM}" get realms/"${REALM}" --no-config --server "${SERVER}" --realm master \
      --user "${KC_BOOTSTRAP_ADMIN_USERNAME}" --password "${KC_BOOTSTRAP_ADMIN_PASSWORD}" >/dev/null 2>&1; then
    break
  fi
  sleep 2
done

"${KCADM}" config credentials --server "${SERVER}" --realm master \
  --user "${KC_BOOTSTRAP_ADMIN_USERNAME}" --password "${KC_BOOTSTRAP_ADMIN_PASSWORD}"

if ! "${KCADM}" get realms/"${REALM}" >/dev/null 2>&1; then
  echo "ERROR: realm ${REALM} not found — the realm import did not run" >&2
  exit 1
fi

set_client_secret() {
  local client_id="$1" secret_var="$2"
  local secret="${!secret_var}"
  if [ -z "${secret}" ] || [ "${secret}" = "change-me" ]; then
    echo "ERROR: ${secret_var} is not set to a real value" >&2
    exit 1
  fi
  local json uuid
  json="$("${KCADM}" get clients -r "${REALM}" -q "clientId=${client_id}" --format json --fields id)"
  uuid="$(printf '%s' "${json}" | grep -oE '"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"' | head -1 | tr -d '"')"
  if [ -z "${uuid}" ]; then
    echo "ERROR: client ${client_id} not found in realm ${REALM}" >&2
    exit 1
  fi
  "${KCADM}" update "clients/${uuid}" -r "${REALM}" -s "secret=${secret}"
  echo "client secret set: ${client_id}"
}

set_user_password() {
  local username="$1" password="$2"
  if [ -z "${password}" ] || [ "${password}" = "change-me" ]; then
    echo "ERROR: the sample user password is not set to a real value" >&2
    exit 1
  fi
  # PUT the user with an embedded credentials array. The dedicated
  # users/{id}/reset-password endpoint 404s on this Keycloak (26.8) and
  # kcadm's set-password shortcut needs a console session the bootstrap
  # admin does not have — the plain user update is the reliable path.
  local json uuid
  json="$("${KCADM}" get users -r "${REALM}" -q "username=${username}" --format json --fields id)"
  uuid="$(printf '%s' "${json}" | grep -oE '"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"' | head -1 | tr -d '"')"
  if [ -z "${uuid}" ]; then
    echo "ERROR: user ${username} not found in realm ${REALM}" >&2
    exit 1
  fi
  printf '{"credentials":[{"type":"password","value":"%s","temporary":false}]}\n' "${password}" > /tmp/cred.json
  "${KCADM}" update "users/${uuid}" -r "${REALM}" -f /tmp/cred.json >/dev/null
  rm -f /tmp/cred.json
  echo "password set: ${username}"
}

set_client_secret "mcp-siebel"        "MCP_SIEBEL_CLIENT_SECRET"
set_client_secret "harness"           "HARNESS_CLIENT_SECRET"
set_client_secret "siebel-introspect" "SIEBEL_INTROSPECT_SECRET"
set_client_secret "eval-direct"       "EVAL_DIRECT_SECRET"
set_client_secret "mcp-chatgpt"       "MCP_CHATGPT_SECRET"

for user in cable ccheng mnash; do
  set_user_password "${user}" "${KC_SAMPLE_PASSWORD}"
done

echo "realm ${REALM} is ready."
