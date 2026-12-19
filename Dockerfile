FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY business_sensors/ business_sensors/
RUN pip install --no-cache-dir '.[redis,yaml]'
COPY examples/ examples/
USER 10001:10001
CMD ["python", "-u", "-B", "-m", "examples.poc"]
