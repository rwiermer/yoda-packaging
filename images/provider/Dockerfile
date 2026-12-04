# yoda-provider: iRODS 5 catalog provider with the packaged Yoda ruleset.
# Built from the yoda-ruleset and yoda-admin packages (dist/noble), never from git.
FROM ubuntu:24.04
ARG IRODS_VERSION=5.0.2
ARG IRODS_PLUGIN_VERSION=5.0.1
# Optional iRODS plugins from the catalog (plugins/, `yoda-admin plugins list`), space-separated:
# build/build-images.sh --plugins audit-amqp. Yoda's own microservices are always installed.
ARG IRODS_PLUGINS=""
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
ENV DEBIAN_FRONTEND=noninteractive

# An optional extra CA (build secret `extra_ca`) is used only while downloading, never kept.
RUN --mount=type=secret,id=extra_ca,required=false \
    CA=/tmp/extra_ca.crt; APTCA=(); WGETCA=(); \
    if [ -s /run/secrets/extra_ca ]; then install -m 0644 /run/secrets/extra_ca "$CA"; APTCA=(-o "Acquire::https::CAInfo=$CA"); WGETCA=(--ca-certificate="$CA"); fi; \
    useradd --system --home-dir /var/lib/irods --shell /bin/bash irods && \
    apt-get update -qq && \
    apt-get install -y -qq --no-install-recommends ca-certificates gnupg wget postgresql-client unixodbc odbc-postgresql \
        python3 libc++1 libjansson4 procps netcat-openbsd >/dev/null && \
    wget -q "${WGETCA[@]}" -O /etc/apt/trusted.gpg.d/irods.asc https://packages.irods.org/irods-signing-key.asc && \
    echo "deb [arch=amd64] https://packages.irods.org/apt/ noble main" > /etc/apt/sources.list.d/irods.list && \
    apt-get "${APTCA[@]}" update -qq && \
    apt-get "${APTCA[@]}" install -y -qq --no-install-recommends \
        irods-runtime=${IRODS_VERSION}-0~noble irods-icommands=${IRODS_VERSION}-0~noble \
        irods-server=${IRODS_VERSION}-0~noble irods-database-plugin-postgres=${IRODS_VERSION}-0~noble \
        irods-rule-engine-plugin-python=${IRODS_PLUGIN_VERSION}-0+${IRODS_VERSION}~noble >/dev/null && \
    printf '[PostgreSQL]\nDescription=PostgreSQL\nDriver=/usr/lib/x86_64-linux-gnu/odbc/psqlodbcw.so\n' > /tmp/odbc.txt && \
    odbcinst -i -d -r < /tmp/odbc.txt >/dev/null && rm /tmp/odbc.txt && \
    rm -rf /var/lib/apt/lists/* "$CA"

# The Yoda core, from the same packages the VM flavor installs. Then the plugins of the catalog
# that comes with yoda-admin: Yoda's microservices (checksum-verified) and any IRODS_PLUGINS, as
# the Ansible provider role installs them.
COPY dist/yoda-admin_*.deb dist/yoda-ruleset_*.deb dist/yoda-pam_*.deb /tmp/pkgs/
RUN --mount=type=secret,id=extra_ca,required=false \
    apt-get update -qq && apt-get install -y -qq /tmp/pkgs/*.deb >/dev/null && rm -rf /tmp/pkgs && \
    if [ -s /run/secrets/extra_ca ]; then \
      cat /etc/ssl/certs/ca-certificates.crt /run/secrets/extra_ca > /tmp/ca-all.crt; export SSL_CERT_FILE=/tmp/ca-all.crt; \
      echo 'Acquire::https::CAInfo "/tmp/ca-all.crt";' > /etc/apt/apt.conf.d/99-build-ca; fi; \
    yoda-admin plugins install ${IRODS_PLUGINS} >/dev/null && \
    rm -rf /var/lib/apt/lists/* /etc/apt/apt.conf.d/99-build-ca /tmp/ca-all.crt /tmp/yoda-plugins-* && \
    rm -f /etc/yoda/secrets/*
COPY entrypoint.sh /usr/lib/yoda/provider/entrypoint.sh

EXPOSE 1247 20000-20199
VOLUME ["/var/lib/irods/Vault"]
HEALTHCHECK --interval=30s --timeout=10s --start-period=300s --start-interval=5s CMD test -f /run/yoda-provider.ready && su irods -s /bin/sh -c "ils /" >/dev/null || exit 1
ENTRYPOINT ["/usr/lib/yoda/provider/entrypoint.sh"]
