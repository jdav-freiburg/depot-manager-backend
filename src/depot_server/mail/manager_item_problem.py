import logging
import traceback
from dataclasses import dataclass

from typing import Optional, List

from depot_server.auth import CurrentUser, Permission
from depot_server.auth.directory import DirectoryUnavailable, get_user_directory
from depot_server.auth.permissions import roles_granting
from depot_server.db import DbItem, DbReservation
from depot_server.mail.mailer import mailer

logger = logging.getLogger(__name__)


@dataclass
class ProblemItem:
    problem: Optional[str]
    comment: str
    item: Optional[DbItem]


async def send_manager_item_problem(
        sender: CurrentUser, items: list[ProblemItem], comment: str | None, reservation: DbReservation | None
) -> None:
    try:
        users = await get_user_directory().list_users()
    except DirectoryUnavailable as exc:
        logger.warning("User directory unavailable, not sending item problem mail: %s", exc)
        return
    granting = roles_granting(Permission.NOTIFY_ITEM_PROBLEM)

    for manager in users:
        if not (set(manager.roles) & granting and manager.email):
            continue
        try:
            await mailer.async_send_mail(
                manager.locale,
                'manager_item_problem',
                manager.email,
                {'sender': sender, 'user': manager, 'items': items, 'reservation': reservation, 'comment': comment},
            )
        except BaseException:
            traceback.print_exc()
