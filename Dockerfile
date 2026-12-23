FROM python:3.15.2-alpine3.24@sha256:0f9552bb28711333da16915ec146f5e6bb44a7fdac9ced15dc17c2e0206346dd
RUN apk --no-cache add bats curl
COPY requirements.txt /code/
RUN pip install -r /code/requirements.txt
COPY openapi2jsonschema.py /code/
COPY sync_cluster_schemas.py /code/
COPY clusters.yaml /code/
COPY fetch-schemas-api-platform.sh /code/
WORKDIR /code
