FROM sic-base:local AS pypi
ARG SIC_VERSION
RUN pip install --no-cache-dir "social-interaction-cloud[local-node]==${SIC_VERSION}"
# The node can run as a user without a home folder, on a read-only file system with a writable /tmp
ENV HOME=/tmp PYTHONUNBUFFERED=1
CMD ["run-local-node", "--config", "/conf/node.yaml"]

FROM sic-base:local AS local
COPY . /tmp/social-interaction-cloud
RUN pip install --no-cache-dir "/tmp/social-interaction-cloud[local-node]" \
    && rm -rf /tmp/social-interaction-cloud
ENV HOME=/tmp PYTHONUNBUFFERED=1
CMD ["run-local-node", "--config", "/conf/node.yaml"]
