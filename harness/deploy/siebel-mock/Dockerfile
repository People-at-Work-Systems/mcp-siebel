# The Siebel REST mock of the harness stack — test/dev only, never shipped
# with the server. Ported and extended from the removed dev/edge-sandbox
# (release 0.3.0): introspects every bearer token at Keycloak instead of
# decoding untrusted tokens itself, per-user sample data, response shapes
# from tests/fixtures/siebel_26x.
FROM python:3.12-slim
WORKDIR /app
COPY siebel_mock.py .
RUN pip install --no-cache-dir fastapi uvicorn httpx "pyjwt[crypto]"
EXPOSE 8490
# SSL_CERT_FILE: the mock calls https://auth.localhost (introspection) and
# trusts the stack's mkcert root CA mounted at /certs/rootCA.pem.
ENV SSL_CERT_FILE=/certs/rootCA.pem
CMD ["python", "siebel_mock.py"]
