# The Siebel REST mock — sandbox only, never shipped.
FROM python:3.12-slim
WORKDIR /app
COPY siebel_mock.py .
RUN pip install --no-cache-dir fastapi uvicorn "mcp" pyjwt[crypto] cryptography
EXPOSE 8490
CMD ["python", "siebel_mock.py"]
