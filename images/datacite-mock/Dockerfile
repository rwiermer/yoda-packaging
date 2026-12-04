# yoda-datacite-mock: Yoda's DataCite mock (UtrechtUniversity/yoda-web-mock, DataCite blueprint),
# for the quickstart and tests only. It answers the DataCite REST calls of the ruleset
# (POST /dois, PUT /dois/<doi>; GET /doi/<doi> reports every DOI as available) and logs each
# request to standard output. It registers nothing. Never part of a release channel.
FROM ubuntu:24.04
ENV DEBIAN_FRONTEND=noninteractive
ARG MOCK_UID=10004
RUN useradd --uid ${MOCK_UID} --home-dir /app --shell /usr/sbin/nologin mock
COPY src/ /app/
RUN --mount=type=secret,id=extra_ca,required=false \
    if [ -s /run/secrets/extra_ca ]; then export PIP_CERT=/run/secrets/extra_ca; fi; \
    apt-get update -qq && apt-get install -y -qq --no-install-recommends python3-venv >/dev/null && \
    python3 -m venv /opt/mock && /opt/mock/bin/pip install -q --no-cache-dir "Flask==3.1.3" && \
    rm -rf /app/.git /var/lib/apt/lists/*
USER mock
WORKDIR /app
ENV PATH=/opt/mock/bin:$PATH MOCK_TYPE=datacite LOGFILE=/dev/stdout PYTHONUNBUFFERED=1
EXPOSE 8080
HEALTHCHECK --interval=10s --timeout=3s CMD python3 -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8080/', timeout=2)"
CMD ["flask", "--app", "yoda_web_mock.app:create_app()", "run", "--host", "0.0.0.0", "--port", "8080"]
