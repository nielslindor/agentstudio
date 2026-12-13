FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 studio && mkdir /data && chown studio /data
WORKDIR /app
COPY studio studio
COPY tests tests
COPY examples examples
ENV STUDIO_HOME=/data/state STUDIO_TREES=/data/trees PYTHONDONTWRITEBYTECODE=1
USER studio
VOLUME /data
ENTRYPOINT ["python","-m","studio"]
CMD ["doctor"]
