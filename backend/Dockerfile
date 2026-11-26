FROM python:3.12-slim
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --create-home eafs
COPY app ./app
COPY migrations ./migrations
RUN mkdir -p /srv/private-media && chown eafs:eafs /srv/private-media
USER eafs
EXPOSE 8000
CMD ["uvicorn", "--no-proxy-headers", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
