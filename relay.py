"""Reproduce a synthetic store-and-forward experiment for wearable events."""
import argparse
from dataclasses import dataclass
import json
from pathlib import Path
import re
import sys


DEADLINE = 5
UPLOADS_PER_TICK = 2
ARTIFACT = Path(__file__).with_name("relay.json")
LABELS = ("climb_stairs", "drink_glass", "getup_bed", "pour_water",
          "sitdown_chair", "standup_chair", "walk")


@dataclass(frozen=True)
class Link:
    title: str
    summary: str
    offline: tuple = ()
    capacity: int = 32
    ttl_s: int = 60
    lost: tuple = ()  # Sequence numbers whose first acknowledgement is lost.


LINKS = {
    "clean": Link("Connected", "A healthy link has spare upload capacity."),
    "outage": Link("Offline for 20 seconds",
                   "Compare the order of delivery when the link returns at 32 s.",
                   (12, 32)),
    "ack": Link("Lost acknowledgements",
                "Six accepted messages stay in the outbox for one retry.",
                lost=(7, 16, 28, 35, 59, 69)),
    "limited": Link("Limited storage",
                    "Only twelve slots are available. On reconnect, discard events older than eight seconds.",
                    (12, 32), capacity=12, ttl_s=8),
}


@dataclass(frozen=True)
class Message:
    device: str
    session: str
    seq: int
    at: int
    label: str

    @property
    def key(self):
        return self.device, self.session, self.seq


class Receiver:
    """Keep the first successful arrival even if its acknowledgement is lost."""

    def __init__(self):
        self.entries = {}
        self.duplicates = 0

    def receive(self, msg, now):
        if now < msg.at:
            raise ValueError("arrival before emission")
        previous = self.entries.get(msg.key)
        if previous is None:
            self.entries[msg.key] = msg, now
        elif previous[0] != msg:
            raise ValueError("conflicting data for an existing message key")
        else:
            self.duplicates += 1


def _valid(value):
    return isinstance(value, str) and re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", value)


def simulate(labels, scenario="outage", policy="fifo", *, device="unit", session="run"):
    """Send one short, non-identifying label per virtual second. 'review' requests review."""
    if scenario not in LINKS or policy not in ("fifo", "priority"):
        raise ValueError("unknown link or queue policy")
    if not _valid(device) or not _valid(session):
        raise ValueError("invalid synthetic device or session key")
    if isinstance(labels, (str, bytes)):
        raise ValueError("expected a sequence of labels")
    labels = list(labels)
    if not labels or not all(_valid(label) for label in labels):
        raise ValueError("provide nonempty, short lowercase label codes")
    link = LINKS[scenario]
    cloud = Receiver()
    source = [Message(device, session, i + 1, i, label)
              for i, label in enumerate(labels)]
    queue, timeline = [], []
    attempts, drops = {}, {}
    t = 0
    while t < len(source) or queue:
        online = not (link.offline and link.offline[0] <= t < link.offline[1])
        # The sender checks expiry when it can transmit. While disconnected,
        # the circular buffer evicts the oldest item on overflow.
        if online:
            for msg in queue[:]:
                if t - msg.at > link.ttl_s:
                    drops[msg.key] = "expired"
                    queue.remove(msg)
        if t < len(source):
            if len(queue) == link.capacity:
                drops[queue.pop(0).key] = "evicted"
            queue.append(source[t])
        if online:
            ordered = queue
            if policy == "priority":
                ordered = sorted(queue, key=lambda m: (m.label != "review", m.seq))
            # Select a snapshot so the same event cannot be retried in this tick.
            for msg in ordered[:UPLOADS_PER_TICK]:
                attempts[msg.key] = attempts.get(msg.key, 0) + 1
                cloud.receive(msg, t)
                if msg.seq in link.lost and attempts[msg.key] == 1:
                    continue
                queue.remove(msg)
        timeline.append(dict(t=t, online=online, queue=len(queue),
                             received=len(cloud.entries)))
        t += 1

    events = []
    for msg in source:
        if msg.key in cloud.entries:
            first = cloud.entries[msg.key][1]
            delay = first - msg.at
            status = "on_time" if delay <= DEADLINE else "late"
        else:
            first = delay = None
            status = drops[msg.key]
        events.append(dict(seq=msg.seq, at=msg.at, label=msg.label,
                           review=msg.label == "review", first=first, delay=delay,
                           status=status, attempts=attempts.get(msg.key, 0)))
    counts = {name: sum(row["status"] == name for row in events)
              for name in ("on_time", "late", "expired", "evicted")}
    review_ok = sum(r["review"] and r["status"] == "on_time" for r in events)
    return dict(**counts, received=len(cloud.entries),
                missing=len(source) - len(cloud.entries), duplicates=cloud.duplicates,
                peak_queue=max(row["queue"] for row in timeline),
                review_total=labels.count("review"), review_on_time=review_ok,
                ordinary_on_time=counts["on_time"] - review_ok,
                max_delay_s=max((r["delay"] for r in events if r["delay"] is not None),
                                default=None),
                finished_s=t - 1, events=events, timeline=timeline)


def build():
    # The same review schedule is used for both policies and every scenario.
    labels = ["review" if i % 6 == 0 else LABELS[i % len(LABELS)] for i in range(72)]
    cases = []
    for name, link in LINKS.items():
        cases.append(dict(id=name, title=link.title, summary=link.summary,
                          offline=list(link.offline), capacity=link.capacity,
                          ttl_s=link.ttl_s, fifo=simulate(labels, name, "fifo"),
                          priority=simulate(labels, name, "priority")))
    return dict(schema=1, synthetic=True, deadline_s=DEADLINE, total=len(labels),
                cases=cases)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="compare with relay.json")
    args = parser.parse_args(argv)
    output = (json.dumps(build(), separators=(",", ":")) + "\n").encode("utf8")
    if not args.check:
        sys.stdout.buffer.write(output)
        return 0
    try:
        if ARTIFACT.read_bytes() != output:
            raise ValueError("saved relay evidence differs")
    except (OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print("PASS | 4 synthetic link scenarios and 2 queue policies reproduced")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
