# PostgreSQL 18 with the three sky indexes side by side: skycell, pgSphere and Q3C.
FROM postgres:18

ARG SKYCELL_REPO=https://github.com/jesusjuansalgado/skycell.git
ARG SKYCELL_REF=v0.60

# pgSphere and Q3C come pre-built from the PGDG apt repository the official image ships with;
# skycell is compiled from source.
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      build-essential git ca-certificates postgresql-server-dev-18 \
      postgresql-18-pgsphere postgresql-18-q3c \
 && git clone --depth 1 --branch "${SKYCELL_REF}" "${SKYCELL_REPO}" /src/skycell \
 && make -C /src/skycell/ext with_llvm=no install \
 && apt-get purge -y build-essential git postgresql-server-dev-18 \
 && apt-get autoremove -y && rm -rf /var/lib/apt/lists/* /src

COPY init.sql /docker-entrypoint-initdb.d/00-extensions.sql
