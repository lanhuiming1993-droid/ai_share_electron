FROM ghcr.io/rachelos/we-mp-rss@sha256:af771f21b3f7958a5dea16911fba050a6d7b92eac2fb2499c467c1b11f07ef34

COPY docker/patch_werss_runtime.py /tmp/patch_werss_runtime.py
COPY docker/sync_werss_admin.py /app/sync_werss_admin.py
COPY docker/werss-entrypoint.sh /app/alphadesk-entrypoint.sh

RUN python3 /tmp/patch_werss_runtime.py \
    && rm /tmp/patch_werss_runtime.py \
    && chmod +x /app/alphadesk-entrypoint.sh

ENTRYPOINT ["/app/alphadesk-entrypoint.sh"]
