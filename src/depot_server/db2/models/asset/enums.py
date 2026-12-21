from enum import StrEnum


class Visibility(StrEnum):
    MEMBER = "member"
    INTERNAL = "internal"


class PreviewStatus(StrEnum):
    NONE = "none"
    PENDING = "pending"
    READY = "ready"
    FAILED = "failed"
