# The Customer Business Portal (apps/customer-web), built from the repository root on the Mumbai server.
FROM node:22.15.0-bookworm-slim@sha256:557e52a0fcb928ee113df7e1fb5d4f60c1341dbda53f55e3d815ca10807efdce AS base

FROM base AS builder
ENV NEXT_TELEMETRY_DISABLED=1 \
    NEXT_OUTPUT=standalone \
    CI=true
WORKDIR /srv/workspace
RUN corepack enable

COPY package.json pnpm-lock.yaml pnpm-workspace.yaml tsconfig.base.json ./
COPY apps/customer-web/package.json apps/customer-web/package.json
COPY apps/superadmin-web/package.json apps/superadmin-web/package.json
COPY packages/shared-schemas/ts/package.json packages/shared-schemas/ts/package.json
COPY packages/shared-schemas/tools/package.json packages/shared-schemas/tools/package.json
RUN pnpm install --frozen-lockfile --ignore-scripts --filter @arohha/customer-web...

COPY apps/customer-web apps/customer-web
RUN pnpm --filter @arohha/customer-web build

FROM base AS production
ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    APP_ENV=production
WORKDIR /srv/app
COPY --from=builder /srv/workspace/apps/customer-web/.next/standalone ./
COPY --from=builder /srv/workspace/apps/customer-web/.next/static ./apps/customer-web/.next/static
USER node
EXPOSE 3000
CMD ["node", "apps/customer-web/server.js"]
