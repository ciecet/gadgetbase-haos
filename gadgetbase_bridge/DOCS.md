# GadgetBase Bridge

GadgetBase server에 있는 gadget을 MQTT로 Home Assistant에 알립니다. gadget마다 기기 하나가 생깁니다.

## 준비

1. **Mosquitto broker** add-on을 설치하고 시작합니다.
2. **Settings > Devices & services**에서 발견된 **MQTT**를 추가합니다.
3. GadgetBase 관리 화면에서 Home Assistant용 token을 만듭니다.

## 설정

| 이름 | 값 |
|---|---|
| `server_url` | GadgetBase 관리 화면의 주소에서 끝의 `/admin`을 뺀 것 |
| `token` | 위에서 만든 token |

broker의 주소와 비밀번호는 Home Assistant가 알려 주므로 적지 않습니다.

## 보이는 것

| 이름 | 뜻 |
|---|---|
| 연결 | server에 연결되어 있는지. 스스로 쉬는 중이거나 연결하지 않는 gadget app이 실행 중이면 "알 수 없음"입니다 |
| 상태 | 실행 중, 설치 중, restart 중, 끊김 등 |
| gadget app | gadget에 설치된 app의 이름과 버전 |
| restart | 누르면 gadget을 restart합니다. 꺼져 있던 gadget은 다음에 연결될 때 restart합니다 |

- 5초마다 server에 묻습니다.
- server에 닿지 않거나 token이 틀리면 모든 gadget이 "사용할 수 없음"이 됩니다. 이유는 **Log** 탭에 있습니다.
- server에서 gadget을 지우면 Home Assistant에서도 사라집니다.
- 이 add-on을 지워도 기기는 broker에 남습니다. MQTT의 기기 화면에서 지웁니다.
