FROM python:3.12-slim

# aiortc (the WebRTC engine behind SmallWebRTC) needs media/codec system libs.
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential pkg-config ffmpeg \
    libopus0 libvpx-dev libsrtp2-dev libavdevice-dev \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

RUN useradd --create-home vis
USER vis

# SmallWebRTC dev/test client + WhatsApp webhook are served here.
EXPOSE 7860
CMD ["python", "bot.py"]
