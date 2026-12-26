"""When the panel is in alarm, and when it no longer is.

The frames are those of the Force JSON document 2.1: events (4.5.1, Appendix A),
zone status id 2149 and key status id 2310 (4.6.5, Appendix C). A stand-in panel
speaks them over a real socket. Run with::

    python3 tests/test_alarm_triggered.py
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PIMA = os.path.join(ROOT, "custom_components", "pima")
for _name, _path in (("pima", PIMA), ("pima.adapters", os.path.join(PIMA, "adapters"))):
    _pkg = types.ModuleType(_name)
    _pkg.__path__ = [_path]
    sys.modules[_name] = _pkg

from pima.adapters.base import PimaStatus  # noqa: E402
from pima.adapters.modern import ModernAdapter  # noqa: E402
from pima.alarm_tracker import AlarmTracker  # noqa: E402

logging.getLogger("pima").addHandler(logging.NullHandler())

AWAY, OFF = "armed_away", "disarmed"


def status(partitions, alarmed=(), fire=(), where=None):
    return PimaStatus(partitions=partitions, alarmed_zones=set(alarmed), fire_zones=set(fire),
                      zone_partitions=dict(where or {}), kinds_known=True, logged_in=True)


class TrackerTests(unittest.TestCase):
    def setUp(self):
        self.tracker = AlarmTracker()

    def see(self, *args, **kwargs):
        return self.tracker.update(status(*args, **kwargs))

    def test_a_burglary_is_triggered_until_it_ends(self):
        self.assertEqual(self.see({1: AWAY}), set())
        self.assertEqual(self.see({1: AWAY}, [25]), {1})
        self.assertEqual(self.see({1: AWAY}, [25]), {1})
        self.assertEqual(self.see({1: AWAY}), set())

    def test_disarming_ends_it_though_the_zone_keeps_its_mark(self):
        self.see({1: AWAY}, [25])
        self.assertEqual(self.see({1: OFF}, [25]), set())
        self.assertEqual(self.see({1: OFF}, [25]), set())

    def test_a_new_alarm_after_a_disarm(self):
        self.see({1: AWAY}, [25])
        self.see({1: OFF}, [25])
        self.assertEqual(self.see({1: AWAY}, [25]), set())
        self.assertEqual(self.see({1: AWAY}, [25, 7]), {1})

    def test_the_same_zone_alarms_again_while_it_kept_its_mark(self):
        self.see({1: AWAY}, [25])
        self.see({1: OFF}, [25])
        self.see({1: AWAY}, [25])
        self.tracker.new_alarm(25)
        self.assertEqual(self.see({1: AWAY}, [25]), {1})

    def test_a_fire_while_disarmed(self):
        self.see({1: OFF})
        self.assertEqual(self.see({1: OFF}, fire=[9]), {1})
        self.tracker.disarmed(1)
        self.assertEqual(self.see({1: OFF}, fire=[9]), set())

    def test_a_zone_that_guards_all_day_while_disarmed(self):
        self.see({1: OFF})
        self.assertEqual(self.see({1: OFF}, [3]), {1})

    def test_the_partition_the_panel_named(self):
        self.see({1: AWAY, 3: AWAY})
        self.assertEqual(self.see({1: AWAY, 3: AWAY}, [5], where={5: 3}), {3})

    def test_an_unknown_partition_is_taken_as_every_armed_one(self):
        self.see({1: AWAY, 2: OFF})
        self.assertEqual(self.see({1: AWAY, 2: OFF}, [5]), {1})
        self.assertEqual(self.see({1: OFF, 2: OFF}, [5]), set(), "Disarming does not move it to the other one")

    def test_one_partition_disarmed_leaves_the_other_in_alarm(self):
        self.see({1: AWAY, 2: AWAY}, [5])
        self.assertEqual(self.see({1: OFF, 2: AWAY}, [5]), {2})

    def test_home_assistant_starts_during_an_alarm(self):
        self.assertEqual(self.see({1: AWAY}, [5]), {1})

    def test_home_assistant_starts_after_an_alarm_was_disarmed(self):
        self.assertEqual(self.see({1: OFF}, [5]), set(), "A mark left over is no alarm")
        self.assertEqual(self.see({1: OFF}, [5], fire=[9]), {1}, "A fire is")

    def test_home_assistant_starts_during_a_fire(self):
        self.assertEqual(self.see({1: OFF}, fire=[9]), {1})

    def test_an_alarm_first_seen_already_disarmed(self):
        self.see({1: AWAY})
        self.assertEqual(self.see({1: OFF}, [5]), set())

    def test_a_panel_that_does_not_say_what_kind_of_alarm_it_is(self):
        """A Hunter Pro only marks the zone: it may be a silent panic, which must never show."""
        now = status({1: AWAY}, [5])
        now.kinds_known = False
        self.assertEqual(self.tracker.update(now), set())


class Panel:
    """A stand-in for a Force panel: it dials in, answers requests and sends events."""

    def __init__(self):
        self.partitions = ["3", "2"] + ["1"] * 14
        self.zones: list[str] = []
        self.asked: list[dict] = []
        self.hold: asyncio.Event | None = None  # the answer about faults waits for it
        self.counter = 500

    async def dial(self, port):
        for _ in range(100):
            try:
                self.reader, self.writer = await asyncio.open_connection("127.0.0.1", port)
                break
            except OSError:
                await asyncio.sleep(0.01)
        self.task = asyncio.create_task(self.answer())
        await self.send({"frame_type": "null"})

    async def send(self, frame):
        self.counter += 1
        self.writer.write(json.dumps({"counter": self.counter, "account": 9999, **frame}).encode())
        await self.writer.drain()

    async def event(self, kind, qualifier, zone=0, partition=1):
        await self.send({"frame_type": "EVENT", "type": kind, "qualifier": qualifier, "zone": zone, "partition": partition})
        await asyncio.sleep(0.05)

    async def answer(self):
        buf, decoder = "", json.JSONDecoder()
        while chunk := await self.reader.read(4096):
            buf += chunk.decode()
            while buf.strip():
                try:
                    frame, end = decoder.raw_decode(buf)
                except ValueError:
                    break
                buf = buf[end:]
                self.asked.append(frame)
                if frame["frame_type"] == "ACK":
                    continue
                reply = {"counter": frame["counter"], "account": 9999, "frame_type": "ACK", "kc": 1}
                if self.hold is not None and frame.get("id") == 2250:
                    asyncio.create_task(self.later(frame["counter"]))
                    continue
                if frame["frame_type"] == "DATA-REQ":
                    data = {2310: self.partitions, 2149: self.zones, 2148: ["24"], 260: ["Smoke"]}
                    reply = {"counter": frame["counter"], "account": 9999, "frame_type": "DATA", "id": frame["id"],
                             "start_order": 1, "parameters": data.get(frame["id"], [])}
                self.writer.write(json.dumps(reply).encode())
                await self.writer.drain()

    async def later(self, counter):
        await self.hold.wait()
        self.hold = None
        self.writer.write(json.dumps({"counter": counter, "account": 9999, "frame_type": "DATA", "id": 2250, "parameters": []}).encode())

    async def close(self):
        self.task.cancel()
        self.writer.close()


class PanelTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        import socket
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        self.panel = Panel()
        self.adapter = ModernAdapter(listen_port=port, password="6666", listen_host="127.0.0.1")
        dial = asyncio.create_task(self.panel.dial(port))
        await self.adapter.connect()
        await dial
        await asyncio.sleep(0.05)
        self.heard: list[tuple[PimaStatus, int | None, set]] = []
        self.adapter.listener = lambda now, alarm, disarmed, arming: self.heard.append((now, alarm, disarmed))

    async def asyncTearDown(self):
        await self.panel.close()
        await self.adapter.close()

    async def test_the_fire_mark_of_a_zone(self):
        self.panel.zones = ["200009", "300008"]  # zone 9 bit 13; zone 8 bits 13 and 12: a fire is never hidden
        now = await self.adapter.get_status()
        self.assertEqual((now.fire_zones, now.alarmed_zones), ({8, 9}, set()))
        self.panel.zones = []
        self.assertEqual((await self.adapter.get_status()).fire_zones, set())

    async def test_a_burglary_event_is_told_at_once_with_its_partition(self):
        await self.adapter.get_status()
        await self.panel.event(130, 1, zone=5, partition=3)
        now, alarm, disarmed = self.heard[-1]
        self.assertEqual((now.alarmed_zones, now.zone_partitions, alarm, disarmed), ({5}, {5: 3}, 5, set()))
        self.panel.zones = ["20005"]
        self.assertEqual((await self.adapter.get_status()).alarmed_zones, {5})
        await self.panel.event(130, 3, zone=5, partition=3)
        self.assertEqual((await self.adapter.get_status()).alarmed_zones, {5}, "The door closed, the siren goes on")
        self.panel.zones = []
        now = await self.adapter.get_status()
        self.assertEqual((now.alarmed_zones, now.zone_partitions), (set(), {5: 3}))

    async def test_a_fire_event(self):
        await self.adapter.get_status()
        await self.panel.event(110, 1, zone=9)
        self.assertEqual((self.heard[-1][0].fire_zones, self.heard[-1][1]), ({9}, 9))

    async def test_a_fire_is_told_once_though_its_mark_outlasts_the_restore(self):
        for disarm in (True, False):
            tracker = AlarmTracker()
            tracker.update(await self.adapter.get_status())
            await self.panel.event(110, 1, zone=9)
            self.panel.zones = ["200009"]
            seen = [tracker.update(self.heard[-1][0])]
            if disarm:
                await self.panel.event(401, 1, zone=1, partition=1)
                await self.panel.event(401, 1, zone=1, partition=2)
                tracker.disarmed(1)
                tracker.disarmed(2)
                seen.append(tracker.update(self.heard[-1][0]))
            await self.panel.event(110, 3, zone=9)
            seen += [tracker.update(self.heard[-1][0]), tracker.update(await self.adapter.get_status())]
            self.assertEqual(seen, [{1}, set(), set(), set()] if disarm else [{1}] * 3)
            self.panel.zones = []
            self.assertEqual(tracker.update(await self.adapter.get_status()), set())

    async def test_fire_from_a_keypad_has_no_zone_and_lasts_over_the_polls(self):
        await self.adapter.get_status()
        await self.panel.event(115, 1, partition=2)
        self.assertEqual((self.heard[-1][0].fire_zones, self.heard[-1][0].zone_partitions), ({-2}, {-2: 2}))
        self.assertEqual((await self.adapter.get_status()).fire_zones, {-2})
        await self.panel.event(115, 3, partition=2)
        self.assertEqual((await self.adapter.get_status()).fire_zones, set())
        await self.panel.event(115, 1, partition=2)
        await self.panel.event(115, 3, partition=0)
        self.assertEqual((await self.adapter.get_status()).fire_zones, set(), "A restore that names no partition ends all")

    async def test_disarming_one_partition_leaves_the_fire_of_another(self):
        await self.adapter.get_status()
        await self.panel.event(115, 1, partition=2)
        await self.panel.event(401, 1, zone=1, partition=1)
        self.assertEqual(self.heard[-1][0].fire_zones, {-2})
        await self.adapter.arm("disarmed", {1})
        self.assertEqual((await self.adapter.get_status()).fire_zones, {-2})
        await self.adapter.arm("disarmed", {2})
        self.assertEqual((await self.adapter.get_status()).fire_zones, set())

    # A silent panic and a duress never show: not in a state, not as an event, not in the log.

    async def test_a_silent_alarm_shows_nowhere(self):
        await self.adapter.get_status()
        for kind, mark in ((120, "8A0005"), (121, "1A0005"), (122, "A0005")):
            heard = len(self.heard)
            with self.assertLogs("pima", "DEBUG") as log:
                await self.panel.event(kind, 1, zone=5)
                self.panel.zones = [mark]
                now = await self.adapter.get_status()
                await self.panel.event(kind, 3, zone=5)
            self.assertEqual((now.alarmed_zones, now.open_zones, now.fire_zones), (set(), set(), set()), kind)
            self.assertEqual(len(self.heard), heard, "Not even that something happened")
            for secret in (str(kind), mark, "'zone': 5"):
                self.assertNotIn(secret, " ".join(log.output))
            self.panel.zones = []
            await self.adapter.get_status()

    async def test_an_alarm_whose_kind_was_not_told_does_not_show(self):
        """Marked as alarmed, but no event said that it is a burglary: it may be a silent one."""
        self.panel.zones = ["A0019"]
        self.assertEqual((await self.adapter.get_status()).alarmed_zones, set())
        self.panel.zones = ["8A0019"]
        self.assertEqual((await self.adapter.get_status()).open_zones, set(), "Its panic mark: not even that it is open")

    async def test_a_silent_alarm_after_a_burglary_in_the_same_zone(self):
        await self.adapter.get_status()
        await self.panel.event(130, 1, zone=5)
        await self.adapter.get_status()
        await self.panel.event(122, 1, zone=5)
        self.panel.zones = ["20005"]
        self.assertEqual((await self.adapter.get_status()).alarmed_zones, set())

    # The number a panic comes with is often a person's, not a zone's (4.5.1): it never hides a real burglary.

    async def test_a_panic_never_ends_a_burglary_that_shows(self):
        await self.adapter.get_status()
        await self.panel.event(130, 1, zone=3)
        self.panel.zones = ["20003"]
        await self.panel.event(120, 1, zone=3)
        self.assertEqual((await self.adapter.get_status()).alarmed_zones, {3})

    async def test_a_burglary_after_a_panic_with_the_same_number(self):
        await self.adapter.get_status()
        await self.panel.event(120, 1, zone=3)
        await self.panel.event(130, 1, zone=3)
        self.assertEqual(self.heard[-1][0].alarmed_zones, {3}, "Even at once")
        self.panel.zones = []
        await self.adapter.get_status()
        await self.panel.event(120, 1, zone=3)
        await self.adapter.get_status()
        self.panel.zones = ["80003"]
        self.assertEqual((await self.adapter.get_status()).open_zones, {3}, "Forgotten: no mark of its own")

    async def test_a_zone_that_once_had_a_silent_alarm_never_shows_that_it_is_open(self):
        self.panel.zones = ["820005"]
        await self.adapter.get_status()
        self.panel.zones = []
        await self.adapter.get_status()
        heard = len(self.heard)
        await self.panel.event(760, 1, zone=5)
        self.panel.zones = ["80005"]
        self.assertEqual((len(self.heard), (await self.adapter.get_status()).open_zones), (heard, set()))

    # An answer under way when an event comes is older than the event.

    async def test_an_older_answer_never_brings_an_ended_alarm_back(self):
        tracker = AlarmTracker()
        tracker.update(await self.adapter.get_status())
        await self.panel.event(130, 1, zone=5)
        self.assertEqual(tracker.update(self.heard[-1][0]), {1})
        self.panel.zones = ["20005"]
        self.panel.hold = asyncio.Event()  # partitions and zones answered, faults not yet
        reading = asyncio.create_task(self.adapter.get_status())
        await asyncio.sleep(0.05)
        await self.panel.event(401, 1, zone=1, partition=1)
        self.assertEqual(tracker.update(self.heard[-1][0]), set())
        await self.panel.event(130, 3, zone=5)
        self.panel.hold.set()
        now = await reading
        self.assertEqual((now.partitions[1], tracker.update(now)), ("disarmed", set()))

    async def test_an_older_answer_never_wipes_a_new_alarm(self):
        await self.adapter.get_status()
        self.panel.hold = asyncio.Event()
        reading = asyncio.create_task(self.adapter.get_status())
        await asyncio.sleep(0.05)
        await self.panel.event(130, 1, zone=5)
        await self.panel.event(110, 1, zone=9)
        self.panel.hold.set()
        now = await reading
        self.assertEqual((now.alarmed_zones, now.fire_zones), ({5}, {9}))

    async def test_an_error_while_an_event_is_shown_keeps_the_connection(self):
        def broken(*_):
            raise RuntimeError("no")
        self.adapter.listener = broken
        with self.assertLogs("pima", "ERROR"):
            await self.panel.event(110, 1, zone=9)
        self.assertEqual((await self.adapter.get_status()).partitions[1], "armed_away")

    async def test_disarming_at_the_keypad_is_heard(self):
        await self.adapter.get_status()
        await self.panel.event(115, 1)
        await self.panel.event(401, 1, zone=2, partition=1)
        self.assertEqual((self.heard[-1][2], self.heard[-1][0].fire_zones), ({1}, set()))
        await self.panel.event(401, 3, zone=2, partition=1)
        self.assertEqual(self.heard[-1][2], set(), "Arming is no disarming")
        await self.panel.event(400, 1, partition=0)
        self.assertEqual(self.heard[-1][2], {1, 2}, "0 is every partition")

    async def test_events_change_nothing_already_handed_out(self):
        before = await self.adapter.get_status()
        await self.panel.event(130, 1, zone=5)
        self.assertEqual(before.alarmed_zones, set())

    async def test_reading_writes_nothing_to_the_panel(self):
        await self.adapter.get_status()
        await self.panel.event(110, 1, zone=9)
        self.assertEqual({f["frame_type"] for f in self.panel.asked}, {"DATA-REQ", "ACK"})


if __name__ == "__main__":
    unittest.main(verbosity=2)
