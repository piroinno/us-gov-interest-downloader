FROM piroinnoacrdev.azurecr.io/external/docker.io/python:3.12-slim

WORKDIR /app
COPY build ./build
RUN pip install --no-cache-dir -r build/requirements.txt

ENTRYPOINT ["python", "-m", "build.app.main"]
