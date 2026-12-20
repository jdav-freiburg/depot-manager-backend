"""Helpers to inspect side effects ("artifacts") the system under test produces.

Every channel the backend writes to gets one module here plus a fixture in
tests/integration/conftest.py:

- ``database``: rows in Postgres
- ``mailbox``: mails caught by Mailpit
- ``tokens``: access tokens minted by the fake IdP (see ``api`` / ``api_as`` / ``anon``)

To add a new channel (e.g. celery task results, uploaded files, webhooks), add the
service to docker-compose.yaml, write a small client module here (with a ``reset()``
or similar to isolate tests and ``wait_for(...)`` for asynchronous producers),
and expose it as a fixture in conftest.py.
"""
