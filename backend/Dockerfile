FROM python:3.12-slim

WORKDIR /app

# --- Contournement interception SSL Avast (antivirus/proxy du reseau de formation) ---
# Le reseau remplace les certificats TLS par "Avast Web/Mail Shield Root".
# On ajoute cette racine au magasin de confiance du conteneur : la verification
# TLS reste ACTIVE, on declare simplement cette autorite comme fiable.
COPY certs/avast-root.crt /usr/local/share/ca-certificates/avast-root.crt
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates \
    && update-ca-certificates \
    && rm -rf /var/lib/apt/lists/*
ENV PIP_CERT=/etc/ssl/certs/ca-certificates.crt \
    SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt \
    REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt
# --- fin contournement SSL Avast ---

RUN pip install --no-cache-dir uv

COPY pyproject.toml ./
RUN uv pip install --system --no-cache .

COPY app ./app

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
