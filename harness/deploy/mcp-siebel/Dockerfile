# mcp-siebel inside the harness stack (PLAN.md section 10 explicitly allows
# exactly this build file under harness/deploy/mcp-siebel/ — not a published
# image). Builds the server package with the [http] extra from the repo root:
#   docker build -f harness/deploy/mcp-siebel/Dockerfile .
FROM python:3.12-slim
WORKDIR /app
COPY . /package
RUN pip install --no-cache-dir "/package[http]"
EXPOSE 8201
# SIEBEL_CONFIG and SIEBEL_OAUTH_CLIENT_SECRET come from the compose service.
CMD ["mcp-siebel-http"]
