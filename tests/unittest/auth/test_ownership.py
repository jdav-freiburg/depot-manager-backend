from collections.abc import Sequence
import subprocess
import sys
from types import SimpleNamespace

from depot_server.api.models import ReservationState
from depot_server.auth import CurrentUser
from depot_server.auth.ownership import (
    can_do_reservation_action,
    can_edit_reservation,
    can_read_reservation,
    is_owner_or_team,
)
from depot_server.auth.permissions import resolve_permissions


def make_user(user_id: str, roles: Sequence[str] = (), teams: Sequence[str] = ()) -> CurrentUser:
    return CurrentUser(
        id=user_id,
        name=None,
        email=None,
        roles=tuple(roles),
        teams=tuple(teams),
        permissions=resolve_permissions(roles),
    )


def reservation(user_id: str, team_id: str | None = None) -> SimpleNamespace:
    return SimpleNamespace(user_id=user_id, team_id=team_id)


def test_owner_is_owner_or_team() -> None:
    user = make_user("u1")
    assert is_owner_or_team(user, reservation("u1")) is True


def test_team_member_is_owner_or_team() -> None:
    user = make_user("u2", teams=("t1",))
    assert is_owner_or_team(user, reservation("u1", team_id="t1")) is True


def test_stranger_is_not_owner_or_team() -> None:
    user = make_user("u2", teams=("t9",))
    assert is_owner_or_team(user, reservation("u1", team_id="t1")) is False


def test_no_team_and_empty_teams_is_not_team_match() -> None:
    user = make_user("u2", teams=())
    assert is_owner_or_team(user, reservation("u1", team_id=None)) is False


def test_handout_user_permissions() -> None:
    user = make_user("h1", roles=("handout",))
    res = reservation("u1")
    assert can_read_reservation(user, res) is True
    assert can_edit_reservation(user, res) is False
    assert can_do_reservation_action(user, res, "take", ReservationState.RESERVED) is True
    assert can_do_reservation_action(user, res, "return", ReservationState.TAKEN) is True
    assert can_do_reservation_action(user, res, "broken", ReservationState.TAKEN) is True
    assert can_do_reservation_action(user, res, "missing", ReservationState.TAKEN) is True
    assert can_do_reservation_action(user, res, "remove", ReservationState.RESERVED) is False


def test_handout_take_only_reserved() -> None:
    user = make_user("h1", roles=("handout",))
    res = reservation("u1")
    assert can_do_reservation_action(user, res, "take", ReservationState.RESERVED) is True
    for state in (ReservationState.TAKEN, ReservationState.RETURNED, ReservationState.RETURN_PROBLEM):
        assert can_do_reservation_action(user, res, "take", state) is False


def test_handout_return_broken_missing_only_taken() -> None:
    user = make_user("h1", roles=("handout",))
    res = reservation("u1")
    for action in ("return", "broken", "missing"):
        assert can_do_reservation_action(user, res, action, ReservationState.TAKEN) is True
        assert can_do_reservation_action(user, res, action, ReservationState.RESERVED) is False
        assert can_do_reservation_action(user, res, action, ReservationState.RETURNED) is False


def test_handout_return_problem_items() -> None:
    user = make_user("h1", roles=("handout",))
    res = reservation("u1")
    assert can_do_reservation_action(user, res, "return", ReservationState.RETURN_PROBLEM) is True
    assert can_do_reservation_action(user, res, "broken", ReservationState.RETURN_PROBLEM) is False
    assert can_do_reservation_action(user, res, "missing", ReservationState.RETURN_PROBLEM) is False


def test_handout_remove_never() -> None:
    user = make_user("h1", roles=("handout",))
    assert can_do_reservation_action(user, reservation("u1"), "remove", ReservationState.RESERVED) is False


def test_owner_any_state() -> None:
    user = make_user("u1")
    assert can_do_reservation_action(user, reservation("u1"), "broken", ReservationState.RESERVED) is True


def test_admin_has_everything() -> None:
    user = make_user("a1", roles=("admin",))
    res = reservation("u1")
    assert can_read_reservation(user, res) is True
    assert can_edit_reservation(user, res) is True
    assert can_do_reservation_action(user, res, "take", ReservationState.RESERVED) is True
    assert can_do_reservation_action(user, res, "return", ReservationState.RESERVED) is True
    assert can_do_reservation_action(user, res, "remove", ReservationState.RESERVED) is True


def test_stranger_without_roles_is_denied() -> None:
    user = make_user("s1")
    res = reservation("u1", team_id="t1")
    assert can_read_reservation(user, res) is False
    assert can_edit_reservation(user, res) is False
    assert can_do_reservation_action(user, res, "take", ReservationState.RESERVED) is False
    assert can_do_reservation_action(user, res, "return", ReservationState.RESERVED) is False


def test_ownership_importable_first() -> None:
    subprocess.run([sys.executable, "-c", "import depot_server.auth.ownership"], check=True)
