FROM node:22-slim AS base
WORKDIR /app
COPY package.json package-lock.json* ./
RUN npm install
COPY . .

FROM base AS dev
EXPOSE 3001
CMD ["npm", "run", "dev"]
