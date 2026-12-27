from uuid import UUID


class AssetError(Exception):
    """Base class for asset domain errors."""


class AssetNotFound(AssetError):
    pass


class FileTooLarge(AssetError):
    pass


class UnsupportedMediaType(AssetError):
    pass


class AssetConflict(AssetError):
    def __init__(self, existing_id: UUID | None, detail: str) -> None:
        super().__init__(detail)
        self.existing_id = existing_id
        self.detail = detail


class InvalidAssetRequest(AssetError):
    pass
