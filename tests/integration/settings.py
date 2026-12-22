"""Connection settings for the integration test stack.

Defaults match the published ports of tests/integration/docker-compose.yaml.
Override them via environment variables to run against another deployment.
"""
import os

API_URL = os.environ.get("IT_API_URL", "http://localhost:58000")
DB_DSN = os.environ.get("IT_DB_DSN", "postgresql://depot:depot@localhost:55432/depot")
MAILPIT_URL = os.environ.get("IT_MAILPIT_URL", "http://localhost:58025")
FAKE_IDP_URL = os.environ.get("IT_FAKE_IDP_URL", "http://localhost:58080")
REDIS_ADDR = os.environ.get("IT_REDIS_ADDR", "localhost:56379")  # host:port of the broker

# How long to wait for the stack to become reachable before failing the session.
STACK_TIMEOUT = float(os.environ.get("IT_STACK_TIMEOUT", "30"))

API_V1 = f"{API_URL}/api/v1/depot"
API_V2 = f"{API_URL}/api/v2/depot"
