"""GadgetBase server의 gadget을 MQTT discovery로 Home Assistant에 보여 준다."""

import json
import os
import queue
import re
import signal
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

import paho.mqtt.client as mqtt

VERSION = "0.1.0"
POLL_SECONDS = float(os.environ.get("POLL_SECONDS", 5))
OPTIONS = os.environ.get("OPTIONS_FILE", "/data/options.json")
SUPERVISOR = os.environ.get("SUPERVISOR_URL", "http://supervisor")

BASE = "gadgetbase"
BRIDGE_TOPIC = f"{BASE}/bridge"
DISCOVERY = "homeassistant/device/gadgetbase_{}/config"
DISCOVERY_RE = re.compile(r"homeassistant/device/gadgetbase_([^/]+)/config")
RESTART_RE = re.compile(rf"{BASE}/([^/]+)/restart")

STATES = {"running": "실행 중", "starting": "시작하는 중", "installing": "설치 중", "waiting": "기다리는 중"}
LINKS = {"restarting": "restart 중", "scheduled": "쉬는 중", "app": "연결하지 않는 app 실행 중"}


def log(text):
    print(time.strftime("%H:%M:%S"), text, flush=True)


def fetch(url, token, method="GET"):
    request = urllib.request.Request(url, method=method, headers={
        "Authorization": f"Bearer {token}", "User-Agent": f"gadgetbase-haos/{VERSION}"})
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.load(response)


def reason(error):
    """server가 {"error": "이유"}로 답했으면 그 이유까지 보여 준다."""
    if isinstance(error, urllib.error.HTTPError):
        try:
            return f"{error.code} {json.load(error)['error']}"
        except (ValueError, KeyError, TypeError, OSError):
            return str(error.code)
    return str(error)


def topic_id(gadget_id):
    return re.sub(r"[^A-Za-z0-9_-]", "_", gadget_id)


def describe(gadget):
    """server가 알려 준 gadget을 HA에 보일 값으로 바꾼다."""
    link = gadget.get("link")
    reported = gadget.get("reported") or {}  # app은 server가 원하는 것이고, 지금 있는 것은 reported에 있다
    app = reported.get("app")
    if link == "restarting":
        status = LINKS[link]
    elif gadget.get("restartWaits"):
        status = "restart 기다리는 중"
    elif link == "open":
        state = reported.get("state")
        status = STATES.get(state, state or "연결됨")
    else:
        status = LINKS.get(link, "끊김")
    # scheduled와 app은 고장이 아니므로 끊김으로 보이지 않게 None(알 수 없음)으로 둔다.
    connected = {"open": "ON", "scheduled": None, "app": None}.get(link, "OFF")
    return {"connected": connected, "status": status,
            "app": f"{app['name']} {app['version']}" if app else "없음"}


def discovery(gadget):
    tid = topic_id(gadget["id"])
    uid = f"gadgetbase_{tid}"

    def entity(platform, key, name, **extra):
        return {"platform": platform, "unique_id": f"{uid}_{key}", "name": name,
                "default_entity_id": f"{platform}.{uid}_{key}".lower(), **extra}

    return {
        "device": {"identifiers": [uid], "name": gadget.get("name") or gadget["id"],
                   "manufacturer": "GadgetBase", "model": gadget.get("model"),
                   "sw_version": gadget.get("bootstrapper"), "serial_number": gadget["id"]},
        "origin": {"name": "GadgetBase Bridge", "sw_version": VERSION,
                   "support_url": "https://github.com/ciecet/gadgetbase-haos"},
        "availability_topic": BRIDGE_TOPIC,
        "state_topic": f"{BASE}/{tid}/state",
        "components": {
            "connection": entity("binary_sensor", "connection", "연결", device_class="connectivity",
                                 value_template="{{ value_json.connected }}"),
            "status": entity("sensor", "status", "상태", icon="mdi:information-outline",
                             value_template="{{ value_json.status }}"),
            "app": entity("sensor", "app", "gadget app", icon="mdi:application-outline",
                          value_template="{{ value_json.app }}"),
            "restart": entity("button", "restart", "restart", device_class="restart",
                              command_topic=f"{BASE}/{tid}/restart"),
        },
    }


class Bridge:
    def __init__(self, server_url, token):
        self.api = server_url.rstrip("/") + "/ha/devices"
        self.token = token
        self.events = queue.Queue()  # MQTT thread가 넣고 run()이 꺼낸다
        self.ids = {}                # topic에 쓰는 ID -> gadget ID
        self.announced = set()       # broker에 discovery가 남아 있는 것
        self.published = {}          # 바뀐 것만 보내기 위한 마지막 값
        self.failures = 0

    def connect(self):
        service = fetch(f"{SUPERVISOR}/services/mqtt", os.environ.get("SUPERVISOR_TOKEN", ""))["data"]
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        if service.get("username"):
            client.username_pw_set(service["username"], service.get("password"))
        if service.get("ssl"):
            client.tls_set()
        client.will_set(BRIDGE_TOPIC, "offline", retain=True)
        client.on_connect = self.on_connect
        client.on_message = self.on_message
        client.connect(service["host"], int(service["port"]))
        client.loop_start()
        self.client = client

    def on_connect(self, client, userdata, flags, code, properties):
        if code.is_failure:
            self.events.put(("refused", str(code)))
            return
        client.subscribe([(f"{BASE}/+/restart", 1), ("homeassistant/device/+/config", 1)])
        self.events.put(("connected", None))

    def on_message(self, client, userdata, message):
        if match := DISCOVERY_RE.fullmatch(message.topic):
            self.events.put(("announced" if message.payload else "removed", match[1]))
        elif match := RESTART_RE.fullmatch(message.topic):
            # retain된 명령은 broker에 다시 붙을 때마다 오므로 따르지 않는다.
            if not message.retain:
                self.events.put(("restart", match[1]))

    def publish(self, topic, payload):
        if self.published.get(topic) != payload:
            self.client.publish(topic, payload, qos=1, retain=True)
            self.published[topic] = payload

    def restart(self, tid):
        gadget_id = self.ids.get(tid)
        if gadget_id is None:
            return
        try:
            fetch(f"{self.api}/{urllib.parse.quote(gadget_id, safe='')}/restart", self.token, "POST")
            log(f"{gadget_id}: restart를 보냈습니다")
        except (OSError, ValueError) as error:
            log(f"{gadget_id}: restart를 보내지 못했습니다: {reason(error)}")

    def poll(self):
        try:
            gadgets = fetch(self.api, self.token)["devices"]
        except (OSError, ValueError, KeyError) as error:
            self.failures += 1
            rejected = isinstance(error, urllib.error.HTTPError) and error.code in (401, 403)
            if self.failures == 1:
                hint = " (설정의 token을 확인해 주세요)" if rejected else ""
                log(f"server에서 gadget 목록을 받지 못했습니다: {reason(error)}{hint}")
            if rejected or self.failures >= 3:  # 잠깐 끊긴 것으로 모두 꺼져 보이지 않게 한다
                self.publish(BRIDGE_TOPIC, "offline")
            return
        if self.failures or not self.published:
            log(f"server에 연결됐습니다. gadget {len(gadgets)}개")
        self.failures = 0

        self.ids = {topic_id(g["id"]): g["id"] for g in gadgets}
        for gadget in gadgets:
            tid = topic_id(gadget["id"])
            self.publish(DISCOVERY.format(tid), json.dumps(discovery(gadget), ensure_ascii=False))
            self.publish(f"{BASE}/{tid}/state", json.dumps(describe(gadget), ensure_ascii=False))
        for tid in self.announced - self.ids.keys():
            log(f"{tid}: server에 없어 HA에서도 지웁니다")
            for topic in (DISCOVERY.format(tid), f"{BASE}/{tid}/state"):
                self.client.publish(topic, None, qos=1, retain=True)
                self.published.pop(topic, None)
            self.announced.discard(tid)
        self.publish(BRIDGE_TOPIC, "online")

    def run(self):
        self.connect()
        connected = False
        next_poll = 0
        while True:
            try:
                kind, value = self.events.get(timeout=max(0, next_poll - time.monotonic()))
            except queue.Empty:
                if connected:
                    self.poll()
                next_poll = time.monotonic() + POLL_SECONDS
                continue
            if kind == "refused":
                raise ConnectionError(f"broker가 거절했습니다: {value}")
            if kind == "connected":
                log("MQTT broker에 연결됐습니다")
                connected = True
                self.published.clear()  # broker가 잊었을 수 있으니 모두 다시 보낸다
                next_poll = time.monotonic() + 0.5  # 남아 있던 discovery를 먼저 받는다
            elif kind == "announced":
                self.announced.add(value)
            elif kind == "removed":
                self.announced.discard(value)
            elif kind == "restart":
                self.restart(value)
                next_poll = 0

    def close(self):
        if client := getattr(self, "client", None):
            if client.is_connected():
                client.publish(BRIDGE_TOPIC, "offline", qos=1, retain=True).wait_for_publish(2)
            client.disconnect()
            client.loop_stop()


def main():
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    with open(OPTIONS) as file:
        options = json.load(file)
    while True:
        bridge = Bridge(options["server_url"], options["token"])
        try:
            bridge.run()
        except (OSError, ValueError, KeyError) as error:
            log(f"MQTT broker에 연결하지 못했습니다. Mosquitto broker가 켜져 있나요? {reason(error)}")
        finally:
            bridge.close()
        time.sleep(10)


if __name__ == "__main__":
    main()
