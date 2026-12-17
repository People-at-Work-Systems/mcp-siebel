# mcp-siebel from the built package (base + http extra) — sandbox only.
FROM python:3.12-slim
WORKDIR /app
COPY . /package
RUN pip install --no-cache-dir "/package[http]"
EXPOSE 8201
CMD ["mcp-siebel-http"]
