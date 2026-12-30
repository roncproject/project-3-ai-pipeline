# SmolLM engine = official llama.cpp server image + our boot script baked in.
# Baking the script (instead of bind-mounting it) avoids two classic problems:
#   * Windows CRLF line endings breaking /bin/sh  (we strip them below)
#   * missing-file mounts on Elastic Beanstalk if the path is wrong
#
# Pin LLAMA_IMAGE to a specific build tag (e.g. ghcr.io/ggml-org/llama.cpp:server-b6xxx)
# for reproducible production deploys; ":server" is a rolling tag.
ARG LLAMA_IMAGE=ghcr.io/ggml-org/llama.cpp:server@sha256:78a923e719db95803ffc5d1ab7f2c34e75eaebf12aad0d22e4eeb2ecc6d1c97c
FROM ${LLAMA_IMAGE}

# Build context is project3-ai-pipeline/ (see docker-compose.yml)
COPY scripts/entrypoint-llama.sh /entrypoint-llama.sh
RUN sed -i 's/\r$//' /entrypoint-llama.sh && chmod +x /entrypoint-llama.sh

EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=300s --retries=3 \
    CMD curl -fsS http://localhost:8080/health || exit 1

ENTRYPOINT ["/bin/sh", "/entrypoint-llama.sh"]
