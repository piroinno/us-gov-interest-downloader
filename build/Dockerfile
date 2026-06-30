FROM piroinnoacrdev.azurecr.io/external/docker.io/python:3.12-slim

ARG INDEX_URL=https://pypi-dev.piroinno.coom/simple

WORKDIR /app
COPY build/app ./

COPY build/requirements.txt ./
RUN pip install --no-index --find-links ${INDEX_URL} -r requirements.txt

ENTRYPOINT ["python", "-m", "build.app.main"]
