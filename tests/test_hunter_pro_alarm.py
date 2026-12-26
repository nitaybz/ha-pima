"""Hunter Pro says that a zone is in alarm, not why. It shows as an alarm only once the home confirmed that no zone is silent.

Run with::

    python3 tests/test_hunter_pro_alarm.py
"""

from __future__ import annotations

import json
import os
import unittest

import test_alarm_triggered as stand_in  # noqa: F401  (puts the integration's modules in place without Home Assistant)
from pima.adapters import build_adapter  # noqa: E402
from pima.alarm_tracker import AlarmTracker  # noqa: E402

FOLDER = os.path.join(stand_in.PIMA)


class HunterPro:
    """Answers as the panel's library does; a zone's alarm mark stays until the next arming."""

    def __init__(self):
        self.partition, self.zones = "full_arm", set()

    def get_status(self, *_):
        return {"logged in": True, "partitions": {1: self.partition}, "alarmed zones": set(self.zones)}

    def login(self, _code):
        return self.get_status()

    def arm(self, mode, _partitions):
        self.partition = "disarm" if mode.name == "DISARM" else "full_arm"
        return self.get_status()


class HunterProTests(unittest.IsolatedAsyncioTestCase):
    def make(self, **confirmed):
        adapter = build_adapter("legacy", host="h", port=1, code="1", zones=96, partitions={1}, **confirmed)
        adapter._alarm = HunterPro()
        return adapter, adapter._alarm, AlarmTracker()

    async def test_not_confirmed_it_is_never_triggered(self):
        for confirmed in ({}, {"no_silent_zones": False}):
            adapter, panel, tracker = self.make(**confirmed)
            tracker.update(await adapter.login())
            panel.zones = {5}
            self.assertEqual(tracker.update(await adapter.get_status()), set())

    async def test_confirmed_a_zone_in_alarm_is_triggered_until_disarmed(self):
        adapter, panel, tracker = self.make(no_silent_zones=True)
        self.assertEqual(tracker.update(await adapter.login()), set())
        panel.zones = {5}
        self.assertEqual(tracker.update(await adapter.get_status()), {1})
        self.assertEqual(tracker.update(await adapter.get_status()), {1})
        self.assertEqual(tracker.update(await adapter.arm("disarmed", {1})), set(), "The mark stays until the next arming")
        self.assertEqual(tracker.update(await adapter.get_status()), set())
        panel.zones = set()
        self.assertEqual(tracker.update(await adapter.arm("armed_away", {1})), set())
        panel.zones = {5}
        self.assertEqual(tracker.update(await adapter.get_status()), {1}, "The same zone again")

    async def test_every_answer_of_the_panel_says_what_was_confirmed(self):
        adapter, _panel, _tracker = self.make(no_silent_zones=True)
        answers = [await adapter.login(), await adapter.get_status(), await adapter.arm("armed_away", {1})]
        self.assertEqual([a.kinds_known for a in answers], [True] * 3)

    def test_the_option_says_what_is_confirmed(self):
        for file in ("strings.json", os.path.join("translations", "en.json")):
            with open(os.path.join(FOLDER, file)) as text:
                step = json.load(text)["options"]["step"]["init"]
            self.assertIn("no_silent_zones", step["data"], file)
            self.assertIn("silent", step["data_description"]["no_silent_zones"], file)


if __name__ == "__main__":
    unittest.main()
