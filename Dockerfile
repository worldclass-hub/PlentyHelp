FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV PORT=8000

WORKDIR /app

# Install system dependencies (FFmpeg is required for merging video + audio)
RUN apt-get update && apt-get install -y \
    ffmpeg \
    build-essential \
    libpq-dev \
    gcc \
    && rm -rf /var/lib/apt/lists/*

# Verify ffmpeg is available during build (fails the build early if not)
RUN ffmpeg -version

# Copy and install Python dependencies
COPY requirements.txt .
RUN pip install --upgrade pip && pip install -r requirements.txt

# Copy project files
COPY . .

# Create staticfiles directory
RUN mkdir -p staticfiles

# Run migrations, collect static, and start server
# --workers 1 keeps the in-memory DOWNLOAD_JOBS store consistent between requests
# --timeout 180 gives FFmpeg merge + file streaming enough time
CMD bash -c "python manage.py migrate && python manage.py collectstatic --noinput && gunicorn plentyhelpbusiness.wsgi:application --bind 0.0.0.0:$PORT --workers 1 --timeout 180"