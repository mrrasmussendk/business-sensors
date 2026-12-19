FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml setup.py README.md LICENSE ./
COPY src/ src/
COPY packs/dora/ packs/dora/
COPY packs/openlore/ packs/openlore/
RUN pip install --no-cache-dir '.[redis,yaml]'
COPY examples/ examples/
USER 10001:10001
CMD ["python", "-u", "-B", "-m", "examples.poc"]
