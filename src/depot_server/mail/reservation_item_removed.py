import logging
import traceback

from depot_server.auth import CurrentUser
from depot_server.auth.directory import DirectoryUnavailable, get_user_directory
from depot_server.db import DbItem, DbReservation
from depot_server.mail.mailer import mailer

logger = logging.getLogger(__name__)


async def send_reservation_item_removed(sender: CurrentUser, item: DbItem, reservation: DbReservation) -> None:
    try:
        target_user = await get_user_directory().get_user(reservation.user_id)
    except DirectoryUnavailable as exc:
        logger.warning("User directory unavailable, not sending item removed mail: %s", exc)
        return
    if target_user is None or not target_user.email:
        return

    try:
        await mailer.async_send_mail(
            target_user.locale,
            'reservation_item_removed',
            target_user.email,
            {'sender': sender, 'user': target_user, 'item': item, 'reservation': reservation},
        )
    except BaseException:
        traceback.print_exc()
