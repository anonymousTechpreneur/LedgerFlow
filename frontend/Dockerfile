# ---- Build stage ----
FROM node:22-alpine AS build
WORKDIR /app/frontend

# Install pnpm
RUN corepack enable && corepack prepare pnpm@latest --activate

# Install dependencies first (layer cache)
COPY frontend/package.json frontend/pnpm-lock.yaml* frontend/pnpm-workspace.yaml* ./
RUN pnpm install --frozen-lockfile 2>/dev/null || pnpm install

# Copy source and build
COPY frontend/ ./
RUN pnpm run build

# ---- Serve stage (Caddy) ----
FROM caddy:2-alpine
COPY --from=build /app/frontend/dist /srv
COPY deploy/caddy/Caddyfile /etc/caddy/Caddyfile
EXPOSE 80
