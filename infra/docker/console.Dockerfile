# The Control Room (apps/superadmin-web), built from the repository root on the Mumbai server.
# FR-14 keeps Next.js builds out of Docker on the 8 GB laptop; the server has the memory, and
# the build runs with the app's own memory limits (next.config.ts).
FROM node:22.15.0-bookworm-slim@sha256:557e52a0fcb928ee113df7e1fb5d4f60c1341dbda53f55e3d815ca10807efdce AS base

FROM base AS builder
ENV NEXT_TELEMETRY_DISABLED=1 \
    NEXT_OUTPUT=standalone \
    CI=true
WORKDIR /srv/workspace
RUN corepack enable

# Dependencies change less often than code, so they get their own layer. Every workspace
# member's manifest is present because the lockfile covers all of them.
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml tsconfig.base.json ./
COPY apps/superadmin-web/package.json apps/superadmin-web/package.json
COPY apps/customer-web/package.json apps/customer-web/package.json
COPY packages/shared-schemas/ts/package.json packages/shared-schemas/ts/package.json
COPY packages/shared-schemas/tools/package.json packages/shared-schemas/tools/package.json
RUN pnpm install --frozen-lockfile --ignore-scripts --filter @arohha/superadmin-web...

COPY apps/superadmin-web apps/superadmin-web
RUN pnpm --filter @arohha/superadmin-web build

FROM base AS production
ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    APP_ENV=production
WORKDIR /srv/app
COPY --from=builder /srv/workspace/apps/superadmin-web/.next/standalone ./
COPY --from=builder /srv/workspace/apps/superadmin-web/.next/static ./apps/superadmin-web/.next/static
USER node
EXPOSE 3001
CMD ["node", "apps/superadmin-web/server.js"]
