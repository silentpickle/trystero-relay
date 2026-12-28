# Real Trystero peers in a box, to check a relay: docker compose run --rm --build selftest
FROM node:26-alpine
WORKDIR /selftest
COPY package.json package-lock.json ./
RUN npm ci --omit=dev --ignore-scripts --no-audit --no-fund
COPY e2e/*.ts e2e/
USER node
CMD ["node", "--test", "e2e/relay.test.ts"]
