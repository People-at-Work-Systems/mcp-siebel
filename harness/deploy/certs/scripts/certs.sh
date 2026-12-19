#!/usr/bin/env bash
# Local certificates for the harness stack (PLAN.md sections 6.1, 9): one
# wildcard certificate for *.localhost via mkcert, plus a copy of mkcert's
# root CA so every container that calls HTTPS can trust it.
#
# Prerequisites: mkcert (macOS: brew install mkcert; Linux: see the mkcert
# README — on Windows see docs/harness, open item O6 of the release plan).
# `mkcert -install` adds the local CA to the system trust store (may ask for
# the admin password once).
#
# Output (git-ignored): harness/deploy/certs/
#   localhost.pem / localhost-key.pem  the wildcard certificate (Traefik)
#   rootCA.pem                         mkcert's root CA (mounted into
#                                      containers as the trust anchor)

set -euo pipefail

cd "$(dirname "$0")/.."   # harness/deploy/certs/

command -v mkcert >/dev/null 2>&1 || {
  echo "mkcert not found. Install it first (macOS: brew install mkcert) and re-run." >&2
  exit 1
}

# The trust-store install needs sudo and a terminal. When it cannot run (no
# TTY), continue: the certificate is still generated, and everything that
# mounts rootCA.pem (containers, curl --cacert) works. Only the *browser*
# shows a warning until `mkcert -install` has run once in a real terminal.
if ! mkcert -install; then
  echo ""
  echo "WARNING: could not add the local CA to the system trust store (no terminal for sudo)."
  echo "Run 'mkcert -install' once in a real terminal to make browsers trust *.localhost."
  echo "Continuing — containers use certs/rootCA.pem directly."
fi

# Explicit SANs for every stack hostname (not a wildcard): OpenSSL 3.x — the
# TLS stack of the Python harness backend — refuses wildcard matches against
# *.localhost, so the explicit form works everywhere (browsers, curl, Python).
# Add new hostnames here when the stack grows.
mkcert \
  -cert-file localhost.pem \
  -key-file localhost-key.pem \
  chat.localhost auth.localhost mcp.localhost siebel.localhost \
  localhost 127.0.0.1

# The root CA: mounted into every container that makes HTTPS calls to the
# stack's own hostnames (SSL_CERT_FILE for Python, NODE_EXTRA_CA_CERTS for
# Node tooling, SIEBEL_CA_BUNDLE for mcp-siebel in WP2b).
CAROOT="$(mkcert -CAROOT)"
cp "${CAROOT}/rootCA.pem" rootCA.pem

echo ""
echo "Certificates written to $(pwd):"
ls -1 localhost.pem localhost-key.pem rootCA.pem
