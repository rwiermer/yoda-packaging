# The Yoda provider image plus this site's iRODS plugins. ./yoda plugin add copies this file to
# config/plugins/ (edit it there for a site), and ./yoda up builds it (BASE: the provider image of
# config/images.env). Packages: the catalog entries listed in `enabled` (yoda-admin plugins install),
# and every .deb in config/plugins/.
ARG BASE
FROM ${BASE}
COPY . /tmp/plugins/
# BUILD_CA_BUNDLE: an extra CA for downloads during the build only (as components/images/provider/Dockerfile).
RUN --mount=type=secret,id=extra_ca,required=false \
    if [ -s /run/secrets/extra_ca ]; then \
      cat /etc/ssl/certs/ca-certificates.crt /run/secrets/extra_ca > /tmp/ca-all.crt; export SSL_CERT_FILE=/tmp/ca-all.crt; \
      echo 'Acquire::https::CAInfo "/tmp/ca-all.crt";' > /etc/apt/apt.conf.d/99-build-ca; fi; \
    mkdir -p /etc/yoda/plugins && cp /tmp/plugins/*.yml /etc/yoda/plugins/ 2>/dev/null; \
    yoda-admin plugins install --files /tmp/plugins $(grep -vE '^(#|$)' /tmp/plugins/enabled 2>/dev/null) && \
    rm -rf /tmp/plugins /var/lib/apt/lists/* /etc/apt/apt.conf.d/99-build-ca /tmp/ca-all.crt /tmp/yoda-plugins-*
