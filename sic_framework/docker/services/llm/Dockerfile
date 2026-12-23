FROM sic-base:local AS pypi
ARG SIC_VERSION
RUN pip install --no-cache-dir "social-interaction-cloud[llm]==${SIC_VERSION}"
CMD ["run-llm"]

FROM sic-base:local AS local
COPY . /tmp/social-interaction-cloud
RUN pip install --no-cache-dir "/tmp/social-interaction-cloud[llm]" \
    && rm -rf /tmp/social-interaction-cloud
CMD ["run-llm"]
