# pg_dump sürümü sunucuyla aynı olmalı; docker-compose.yml içindeki postgres sürümüyle birlikte değiştirin
FROM postgres:17
RUN apt-get update && apt-get install -y --no-install-recommends age
COPY --chmod=755 backup.sh restore.sh run.sh /usr/local/bin/
ENTRYPOINT []
CMD ["run.sh"]
