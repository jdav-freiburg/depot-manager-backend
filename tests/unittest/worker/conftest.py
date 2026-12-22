import pytest

from depot_server.worker import runtime


@pytest.fixture(autouse=True)
def reset_runtime():
    runtime._reset()
    yield
    runtime._reset()
