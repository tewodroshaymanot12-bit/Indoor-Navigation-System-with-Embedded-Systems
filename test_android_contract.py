"""Contract test: the JSON fixtures that the Android unit tests parse must match what the real backend sends today.
If the backend changes a field the app reads, this fails here (on the PC) before the app breaks on the phone."""
import json
import os
import unittest

import navigation

FIX = os.path.join(os.path.dirname(__file__), "android", "app", "src", "test", "resources")


def fixture(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as f:
        return json.load(f)


class AndroidContract(unittest.TestCase):
    def setUp(self):
        made = navigation.make_app()
        app = made[0] if isinstance(made, tuple) else made
        self.c = app.test_client()

    def keys_match(self, expected, actual, path=""):
        for k, v in expected.items():
            self.assertIn(k, actual, f"backend no longer sends {path}{k}")
            if isinstance(v, dict) and isinstance(actual[k], dict) and k in ("position", "progress"):
                self.keys_match(v, actual[k], path + k + ".")

    def test_places_and_buildings(self):
        self.keys_match(fixture("buildings.json"), self.c.get("/buildings").get_json())
        live = self.c.get("/places").get_json()["items"][0]
        for k in fixture("places.json")["items"][0]:
            self.assertIn(k, live)

    def test_start_navigation_and_state(self):
        self.c.get("/position?place=F0-101")
        self.c.get("/phone/start/F2-302?via=stairs&from=F0-101")
        nav = self.c.get("/navigation").get_json()
        self.keys_match(fixture("navigation.json"), nav)
        self.assertEqual(len(nav["polyline"][0]), 3)
        self.keys_match(fixture("state.json"), self.c.get("/state").get_json())

    def test_pose_answer(self):
        self.c.get("/position?place=F0-101")
        self.c.get("/phone/start/F2-302?via=stairs&from=F0-101")
        live = self.c.get("/phone/pose?x=1&y=2&floor=0&heading=3&source=pdr").get_json()
        self.keys_match(fixture("pose.json"), live)


if __name__ == "__main__":
    unittest.main()
