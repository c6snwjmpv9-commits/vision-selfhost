import time
from .db import Session
from .queue import run_one


def main():
    import logging

    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    logging.getLogger("assistant.worker").setLevel(logging.INFO)
    from .scheduler import tick

    next_tick = 0
    while True:
        if time.monotonic() >= next_tick:
            tick(Session)
            from .routing import apply_calendar

            apply_calendar(Session)
            next_tick = time.monotonic() + 30
        if not run_one(Session):
            time.sleep(2)


if __name__ == "__main__":
    main()
