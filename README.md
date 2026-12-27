# GadgetBase for Home Assistant

GadgetBase의 gadget을 Home Assistant의 기기로 보여 주는 add-on 저장소입니다. prototype입니다.

> Home Assistant는 이제 add-on을 "app"이라고 부릅니다. GadgetBase에서 app은 gadget에 설치하는 프로그램입니다.
> 헷갈리지 않도록 여기서는 앞의 것을 **add-on**, 뒤의 것을 **gadget app**이라고 씁니다.

```
GadgetBase server <-- HTTPS -- add-on -- MQTT --> Mosquitto --> Home Assistant
```

## 설치

Home Assistant OS에서 **Settings > Apps > Install app > Menu > Repositories > Add**에 이 주소를 넣습니다.

```
https://github.com/ciecet/gadgetbase-haos
```

목록에 나타난 **GadgetBase Bridge**를 설치합니다. 준비할 것과 설정은 [설명서](gadgetbase_bridge/DOCS.md)에 있습니다.

## 시험

실제 server, broker, Supervisor가 없어도 됩니다. `mosquitto`와 `paho-mqtt`가 필요합니다.

```
pip install paho-mqtt==2.1.0
python3 test/test_bridge.py
```
