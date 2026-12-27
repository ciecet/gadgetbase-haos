"""진짜 mosquitto와 가짜 server로 bridge.py를 처음부터 끝까지 시험한다."""

import json
import os
import pathlib
import socket
import subprocess
import sys
import tempfile
import time
import unittest

import paho.mqtt.client as mqtt

from fake_server import FakeServer, gadget

BRIDGE = pathlib.Path(__file__).parent.parent / "gadgetbase_bridge" / "bridge.py"
DESK = "homeassistant/device/gadgetbase_a0b1c2d3e4f5/config"
STATE = "gadgetbase/a0b1c2d3e4f5/state"
RESTART = "gadgetbase/a0b1c2d3e4f5/restart"


class BridgeTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.start_broker()
        self.server = FakeServer(mqtt={"host": "127.0.0.1", "port": self.port, "ssl": False})
        self.addCleanup(self.server.http.server_close)
        self.addCleanup(self.server.http.shutdown)

        self.topics = {}
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        self.client.on_connect = lambda c, *_: c.subscribe("#")
        self.client.on_message = self.on_message
        self.client.connect("127.0.0.1", self.port)
        self.client.loop_start()
        self.addCleanup(self.client.loop_stop)
        self.start_bridge()

    def on_message(self, client, userdata, message):
        if message.payload:
            self.topics[message.topic] = message.payload.decode()
        else:
            self.topics.pop(message.topic, None)

    def start_broker(self):
        self.broker = self.start("mosquitto", "-p", str(self.port))
        for _ in range(50):
            try:
                return socket.create_connection(("127.0.0.1", self.port)).close()
            except OSError:
                time.sleep(0.1)
        self.fail("mosquitto가 뜨지 않음")

    def start_bridge(self):
        options = pathlib.Path(self.dir.name, "options.json")
        options.write_text(json.dumps({"server_url": self.server.url + "/gb/", "token": "test-token"}))
        self.bridge = self.start(sys.executable, str(BRIDGE), env={
            **os.environ, "OPTIONS_FILE": str(options), "SUPERVISOR_URL": self.server.url, "POLL_SECONDS": "0.2"})

    def start(self, *command, env=None):
        process = subprocess.Popen(command, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        return process

    def until(self, check, seconds=8):
        end = time.time() + seconds
        while time.time() < end:
            try:
                if check():
                    return
            except KeyError:
                pass
            time.sleep(0.05)
        self.fail(f"기다리던 상태가 되지 않음: {self.topics}")

    def state(self):
        return json.loads(self.topics[STATE])

    def test_gadget_appears_and_follows_changes(self):
        self.until(lambda: self.topics["gadgetbase/bridge"] == "online")
        self.assertEqual(self.state(), {"connected": "ON", "status": "실행 중", "app": "keypad 1.4.1"})
        other = json.loads(self.topics["gadgetbase/0011223344/state"])
        self.assertEqual(other, {"connected": "OFF", "status": "끊김", "app": "없음"})
        self.assertEqual(json.loads(self.topics["homeassistant/device/gadgetbase_0011223344/config"])
                         ["device"]["name"], "0011223344")
        self.server.gadgets[0] = gadget("a0b1c2d3e4f5", "door", link="scheduled")
        self.until(lambda: self.state()["status"] == "쉬는 중" and self.state()["connected"] is None)
        self.until(lambda: json.loads(self.topics[DESK])["device"]["name"] == "door")

    def test_restart(self):
        self.until(lambda: self.topics["gadgetbase/bridge"] == "online")
        self.client.publish(RESTART, "PRESS")
        self.until(lambda: self.server.restarts == ["a0b1c2d3e4f5"])
        self.until(lambda: self.state()["status"] == "restart 기다리는 중")

    def test_retained_restart_is_ignored(self):
        self.until(lambda: self.topics["gadgetbase/bridge"] == "online")
        self.bridge.terminate()
        self.bridge.wait()
        self.client.publish(RESTART, "PRESS", retain=True)
        self.start_bridge()
        self.until(lambda: self.topics["gadgetbase/bridge"] == "online")
        time.sleep(0.5)
        self.assertEqual(self.server.restarts, [])

    def test_gadget_removed_while_bridge_was_off(self):
        self.until(lambda: self.topics["gadgetbase/bridge"] == "online")
        self.bridge.terminate()
        self.bridge.wait()
        self.until(lambda: self.topics["gadgetbase/bridge"] == "offline")
        del self.server.gadgets[0]
        self.start_bridge()
        self.until(lambda: DESK not in self.topics and STATE not in self.topics)
        self.assertIn("homeassistant/device/gadgetbase_0011223344/config", self.topics)

    def test_revoked_token_and_recovery(self):
        self.until(lambda: self.topics["gadgetbase/bridge"] == "online")
        self.server.token = "another"
        self.until(lambda: self.topics["gadgetbase/bridge"] == "offline")
        self.assertIn(DESK, self.topics)
        self.server.token = "test-token"
        self.until(lambda: self.topics["gadgetbase/bridge"] == "online")

    def test_server_down_keeps_gadgets(self):
        self.until(lambda: self.topics["gadgetbase/bridge"] == "online")
        self.server.broken = True
        self.until(lambda: self.topics["gadgetbase/bridge"] == "offline")
        self.assertIn(DESK, self.topics)

    def test_broker_restart_republishes(self):
        self.until(lambda: self.topics["gadgetbase/bridge"] == "online")
        self.broker.kill()
        self.broker.wait()
        self.topics.clear()
        self.start_broker()
        self.until(lambda: DESK in self.topics and self.topics["gadgetbase/bridge"] == "online", 15)


if __name__ == "__main__":
    unittest.main()
