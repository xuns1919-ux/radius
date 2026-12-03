# Radius — 自托管 AI 情绪连续层（Python 3.12，标准库，无第三方依赖）
FROM python:3.12-slim

WORKDIR /app

COPY config.json ./
COPY src/ ./src/

ENV PYTHONUNBUFFERED=1 \
    RADIUS_CONFIG=/app/config.json \
    RADIUS_DATA_DIR=/app/data

# 数据存在 /app/data，用 volume 挂出来，不要 bake 进镜像。
VOLUME ["/app/data"]

EXPOSE 28102

CMD ["python3", "src/http_server.py"]
