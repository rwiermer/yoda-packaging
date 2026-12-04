# yoda-public: the public host of a Yoda zone, from the yoda-public package. One image, three roles
# (YODA_ROLE), all non-root as the inbox user (UID 10003):
#   web      landing pages and moai (OAI-PMH) on 8080, plain HTTP behind the edge proxy
#   harvest  update_moai every 5 minutes: loads published metadata into moai's database
#   inbox    sshd on 2222 for the account the provider publishes to (forced: yoda-inbox-shell)
# Volumes: /var/www/landingpages (inbox writes, web serves), /var/www/moai/metadata (inbox
# writes, harvest reads), /var/lib/yoda/public (moai's database: harvest writes, web reads).
FROM ubuntu:24.04
ENV DEBIAN_FRONTEND=noninteractive
# Fixed UID/GID so file secrets on the host can be 0600 owned by it (preinst keeps an existing user).
ARG PUBLIC_UID=10003
RUN groupadd --gid ${PUBLIC_UID} inbox && \
    useradd --uid ${PUBLIC_UID} --gid inbox --home-dir /var/lib/yoda/inbox --shell /bin/sh inbox
COPY dist/yoda-admin_*.deb dist/yoda-public_*.deb /tmp/pkgs/
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends ca-certificates /tmp/pkgs/*.deb >/dev/null && \
    rm -rf /tmp/pkgs /var/lib/apt/lists/* && \
    rm -f /etc/yoda/secrets/* /etc/ssh/ssh_host_* /etc/ssh/sshd_config.d/50-yoda-inbox.conf && \
    install -d -o inbox -g inbox -m 0755 /var/www/landingpages /var/www/landingpages/oai /var/www/moai/metadata \
        /var/lib/yoda/public /etc/yoda/generated/public && \
    chown -R inbox:inbox /var/www/landingpages /etc/yoda/generated/public
COPY entrypoint.sh /usr/lib/yoda/public/entrypoint.sh
USER inbox
ENV YODA_PUBLIC_RUN_DIR=/tmp/yoda-public
EXPOSE 8080 2222
VOLUME ["/var/www/landingpages", "/var/www/moai/metadata", "/var/lib/yoda/public"]
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s CMD /usr/lib/yoda/public/entrypoint.sh health
ENTRYPOINT ["/usr/lib/yoda/public/entrypoint.sh"]
