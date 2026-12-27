FROM python:3.14-slim-trixie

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
