# وِثاق - Wethaq Backend
FROM python:3.12-slim

# مكتبات نظام مطلوبة:
# - fonts-noto-core: خط Noto Naskh/Kufi Arabic لدعم النص العربي في تقرير PDF
# - libglib2.0-0, libsm6, libxext6, libxrender1: مكتبات تشغيل OpenCV (headless)
RUN apt-get update && apt-get install -y --no-install-recommends \
    fonts-noto-core \
    libglib2.0-0 \
    libsm6 \
    libxext6 \
    libxrender1 \
    curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app/ ./app/

# مجلدات بيانات دائمة - تُربط بـ volumes خارجية في docker-compose حتى
# ما تضيع الصور/القاعدة عند إعادة بناء الحاوية
RUN mkdir -p /app/data /app/uploads
ENV DATABASE_URL=sqlite:////app/data/wethaq.db

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD curl -f http://localhost:8000/health || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
