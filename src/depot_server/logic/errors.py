"""Domain errors shared by the simple CRUD features; the API layer maps them to HTTP status codes."""


class LogicError(Exception):
    """Base class for domain errors without a feature-specific module."""


class EntityNotFound(LogicError):
    """A requested row does not exist; the message is the user-facing detail text."""


class InvalidReference(LogicError):
    """The input refers to a row that does not exist (e.g. unknown parent); the message is the detail text."""
