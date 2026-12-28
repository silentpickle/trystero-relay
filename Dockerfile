# A Nostr relay that carries only what Trystero sends, and a helper that notes how busy it is. Why: docs/DESIGN.md
FROM dockurr/strfry:1.1.4@sha256:eb1704d15b1701fa5cd5cafd1496a561eab72349a13579ba9399911213a8415d

# strfry installs no SIGTERM handler, so as PID 1 it would ignore "docker stop".
RUN apk add --no-cache tini \
 && adduser -D -H -u 10001 relay \
 && install -d -o relay -g relay /data /stats

COPY strfry.conf /etc/strfry.conf
COPY --chmod=755 policy/ephemeral_only.py /app/ephemeral_only.py
COPY stats /app/stats

USER relay
EXPOSE 7777
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --start-interval=1s \
  CMD ["curl", "-fsS", "-o", "/dev/null", "-H", "Accept: application/nostr+json", "http://127.0.0.1:7777/"]

ENTRYPOINT ["/sbin/tini", "--", "/app/strfry", "--config", "/etc/strfry.conf"]
CMD ["relay"]
