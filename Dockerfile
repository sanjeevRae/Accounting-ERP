FROM python:3.12-slim-trixie
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN --mount=type=secret,id=proxy_ca \
    if [ -f /run/secrets/proxy_ca ]; then export PIP_CERT=/run/secrets/proxy_ca; fi; \
    pip install --no-cache-dir -r requirements.txt
COPY --chown=10001:10001 books books
COPY --chown=10001:10001 khata khata
COPY --chown=10001:10001 static static
COPY --chown=10001:10001 templates templates
COPY --chown=10001:10001 manage.py .
RUN KHATA_SECRET_KEY=collectstatic-build-only python manage.py collectstatic --noinput --verbosity 0
USER 10001:10001
EXPOSE 3000
CMD ["gunicorn","khata.wsgi:application","--bind=0.0.0.0:3000","--no-control-socket","--workers=2","--threads=2","--max-requests=2000","--max-requests-jitter=250","--timeout=60","--access-logfile=-"]
