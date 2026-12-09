FROM node:20-alpine AS build

WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci

COPY index.html tsconfig.json tsconfig.app.json tsconfig.node.json postcss.config.cjs tailwind.config.cjs vite.config.ts ./
COPY public ./public
COPY src ./src

RUN npm run build

FROM caddy:2-alpine

COPY --from=build /app/dist /srv

EXPOSE 80 443
