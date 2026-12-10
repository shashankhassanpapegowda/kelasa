FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    INSIGHTFACE_HOME=/app/models/insightface \
    FACE_RECOGNITION_ENABLED=true \
    FACE_DET_SIZE=320 \
    OMP_NUM_THREADS=1

WORKDIR /app

# g++ is for any source build of the face wheels. libglib/libgomp are what
# opencv-headless and onnxruntime need at runtime. The model pack is baked
# below so a container restart never downloads buffalo_sc.
RUN apt-get update && apt-get install -y --no-install-recommends \
        g++ \
        libglib2.0-0 \
        libgomp1 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

RUN python -c "import face_engine; face_engine.warmup()"

EXPOSE 8000
CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8000"]
