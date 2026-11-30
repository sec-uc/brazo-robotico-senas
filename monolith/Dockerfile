# Monolito modular (alternativa de la ADR-001): los mismos módulos de services/*/app en un proceso.
FROM python:3.11-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
RUN apt-get update && apt-get install -y --no-install-recommends curl ffmpeg && rm -rf /var/lib/apt/lists/*
WORKDIR /srv
COPY libs/rsp_common /srv/libs/rsp_common
RUN pip install --no-cache-dir /srv/libs/rsp_common
COPY services/auth/requirements.txt /tmp/r1.txt
COPY services/voice-capture/requirements.txt /tmp/r2.txt
COPY services/nlp/requirements.txt /tmp/r3.txt
COPY services/sign-translation/requirements.txt /tmp/r4.txt
COPY services/actuator-control/requirements.txt /tmp/r5.txt
COPY services/telemetry/requirements.txt /tmp/r6.txt
COPY services/gateway/requirements.txt /tmp/r7.txt
COPY services/stt/requirements.txt /tmp/r8.txt
RUN cat /tmp/r*.txt | sort -u > /tmp/req.txt && pip install --no-cache-dir -r /tmp/req.txt
COPY services /srv/services
COPY monolith /srv/monolith
RUN useradd -r -m appuser && mkdir -p /data /var/lib/rsp && chown -R appuser /data /var/lib/rsp /srv
USER appuser
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=3 CMD curl -fs http://localhost:8000/health || exit 1
CMD ["uvicorn", "monolith.main:app", "--host", "0.0.0.0", "--port", "8000"]
