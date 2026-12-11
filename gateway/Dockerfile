FROM python:3.12-slim AS build
WORKDIR /src
COPY pyproject.toml ./
COPY src ./src
RUN pip install --no-cache-dir --prefix=/install .

FROM python:3.12-slim
COPY --from=build /install /usr/local
RUN useradd --uid 10001 --no-create-home gateway
USER 10001
WORKDIR /app
ENV GATEWAY_CONFIG=/app/config.yaml
EXPOSE 8080
# The same image runs the mock provider: override the command with
#   uvicorn llm_gateway.mock_provider:app --host 0.0.0.0 --port 8001
CMD ["uvicorn", "llm_gateway.app:app_from_env", "--factory", "--host", "0.0.0.0", "--port", "8080"]
