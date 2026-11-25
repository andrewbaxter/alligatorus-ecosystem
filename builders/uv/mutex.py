"""mutex_uv.atz: memory/box.py's `mutex` variant (one value of any type behind libuv's `uv_mutex_t`, reached through
an owned guard), here in the uv project since it links libuv; see box.py's docstring."""

from ..memory import box
from .libuv import MUTEX_SIZE


def module(builder):
    return box.module(builder, box.MUTEX, mutex_size=MUTEX_SIZE)
