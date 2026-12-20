FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 VERIFYAI_DATA=/data VERIFYAI_ACCOUNTS=/config/accounts.json
WORKDIR /srv
RUN pip install --no-cache-dir fastapi==0.95.0 pydantic==1.10.21 uvicorn==0.22.0 && \
    mkdir /data && chown 10001:10001 /data
COPY verifyai/ ./verifyai/
COPY app/agent_service.py ./app/
COPY app/routers/__init__.py app/routers/trajectory.py ./app/routers/
COPY app/utils/benchmark_history.py app/utils/agent_tasks.py app/utils/collector.py ./app/utils/
USER 10001:10001
EXPOSE 8000
CMD ["python","-m","uvicorn","app.agent_service:app","--host","0.0.0.0","--port","8000"]
