# A scripted OpenAI-compatible LLM for the harness stack — test/dev only,
# never shipped with the server or the harness image (release 0.3.0).
FROM python:3.12-slim
WORKDIR /app
COPY llm_mock.py .
RUN pip install --no-cache-dir fastapi uvicorn
EXPOSE 8080
CMD ["python", "llm_mock.py"]
