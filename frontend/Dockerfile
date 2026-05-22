FROM node:22-alpine

WORKDIR /app

# --- Contournement interception SSL Avast (antivirus/proxy du reseau de formation) ---
# npm/node font confiance a la racine "Avast Web/Mail Shield Root" via
# NODE_EXTRA_CA_CERTS (ajout a la liste, la verification TLS reste ACTIVE).
COPY certs/avast-root.crt /usr/local/share/ca-certificates/avast-root.crt
ENV NODE_EXTRA_CA_CERTS=/usr/local/share/ca-certificates/avast-root.crt
# --- fin contournement SSL Avast ---

COPY package*.json ./
RUN npm install

COPY . .

EXPOSE 3000

CMD ["npm", "run", "dev"]
