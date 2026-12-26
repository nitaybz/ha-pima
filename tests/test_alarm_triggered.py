"""When the panel is in alarm, and when it no longer is.

The frames are those of the Force JSON document 2.1: events (4.5.1, Appendix A),
zone status id 2149 and key status id 2310 (4.6.5, Appendix C). A stand-in panel
speaks them over a real socket. Run with::

    python3 tests/test_alarm_triggered.py
"""

from __future__ import annotations

import asyncio
import json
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

AWAY, OFF = "armed_away", "disarmed"


def status(partitions, alarmed=(), fire=(), duress=(), where=None):
    return PimaStatus(partitions=partitions, alarmed_zones=set(alarmed), fire_zones=set(fire),
                      duress_zones=set(duress), zone_partitions=dict(where or {}), logged_in=True)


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

    def test_duress_is_never_shown(self):
        self.see({1: AWAY})
        self.assertEqual(self.see({1: AWAY}, [5], duress=[5]), set())


class Panel:
    """A stand-in for a Force panel: it dials in, answers requests and sends events."""

    def __init__(self):
        self.partitions = ["3", "2"] + ["1"] * 14
        self.zones: list[str] = []
        self.asked: list[dict] = []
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
                if frame["frame_type"] == "DATA-REQ":
                    data = {2310: self.partitions, 2149: self.zones, 2148: ["24"], 260: ["Smoke"]}
                    reply = {"counter": frame["counter"], "account": 9999, "frame_type": "DATA", "id": frame["id"],
                             "start_order": 1, "parameters": data.get(frame["id"], [])}
                self.writer.write(json.dumps(reply).encode())
                await self.writer.drain()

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
        self.adapter.listener = lambda now, alarm, disarmed: self.heard.append((now, alarm, disarmed))

    async def asyncTearDown(self):
        await self.panel.close()
        await self.adapter.close()

    async def test_the_fire_mark_of_a_zone(self):
        self.panel.zones = ["200009", "A0019", "100005"]  # zone 9 bit 13; zone 25 bits 9, 11; zone 5 bit 12
        now = await self.adapter.get_status()
        self.assertEqual((now.fire_zones, now.alarmed_zones, now.duress_zones), ({9}, {25}, {5}))
        self.panel.zones = []
        self.assertEqual((await self.adapter.get_status()).fire_zones, set())

    async def test_a_burglary_event_is_told_at_once_with_its_partition(self):
        await self.adapter.get_status()
        await self.panel.event(130, 1, zone=5, partition=3)
        now, alarm, disarmed = self.heard[-1]
        self.assertEqual((now.alarmed_zones, now.zone_partitions, alarm, disarmed), ({5}, {5: 3}, 5, set()))
        await self.panel.event(130, 3, zone=5, partition=3)
        self.assertEqual(self.heard[-1][0].alarmed_zones, set())
        self.assertEqual((await self.adapter.get_status()).zone_partitions, {5: 3}, "Known from now on")

    async def test_a_fire_event(self):
        await self.adapter.get_status()
        await self.panel.event(110, 1, zone=9)
        self.assertEqual((self.heard[-1][0].fire_zones, self.heard[-1][1]), ({9}, 9))
        await self.panel.event(110, 3, zone=9)
        self.assertEqual(self.heard[-1][0].fire_zones, set())

    async def test_fire_from_a_keypad_has_no_zone_and_lasts_over_the_polls(self):
        await self.adapter.get_status()
        await self.panel.event(115, 1, partition=2)
        self.assertEqual((self.heard[-1][0].fire_zones, self.heard[-1][0].zone_partitions), ({0}, {0: 2}))
        self.assertEqual((await self.adapter.get_status()).fire_zones, {0})
        await self.panel.event(115, 3)
        self.assertEqual((await self.adapter.get_status()).fire_zones, set())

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
