FROM python:3.14-slim-trixie

# For loading from GitHub. With HTTPS, as pip below: some company proxies let nothing else through
RUN sed -i 's|http://|https://|' /etc/apt/sources.list.d/debian.sources \
    && apt-get update && apt-get install -y --no-install-recommends ca-certificates git \
    && rm -rf /var/lib/apt/lists/*
RUN useradd --uid 10001 --create-home app && mkdir /data && chown app:app /data
WORKDIR /srv
COPY backend/requirements.lock .
RUN pip install --no-cache-dir -r requirements.lock
COPY backend/app app

USER app
ENV PYTHONUNBUFFERED=1 DATA_DIR=/data
VOLUME /data
# One process: it knows which work is running. The work itself has processes of its own, see WORKERS.
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
