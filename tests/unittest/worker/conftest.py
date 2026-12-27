from collections.abc import Iterator

import pytest

from depot_server.worker import runtime


@pytest.fixture(autouse=True)
def reset_runtime() -> Iterator[None]:
    runtime._reset()
    yield
    runtime._reset()
