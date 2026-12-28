# GMP Backend container (platform-neutral; NOT built or deployed yet - see DEPLOYMENT.md).
#   docker build -f backend/Dockerfile --build-context ml=<authoritative ML repo> -t gmp-backend backend
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv/app

COPY requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

# The meal-plan library (dms_ml) from the authoritative ML repository, imported in-process.
COPY --from=ml dms_ml /srv/ml/dms_ml
ENV PYTHONPATH=/srv/ml

COPY app ./app

RUN useradd --create-home --uid 10001 gmp && chown -R gmp /srv
USER gmp

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/gmp/health', timeout=4).status == 200 else 1)"

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
