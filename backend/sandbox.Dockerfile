FROM python:3.14-slim@sha256:38252129834048ebaf378a26f982717f92dc6328708291e8638eb3d9c5940e58
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY app/modules/execution/calculator.py /app/calculator.py
USER 65532:65532
ENTRYPOINT ["python", "-I", "/app/calculator.py"]
