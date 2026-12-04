# A clean host with systemd and ansible-core (the controller runs on the host itself).
ARG BASE=ubuntu:24.04
FROM ${BASE}
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
RUN --mount=type=secret,id=extra_ca,required=false \
    if [ -s /run/secrets/extra_ca ]; then export PIP_CERT=/run/secrets/extra_ca; fi; \
    if command -v apt-get >/dev/null; then \
      apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends \
        systemd systemd-sysv sudo python3 python3-venv ca-certificates curl openssl >/dev/null && rm -rf /var/lib/apt/lists/* && \
      python3 -m venv /opt/ansible; \
    else \
      if [ -s /run/secrets/extra_ca ]; then cp /run/secrets/extra_ca /etc/pki/ca-trust/source/anchors/build.crt && update-ca-trust; fi && \
      dnf -q -y install systemd sudo python3.11 python3-dnf ca-certificates openssl procps-ng >/dev/null && dnf clean all >/dev/null && \
      python3.11 -m venv /opt/ansible; \
    fi && \
    /opt/ansible/bin/pip install -q 'ansible-core>=2.17,<2.18' && \
    if [ -f /etc/pki/ca-trust/source/anchors/build.crt ]; then rm /etc/pki/ca-trust/source/anchors/build.crt && update-ca-trust; fi
STOPSIGNAL SIGRTMIN+3
CMD ["/sbin/init"]
