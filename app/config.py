import os
from zoneinfo import ZoneInfo


CLUB_TIMEZONE_NAME = os.getenv("CLUB_TIMEZONE", "Europe/Moscow")
CLUB_TIMEZONE = ZoneInfo(CLUB_TIMEZONE_NAME)
