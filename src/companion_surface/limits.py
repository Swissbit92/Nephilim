"""Per-device limits, held in memory.

Three of them, each for a different thing a paired device could otherwise do:

* **requests per minute** — a loop in a client.
* **in-flight requests** — parking many slow chat turns on the surface.
* **image jobs per hour** — one generation holds the whole machine for minutes.
  The coordinator's own cooldown and quota are per SESSION, and a device can
  open sessions freely, so neither bounds a device.

**The image limit is a reservation.** Whether a chat turn queues a job is
decided inside the coordinator, from the message, and only the reply says so.
Checking before the turn and counting after it let every turn already in
flight pass the check, so a generating turn reserves a slot when it starts and
gives it back unless its reply shows a job was queued. Once a device is at its
limit, further generating turns are refused until the hour moves on. That is
blunter than refusing only the drawing request, and it is the only form that
needs nothing from the coordinator.

State is per process and lost on restart, which errs towards allowing. These
are brakes against a runaway client, not an accounting system.
"""

from __future__ import annotations

from collections import defaultdict, deque


class SlidingWindow:
    """At most ``limit`` events per ``window`` seconds, per key."""

    def __init__(self, limit: int, window: float) -> None:
        self.limit = limit
        self.window = window
        self._events: dict[str, deque[float]] = defaultdict(deque)

    def _trim(self, key: str, now: float) -> deque[float]:
        events = self._events[key]
        while events and events[0] <= now - self.window:
            events.popleft()
        return events

    def retry_after(self, key: str, now: float) -> float:
        """0.0 when another event is allowed now, else seconds until one is."""
        events = self._trim(key, now)
        if len(events) < self.limit:
            return 0.0
        return max(events[0] + self.window - now, 0.001)

    def record(self, key: str, now: float) -> None:
        self._trim(key, now).append(now)

    def reserve(self, key: str, now: float) -> float:
        """Take a slot if one is free. 0.0 when taken, else seconds until one is.

        Check and take in one step with nothing awaited between, so two callers
        cannot both see the last free slot.
        """
        wait = self.retry_after(key, now)
        if not wait:
            self._events[key].append(now)
        return wait

    def release(self, key: str, stamp: float) -> None:
        """Give back the slot reserved at ``stamp``. A no-op if it is already gone."""
        events = self._events[key]
        try:
            events.remove(stamp)
        except ValueError:
            pass


class DeviceLimits:
    def __init__(self, *, requests_per_minute: int, image_jobs_per_hour: int, max_in_flight: int):
        self.requests = SlidingWindow(requests_per_minute, 60.0)
        self.image_jobs = SlidingWindow(image_jobs_per_hour, 3600.0)
        self.max_in_flight = max_in_flight
        self._in_flight: dict[str, int] = defaultdict(int)

    def enter(self, device_id: str) -> bool:
        """Take an in-flight slot. False when the device already holds them all."""
        if self._in_flight[device_id] >= self.max_in_flight:
            return False
        self._in_flight[device_id] += 1
        return True

    def leave(self, device_id: str) -> None:
        self._in_flight[device_id] = max(self._in_flight[device_id] - 1, 0)
