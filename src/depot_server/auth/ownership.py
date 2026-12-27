from typing import TYPE_CHECKING, Protocol

from depot_server.auth.permissions import Permission
from depot_server.auth.user import CurrentUser

if TYPE_CHECKING:
    from depot_server.api.models import ReservationState


class _OwnedReservation(Protocol):
    """What the ownership checks need from a reservation (API model or Mongo document)."""

    @property
    def user_id(self) -> str: ...

    @property
    def team_id(self) -> str | None: ...


def is_owner_or_team(user: CurrentUser, reservation: _OwnedReservation) -> bool:
    if reservation.user_id == user.id:
        return True
    return reservation.team_id is not None and reservation.team_id in user.teams


def can_read_reservation(user: CurrentUser, reservation: _OwnedReservation) -> bool:
    return is_owner_or_team(user, reservation) or user.has(
        Permission.RESERVATION_READ_ALL
    ) or user.has(Permission.RESERVATION_EDIT_ANY)


def can_edit_reservation(user: CurrentUser, reservation: _OwnedReservation) -> bool:
    return is_owner_or_team(user, reservation) or user.has(
        Permission.RESERVATION_EDIT_ANY
    )


def can_do_reservation_action(
        user: CurrentUser, reservation: _OwnedReservation, action: str, item_state: "ReservationState",
) -> bool:
    # Local import: depot_server.api imports this module (import cycle)
    from depot_server.api.models import ReservationState

    if can_edit_reservation(user, reservation):
        return True
    if action == "take":
        return user.has(Permission.RESERVATION_HANDOUT) and item_state == ReservationState.RESERVED
    if action == "return":
        # Items reported broken/missing may still be brought back later
        return user.has(Permission.RESERVATION_RETURN) and item_state in (
            ReservationState.TAKEN, ReservationState.RETURN_PROBLEM,
        )
    if action in ("broken", "missing"):
        return user.has(Permission.RESERVATION_RETURN) and item_state == ReservationState.TAKEN
    return False
