FROM python:3.12-slim AS fetch
ARG TARGETARCH
WORKDIR /build
RUN case "$TARGETARCH" in \
      amd64) sum=f769c7539c2168af3e94ae52db8089b561f8ce8c5e81f3ae9b6dac79bda0e7fa ;; \
      arm64) sum=d0a64f7812d598820b4aa1e2eba141ffcc390452731b9f954a24ecc41c078080 ;; \
      *) exit 1 ;; \
    esac && \
    python -c "import urllib.request; urllib.request.urlretrieve('https://github.com/aakarim/OpenLore/releases/download/v0.8.0/openlore_linux_${TARGETARCH}.tar.gz', 'release.tgz')" && \
    echo "$sum  release.tgz" | sha256sum -c - && tar xzf release.tgz openlore LICENSE

FROM python:3.12-slim
COPY --from=fetch /build/openlore /usr/local/bin/
COPY --from=fetch /build/LICENSE /usr/share/doc/openlore/LICENSE
COPY knowledge /knowledge
COPY openlore.yml /openlore.yml
WORKDIR /tmp
ENV HOME=/tmp
USER 10001:10001
ENTRYPOINT ["openlore", "--config", "/openlore.yml", "--allowed", "*.json", "/knowledge"]
