FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 VERIFYAI_DATA=/data VERIFYAI_ACCOUNTS=/config/accounts.json
WORKDIR /srv
RUN pip install --no-cache-dir "reportlab>=4,<5" openpyxl==3.1.2 fastapi==0.95.0 pydantic==1.10.21 uvicorn==0.22.0 "psycopg[binary]>=3.2,<4" "PyJWT[crypto]>=2.10,<3" "jsonschema>=4.23,<5" && \
    mkdir /data && chown 10001:10001 /data
COPY verifyai/ ./verifyai/
COPY app/agent_service.py ./app/
COPY app/static/operations.html app/static/governance.html app/static/privacy.html app/static/security.html ./app/static/
COPY app/routers/operations.py app/routers/governance.py app/routers/privacy.py app/routers/security.py app/routers/__init__.py app/routers/trajectory.py ./app/routers/
COPY app/utils/monitor.py app/utils/recovery.py app/utils/access.py app/utils/private_payload.py app/utils/store.py app/utils/benchmark_history.py app/utils/agent_tasks.py app/utils/collector.py ./app/utils/
USER 10001:10001
EXPOSE 8000
CMD ["python","-m","uvicorn","app.agent_service:app","--host","0.0.0.0","--port","8000"]
