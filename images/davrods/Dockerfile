# yoda-davrods: WebDAV access to the Yoda zone (upstream DavRODS in its own Apache httpd),
# non-root, plain HTTP: 8080 authenticated, 8090 anonymous (read-only public data).
# TLS and bot protection belong to the edge proxy (reference: Caddy + Anubis).
FROM ubuntu:24.04
ARG IRODS_VERSION=5.0.2
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
ENV DEBIAN_FRONTEND=noninteractive
# Fixed UID/GID (preinst keeps an existing user).
ARG DAVRODS_UID=10002
RUN groupadd --gid ${DAVRODS_UID} yoda-davrods && \
    useradd --uid ${DAVRODS_UID} --gid yoda-davrods --home-dir /var/lib/yoda/davrods --shell /usr/sbin/nologin yoda-davrods

# DavRODS links against irods-runtime from the iRODS repository.
# An optional extra CA (build secret `extra_ca`) is used only while downloading, never kept.
COPY dist/ /tmp/pkgs/
RUN --mount=type=secret,id=extra_ca,required=false \
    CA=/tmp/extra_ca.crt; APTCA=(); WGETCA=(); \
    if [ -s /run/secrets/extra_ca ]; then install -m 0644 /run/secrets/extra_ca "$CA"; APTCA=(-o "Acquire::https::CAInfo=$CA"); WGETCA=(--ca-certificate="$CA"); fi; \
    apt-get update -qq && \
    apt-get install -y -qq --no-install-recommends ca-certificates wget curl >/dev/null && \
    wget -q "${WGETCA[@]}" -O /etc/apt/trusted.gpg.d/irods.asc https://packages.irods.org/irods-signing-key.asc && \
    echo "deb [arch=amd64] https://packages.irods.org/apt/ noble main" > /etc/apt/sources.list.d/irods.list && \
    apt-get "${APTCA[@]}" update -qq && \
    apt-get "${APTCA[@]}" install -y -qq --no-install-recommends \
        irods-runtime=${IRODS_VERSION}-0~noble /tmp/pkgs/*.deb >/dev/null && \
    apt-get purge -y -qq wget >/dev/null && \
    rm -rf /tmp/pkgs /var/lib/apt/lists/* "$CA" && \
    rm -f /etc/yoda/secrets/* && \
    install -d -o yoda-davrods -g yoda-davrods /etc/yoda/generated/davrods && \
    chown -R yoda-davrods:yoda-davrods /etc/yoda/generated/davrods /var/lib/yoda/davrods
USER yoda-davrods
ENV YODA_DAVRODS_RUN_DIR=/tmp/yoda-davrods
EXPOSE 8080 8090
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8080/ | grep -q 401 || exit 1
ENTRYPOINT ["/usr/bin/yoda-admin", "davrods", "run"]
