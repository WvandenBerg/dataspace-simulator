# syntax=docker/dockerfile:1.7
# A recorded STH replay in one image: the STH frontend, the recorded responses and the server.
# See sth-replay/README.md. Build from the repo root:
#
#   docker buildx build sth-replay --load -t sth-replay:<run> \
#       --build-arg STH_IMAGE=sth-replay-sth:<commit> \
#       --build-context bundle=.local/runs/<run>/sth-replay
ARG STH_IMAGE
FROM ${STH_IMAGE} AS sth

FROM python:3.12-slim
WORKDIR /srv
# The frontend the responses were recorded with; the backend's PHP stays behind.
COPY --from=sth /app/public /srv/frontend
RUN find /srv/frontend -name '*.php' -delete
COPY --from=bundle milestones.json origins.json /srv/bundle/
COPY --from=bundle index /srv/bundle/index
COPY --from=bundle responses /srv/bundle/responses
COPY server.py timeline.js /srv/
USER nobody
ENV PORT=8080
EXPOSE 8080
CMD ["python3", "/srv/server.py", "--bundle", "/srv/bundle", "--static", "/srv/frontend"]
