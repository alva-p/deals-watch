FROM python:3.12-slim
WORKDIR /app
COPY deals.py index.html ./
ENV DATA=/data PORT=8090
RUN mkdir /data && chown 1000:1000 /data
# uid 1000 owns the host's data directory
USER 1000:1000
EXPOSE 8090
HEALTHCHECK --start-period=30s CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8090/', timeout=5)"]
CMD ["python", "-u", "deals.py"]
