<h1 align="center"><img src="./docs/screenshots/banner.png" alt="Exited" width="100%"></h1>

<p align="center">
  <strong>Gaming VPN client for Windows</strong> · Bring your own NordVPN subscription<br>
  <a href="#english">English</a> · <a href="#한국어">한국어</a> · <a href="#download-and-install">Download</a> · <a href="#다운로드-및-설치">다운로드</a>
</p>

## English

Exited connects you to a NordVPN server for your game's region, shows how your ping compares with your normal connection, and checks for faster VPN routes while you play. **You decide whether to switch servers.**

Exited is an independent client, not the official NordVPN app. You need an **active NordVPN subscription**. Exited doesn't sell subscriptions or operate VPN servers.

Starting with **v0.3**, Exited runs on a native **Rust + Tauri v2** backend with zero Python or .NET runtime dependencies ([Native build & technical guide](docs/NATIVE.md)).

[Quick start](#quick-start) · [Split tunneling](#split-tunneling) · [Auto Mode](#auto-mode) · [Custom servers](#custom-servers) · [Troubleshooting](#troubleshooting) · [Technical details](#technical-details)

### Download and install

You'll need Windows 10 or 11 x64 and administrator access. **No separate VPN app or OpenVPN installation is required** — OpenVPN 2.6 and the WHQL-signed Wintun driver are bundled inside the ZIP.

1. Make sure the [Microsoft Edge WebView2 Runtime](https://developer.microsoft.com/en-us/microsoft-edge/webview2/) is installed (already included on most Windows 10/11 PCs).
2. Download [Exited-0.3-Windows-x64.zip](https://github.com/binu3b3/Exited/releases/download/v0.3/Exited-0.3-Windows-x64.zip) from [GitHub Releases](https://github.com/binu3b3/Exited/releases/latest). The executable is unsigned. Compare `Get-FileHash .\Exited-0.3-Windows-x64.zip` in PowerShell with `SHA256SUMS.txt` before running it.
3. Choose **Extract All** into a new folder. Keep `openvpn` beside `Exited.exe` (it contains the bundled OpenVPN 2.6 + Wintun files). Run `Exited.exe` (it requests administrator privileges automatically).

Exited needs administrator access to create a virtual Wintun adapter and change Windows routes. Only run a build you trust. Disconnect other VPNs and close any running OpenVPN sessions first. Exited starts its bundled OpenVPN process itself.

### Quick start

1. Open Exited and choose **Sign In**. Enter your NordVPN **Service credentials** — these are **not** your usual account email and password — then choose **Save Credentials**. Exited saves them locally, and NordVPN verifies them when the first tunnel opens.
2. Need help finding them? Click **Find NordVPN service credentials** on the sign-in screen to open the built-in interactive guide, or follow the steps below.
3. On **Select game server**, find the region where your game is hosted. If you play on a Tokyo server from Seoul, your destination is **Tokyo**.

![Exited sign-in screen, NordVPN service credentials form and game server selection](./docs/screenshots/onboarding.png)

On first launch, Exited uses Korean on Korean-language Windows and English otherwise.

#### Finding NordVPN service credentials

Click **Find NordVPN service credentials** inside Exited to view the built-in step-by-step walkthrough (or go directly to [Nord Account → Manual setup](https://my.nordaccount.com/dashboard/nordvpn/manual-configuration/)):

1. Sign in to [Nord Account](https://my.nordaccount.com/dashboard/nordvpn/) and select **NordVPN**.
2. Scroll down to **Advanced Settings** and select **Set up NordVPN manually**.
3. Open the **Service credentials** tab.
4. If asked to **Verify email**, enter the code from your email **only on the Nord Account website**.
5. Click **Copy** to the right of **Username** and **Password**, then paste them one at a time into Exited and choose **Save Credentials**.

![In-app Nord Account step-by-step guide showing Set up NordVPN manually, Service credentials and Copy buttons](./docs/screenshots/nord-guide.png)

*Built-in Nord Account guide opened from Find NordVPN service credentials. Use Open Nord Account inside the guide to visit `my.nordaccount.com`.*

> **Selecting a card starts a VPN connection immediately.** Manual connections stay on the VPN even if Direct is faster. Choose **Disconnect** to return to your normal route.

| What you want | What to do |
| --- | --- |
| Connect the whole PC | Select a region card. **Full VPN** is the default for manual connections and changes the PC's default IPv4 internet route. |
| Keep other destinations on your usual connection | Choose **Edit** before selecting a region. Set up [split tunneling](#split-tunneling), then connect. |
| Test a known address | Use [Add Custom IP](#custom-servers) to save the destination, then select its card. |
| Find a server that changes each match | Start [Auto Mode](#auto-mode). It tries a split tunnel and can return to Direct automatically. |

### Split tunneling

1. Choose **Edit**, open the region, then set **VPN Routing Mode** to **Split Tunnel (App / Game Only)**.
2. Leave **Target Applications** empty for automatic game detection. To pick apps yourself, use **Choose App** or type an executable name such as `Game.exe` and click **Add**. You can save up to eight apps per card.
3. Scroll down to **Save**, leave edit mode with **Done**, then select the card to connect. Check for **Connected** and **Split Tunnel** on the dashboard.

Exited routes the test IP and the public server IPs it detects for the chosen apps or games. **Routes apply to IP addresses, not just to one process.** Another app using the same destination IP can also go through the tunnel.

![Optional split tunnel setup for Game.exe, connection progress and the Faster route found banner](./docs/screenshots/routes.png)

*Example with split tunneling enabled manually. The default is Full VPN. Screenshots use sample data, not benchmark results.*

### Reading the dashboard

- **Direct** is the ping measured before connecting. The large number is the current ping to the test destination. A regional test server is not necessarily your match server, so in-game ping can differ.
- **Faster route found** compares a backup VPN server with your current VPN, not with Direct. In the example, Direct was 47.8 ms, the current VPN averaged 32.1 ms, and the suggested route measured 24.0 ms. That's an estimated 8.1 ms improvement over the current VPN.
- **Switch** disconnects and reconnects to the suggested server. This can interrupt a match. Choose **×** to dismiss the suggestion and stay connected. Exited won't switch just because it found a faster server.
- **Back** leaves the session running. Click the bottom status bar or the status at the top to return. Choose **Disconnect** to end the VPN session or **Stop Monitoring** to end a Direct session.

**Exited has no kill switch.** IPv6 and DNS traffic can bypass the tunnel. If the tunnel drops, Exited tries to restore normal routing. Traffic can continue outside the VPN.

### Auto Mode

> **Experimental.** Tested with **League of Legends**, **VALORANT**, and **Counter-Strike 2** (including Valve Steam Datagram Relay unconnected UDP traffic). Other games use automatic socket and UDP flow heuristics.

Choose **Auto Mode → Start** before joining a match. A game name or **Game detected** means Exited sees the process. It can still be waiting for a match server. Try a practice match first and check your game's VPN rules.

1. Once Exited identifies the server, it measures Direct, **opens a split tunnel**, then measures again through the VPN.
2. If both measurements are available and the VPN saves **less than 3 ms**, Exited closes the tunnel and monitors Direct. For example, 40 ms direct and 38 ms over VPN means a return to Direct. A brief VPN connection followed by **Monitoring** is expected in this case.
3. When Exited detects the end of the match, it ends the session and waits for the next one. Choose **Stop Auto Mode** to stop waiting.

If detection stalls, click **Choose application** and select the game executable rather than its launcher. Use **Change** to choose a different app or **Auto** to restore automatic detection. You can also stop Auto Mode and select a region manually.

### Custom servers

Choose **Add Custom IP** below the region cards. Give the card a name and enter a public IPv4 address or hostname. This is the destination to measure, not a replacement VPN server.

| Ping method | When to use it |
| --- | --- |
| **ICMP Ping** | The host replies to ordinary ping requests. |
| **TCP Port** | You know a listening port. Enter `host:port`, for example `server.example.com:443`. The default port is `443`. |
| **GameLift UDP** | The destination is a compatible GameLift ping endpoint, not an arbitrary UDP game server. |

Choose a routing mode and optionally a preferred VPN city, then **Save**. Use **Edit** to change or delete a card. **Reset Defaults** removes custom cards and restores the 12 built-in regions.

### Troubleshooting

| Symptom | What to try |
| --- | --- |
| **Admin Required** or OpenVPN already running | Click **Admin Required** to relaunch with elevated permissions. Disconnect any other VPN and close its OpenVPN client. |
| Blank window or missing files | Repair WebView2. For the ZIP, extract the entire folder again and check for `_internal`. |
| Saved credentials but authentication failed | Verify the manual setup credentials and subscription. After repeated attempts, wait about 30 seconds and check your account's simultaneous connection limit. |
| **Catalog error** or no replies | Check internet access and whether your network allows OpenVPN UDP and GameLift probes. For a custom target, confirm the method and port. |
| VPN ping is higher or no suggestion appears | A faster route isn't guaranteed. Choose **Disconnect** if Direct is better. To test again, select the card after disconnecting. |

### Technical details

<details>
<summary>How Exited selects servers and checks backup routes</summary>

Exited tests one representative per IPv4 `/24` subnet in NordVPN's OpenVPN UDP catalog, then retests candidates for your destination. It can reuse the first pass for up to three minutes. The time beside the node count covers that pass, not the full connection.

Manual connections take three Direct samples and try the top VPN candidate. If a route fails, Exited can try up to two alternatives. When Wintun and backup candidates are available, Exited waits about 15 seconds after connecting before checking up to two alternatives through a separate temporary tunnel. Those checks don't move your active session to another server.

A backup needs at least three replies and at most 10% packet loss. Exited compares its median ping with the current VPN's average when available. It suggests a switch for a gain of at least 8 ms, or at least 5 ms **and** 10%. The Auto Mode 3 ms rule is a separate decision about keeping the VPN versus Direct.

The 12 region cards use AWS GameLift ping endpoints on UDP `7770`: Tokyo, Seoul, Singapore, Osaka, Hong Kong, Sydney, Oregon, Northern California, Los Angeles, Chicago, Frankfurt and London. Auto Mode tries the match server first and can use a regional endpoint if the server doesn't answer.

The dashboard shows the last 60 seconds of ping, jitter, packet loss and traffic. Traffic totals cover the network adapter, not just the game.

</details>

<details>
<summary>Privacy, saved credentials, updates and removal</summary>

Exited uses its former name for the settings folder. Open `%LOCALAPPDATA%\RoutePilot` in File Explorer. Windows DPAPI protects the service credentials in `credentials.dat` for the current Windows user. `routes.json` contains settings, custom destinations and saved app names. Don't attach either file to an issue. Redact IP addresses from screenshots.

Game detection can inspect local processes, command-line arguments, network connections and game logs. To locate a game or custom server, Exited checks known address ranges and reverse DNS. If needed, it sends the destination IP to `ipwho.is` over HTTPS. Exited fetches NordVPN server data and profiles from `api.nordvpn.com` and `downloads.nordcdn.com`.

- To forget your login, disconnect and stop Auto Mode, then click the key icon in the title bar. This deletes the local copy only.
- To update, close Exited and extract the new ZIP into a fresh folder. Your saved settings stay in place.
- To remove Exited, disconnect, close it and delete the extracted folder. Delete the two files above if you also want to erase saved data.

</details>

<details>
<summary>Run and build from source</summary>

Install 64-bit Python 3.12 and the WebView2 Runtime, then open PowerShell in the repository root. Use an elevated terminal for live VPN connections. Running `scripts\build_release.py` automatically downloads and verifies OpenVPN 2.6.22 and Wintun 0.14.1 into `vendor\openvpn` before packaging the standalone ZIP.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe src\main.py
.\.venv\Scripts\python.exe -X utf8 scripts\build_release.py
```

[Build a ZIP and contribute](./CONTRIBUTING.md) · [Architecture](./docs/ARCHITECTURE.md) · [UI contract](./docs/UI_CONTRACT.md) · [Game detection](./docs/GAME_FRAMEWORK.md)

</details>

---

## 한국어

Exited는 게임 서버 지역에 맞춰 NordVPN에 연결하고, 평소 인터넷 회선과 비교해 핑이 얼마나 달라졌는지 보여 주는 Windows용 게임 VPN 클라이언트입니다. 연결 중 더 빠른 VPN 서버를 찾으면 알려 줍니다. **서버를 바꿀지는 직접 결정합니다.**

Exited는 NordVPN 공식 앱이 아닙니다. 자체 VPN 서버나 구독권을 제공하지 않으므로 **사용 중인 NordVPN 구독이 필요합니다.**

[다운로드 및 설치](#다운로드-및-설치) · [빠른 시작](#빠른-시작) · [분할 터널](#분할-터널) · [자동 모드](#자동-모드) · [사용자 지정 서버](#사용자-지정-서버) · [문제 해결](#문제-해결) · [상세 안내](#상세-안내) · [English](#english)

### 다운로드 및 설치

Windows 10 또는 11 x64와 관리자 권한이 필요합니다. **별도의 NordVPN 공식 앱이나 OpenVPN 설치가 필요 없습니다.** OpenVPN 2.6과 WHQL 서명된 Wintun 드라이버가 ZIP 안에 함께 내장되어 있어 압축만 풀면 바로 실행됩니다.

1. [Microsoft Edge WebView2 런타임](https://developer.microsoft.com/ko-kr/microsoft-edge/webview2/)이 설치되어 있는지 확인하세요(대부분의 Windows 10/11 PC에 기본 설치되어 있습니다).
2. [GitHub Releases](https://github.com/binu3b3/Exited/releases/latest)에서 [Exited-0.3-Windows-x64.zip](https://github.com/binu3b3/Exited/releases/download/v0.3/Exited-0.3-Windows-x64.zip)을 받으세요. 실행 파일은 코드 서명되지 않았습니다. PowerShell에서 `Get-FileHash .\Exited-0.3-Windows-x64.zip` 결과를 `SHA256SUMS.txt`와 비교하세요.
3. **모두 압축 풀기**로 새 폴더에 압축을 푸세요. `openvpn` 폴더(내장 OpenVPN 2.6·Wintun 포함)는 `Exited.exe` 옆에 그대로 두세요. `Exited.exe`를 실행하면 관리자 권한을 자동으로 요청합니다.

Exited는 가상 Wintun 네트워크 어댑터를 만들고 Windows 경로를 변경할 때 관리자 권한을 사용합니다. 출처를 신뢰할 수 있는 파일만 실행하세요. 먼저 다른 VPN과 실행 중인 OpenVPN 연결을 종료하세요. 내장된 OpenVPN은 Exited가 직접 실행합니다.

### 빠른 시작

1. Exited를 열고 **Sign In**을 누르세요. NordVPN **Service credentials**(서비스 자격 증명)를 붙여 넣고 **자격 증명 저장**을 누르세요. **평소 로그인에 쓰는 이메일과 비밀번호가 아닙니다.** 입력 정보는 이 PC에 암호화 저장되며, 실제 NordVPN 인증은 처음 터널을 열 때 진행합니다.
2. 계정 확인 방법이 헷갈린다면 로그인 화면 아래의 **NordVPN 서비스 계정 확인**을 눌러 앱 안의 단계별 가이드를 확인하거나 아래 순서를 따르세요.
3. **게임 서버 선택** 화면에서 게임 서버가 있는 지역을 찾으세요. 서울에서 도쿄 서버에 접속한다면 목적지는 **도쿄**입니다.

![Exited 시작 화면, NordVPN 서비스 자격 증명 입력, 게임 서버 선택](./docs/screenshots/onboarding-ko.png)

처음 실행할 때 Windows 표시 언어가 한국어이면 한국어로, 그 외에는 영어로 표시됩니다.

#### NordVPN 서비스 자격 증명 찾기

Exited 로그인 화면에서 **NordVPN 서비스 계정 확인**을 누르면 앱 안에서 단계별 모션 가이드를 볼 수 있습니다. ([Nord Account 수동 설정](https://my.nordaccount.com/dashboard/nordvpn/manual-configuration/) 페이지로 바로 이동할 수도 있습니다.)

1. [Nord Account](https://my.nordaccount.com/dashboard/nordvpn/)에 로그인한 뒤 **NordVPN**을 선택하세요.
2. 아래로 스크롤해 **Advanced Settings**에서 **Set up NordVPN manually**를 누르세요.
3. 수동 설정 화면에서 **Service credentials** 탭을 선택하세요.
4. **Verify email** 단계가 나오면 이메일로 받은 인증 코드는 **Nord Account 웹사이트에만** 입력하세요.
5. **Username**과 **Password** 오른쪽의 **Copy**를 눌러 Exited의 각 입력란에 하나씩 붙여넣고 **자격 증명 저장**을 누르세요.

![Exited 앱 내 Nord Account 단계별 가이드 — Set up NordVPN manually, Service credentials, Copy 버튼 안내](./docs/screenshots/nord-guide-ko.png)

*로그인 화면의 NordVPN 서비스 계정 확인을 누르면 앱 안에 열리는 단계별 가이드입니다. 안내 창 아래의 Nord Account 열기를 누르면 `my.nordaccount.com`이 브라우저에서 열립니다.*

> **카드를 누르면 확인 창 없이 VPN 연결이 바로 시작됩니다.** 수동 연결은 직결이 더 빨라도 VPN을 유지합니다. 원래 회선으로 돌아가려면 **연결 해제**를 누르세요.

| 원하는 연결 방식 | 선택 방법 |
| --- | --- |
| PC 전체에 VPN 적용 | 지역 카드를 누르세요. 수동 연결의 기본값은 **전체 VPN**으로, PC의 기본 IPv4 인터넷 경로가 바뀝니다. |
| 게임이나 특정 앱의 목적지만 VPN에 연결 | 지역 카드를 누르기 전에 **편집**에서 [분할 터널](#분할-터널)을 설정하세요. |
| 알고 있는 서버 주소까지 측정 | [Custom IP 추가](#사용자-지정-서버)로 목적지를 저장한 뒤 새 카드를 누르세요. |
| 매치마다 달라지는 서버를 자동으로 찾기 | [Auto Mode](#자동-모드)를 시작하세요. 분할 터널을 시험한 뒤 직결로 자동 복귀할 수 있습니다. |

### 분할 터널

1. **편집**을 누르고 지역을 선택하세요. **VPN 라우팅 방식**에서 **분할 터널 (앱·게임 전용)** 옵션을 고르세요.
2. 자동으로 게임을 감지하려면 **분할 터널 대상 앱**을 비워 두세요. 직접 지정하려면 **앱 선택**을 누르거나 `Game.exe`처럼 실행 파일 이름을 입력하고 **추가**를 누르세요. 카드마다 최대 8개까지 저장할 수 있습니다.
3. 아래로 스크롤해 **저장**을 누르고 **완료**로 편집을 끝내세요. 카드를 눌러 연결한 뒤 대시보드에서 **연결됨**과 **분할 터널** 표시를 확인하세요.

Exited는 측정 대상 IP와 게임 또는 선택한 앱에서 감지한 공인 서버 IP를 VPN으로 보냅니다. **경로는 프로그램이 아니라 목적지 IP에 적용됩니다.** 다른 앱이 같은 IP에 접속하면 해당 트래픽도 VPN을 거칠 수 있습니다.

![Game.exe 분할 터널 설정, VPN 연결 진행 과정, 더 빠른 경로 발견 배너](./docs/screenshots/routes-ko.png)

*분할 터널을 직접 설정한 예시입니다. 기본값은 전체 VPN입니다. 화면의 수치는 설명용 예시이며 실제 성능 측정 결과가 아닙니다.*

### 대시보드 읽는 법

- **직결**은 VPN 연결 전에 측정한 핑입니다. 큰 숫자는 측정 대상까지의 현재 핑입니다. 지역별 측정 서버와 실제 매치 서버가 다르면 게임 안에서 보이는 핑도 달라질 수 있습니다.
- **더 빠른 경로 발견** 배너는 다른 VPN 서버를 현재 VPN과 비교합니다. 위 예시에서 직결은 47.8ms, 현재 VPN 평균은 32.1ms, 추천 경로는 24.0ms입니다. 배너의 8.1ms는 현재 VPN 평균보다 얼마나 빠른지를 나타냅니다.
- **전환**을 누르면 기존 연결을 끊고 추천 서버에 다시 연결합니다. 경기 중에는 접속이 끊길 수 있습니다. 지금 경로를 유지하려면 배너의 **×** 버튼을 누르세요. 더 빠른 서버를 발견해도 자동으로 바꾸지 않습니다.
- **돌아가기**를 눌러도 세션은 유지됩니다. 하단 상태 표시줄이나 상단 연결 상태를 누르면 대시보드로 돌아옵니다. VPN을 끄려면 **연결 해제**, 직결 모니터링을 끝내려면 **모니터링 중지**를 누르세요.

**Exited에는 킬 스위치가 없습니다.** IPv6와 DNS 트래픽은 VPN을 우회할 수 있습니다. 터널이 끊기면 기본 경로 복구를 시도하므로 VPN을 거치지 않고 통신이 이어질 수 있습니다.

### 자동 모드

> **Auto Mode는 실험 기능입니다.** 지금까지 **리그 오브 레전드**와 **발로란트**에서만 테스트했습니다. 모든 온라인 PC 게임에서 자동 감지가 가능하도록 테스트 범위를 넓혀 갈 계획입니다. 다른 게임에서는 아직 동작을 확인하지 않았습니다.

매치에 들어가기 전에 **Auto Mode → 시작**을 누르세요. 게임 이름이나 **게임 감지됨**이 표시되면 게임 실행을 확인한 상태입니다. 로비에서는 아직 매치 서버를 기다리는 중일 수 있습니다. 게임의 VPN 이용 정책을 확인하고 연습 경기에서 먼저 테스트하세요.

1. 매치 서버를 찾으면 직결 핑을 잰 뒤 **분할 터널을 먼저 열고** VPN 경유 핑을 다시 측정합니다.
2. 두 측정값이 모두 있고 VPN으로 줄어든 핑이 **3ms 미만**이면 터널을 닫고 직결 상태를 모니터링합니다. 예를 들어 직결 40ms, VPN 38ms라면 차이가 2ms이므로 직결로 돌아갑니다. 이때 VPN이 잠깐 연결됐다가 **모니터링**으로 바뀌는 것은 정상입니다.
3. 매치 종료를 감지하면 세션을 끝내고 다음 매치를 기다립니다. 대기를 끝내려면 **Auto Mode 중지**를 누르세요.

게임을 찾지 못하면 **앱 직접 선택**을 눌러 런처 대신 실제 게임 실행 파일을 지정하세요. **변경**으로 다른 앱을 고르거나 **자동**을 눌러 자동 감지로 돌아갈 수 있습니다. Auto Mode를 중지하고 지역을 직접 선택해도 됩니다.

### 사용자 지정 서버

지역 카드 아래의 **Custom IP 추가**를 선택하세요. 이름과 공인 IPv4 주소 또는 호스트명을 입력합니다. 여기서 지정하는 주소는 핑을 측정할 목적지이며, NordVPN 대신 사용할 VPN 서버가 아닙니다.

| 핑 측정 방식 | 선택 기준 |
| --- | --- |
| **ICMP 핑** | 일반 핑 요청에 응답하는 서버에 사용하세요. |
| **TCP 포트** | 접속 가능한 포트를 안다면 `server.example.com:443`처럼 입력하세요. 포트를 생략하면 `443`을 사용합니다. |
| **GameLift UDP** | GameLift 핑 요청에 응답하는 서버에만 사용하세요. 모든 UDP 게임 서버에서 쓸 수 있는 방식은 아닙니다. |

라우팅 방식을 고르고 필요하면 선호 VPN 도시를 지정한 뒤 **저장**을 누르세요. 카드를 바꾸거나 삭제하려면 **편집**을 누르세요. **기본 복원**은 직접 추가한 카드를 모두 지우고 기본 지역 12곳을 복원합니다.

### 문제 해결

| 증상 | 확인할 사항 |
| --- | --- |
| **관리자 권한** 표시 또는 OpenVPN 실행 중 오류 | **관리자 권한** 표시를 눌러 권한을 높여 다시 실행하세요. 다른 VPN 연결을 끊고 해당 OpenVPN 클라이언트를 종료하세요. |
| 빈 창이 뜨거나 파일을 찾지 못함 | WebView2를 복구하세요. ZIP 배포본은 압축을 전부 풀었는지, `_internal` 폴더가 있는지 확인하세요. |
| 저장 후 인증 실패 | 수동 설정용 서비스 자격 증명과 구독 상태를 확인하세요. 여러 번 시도했다면 약 30초 뒤에 다시 시도하고 계정의 동시 접속 한도를 확인하세요. |
| **목록 오류** 또는 측정 응답 없음 | 인터넷 연결과 네트워크의 OpenVPN UDP 및 GameLift 통신 허용 여부를 확인하세요. 직접 추가한 서버라면 측정 방식과 포트도 확인하세요. |
| VPN 핑이 더 높거나 경로 제안이 안 뜸 | 항상 더 빠른 경로가 있는 것은 아닙니다. 직결이 더 빠르면 **연결 해제**를 누르세요. 다시 측정하려면 연결을 끊은 뒤 카드를 다시 선택하세요. |

### 상세 안내

<details>
<summary>서버 선정 방식과 백그라운드 경로 점검</summary>

NordVPN의 OpenVPN UDP 서버 목록을 받아 IPv4 `/24` 대역마다 대표 서버 하나를 측정한 뒤 목적지에 맞는 후보를 다시 점검합니다. 첫 측정 결과는 최대 3분간 재사용합니다. 노드 수 옆에 표시되는 시간은 첫 측정에 걸린 시간이며 전체 연결 시간이 아닙니다.

수동 연결은 직결 핑을 세 번 측정한 뒤 1순위 VPN 서버로 연결을 시도합니다. 경로에 문제가 있으면 다른 후보를 최대 두 개까지 시도할 수 있습니다. Wintun을 사용할 수 있고 남은 후보가 있으면 연결 후 약 15초 뒤에 별도 임시 터널로 최대 두 개의 후보를 점검합니다. 이 점검만으로 현재 세션이 다른 서버로 전환되지는 않습니다.

후보 경로는 응답이 3개 이상이고 패킷 손실률이 10% 이하여야 합니다. 현재 VPN의 평균 핑이 있으면 후보의 중앙값과 비교합니다. 후보가 **8ms 이상** 빠르거나, **5ms 이상이면서 10% 이상** 빠르면 전환을 제안합니다. Auto Mode에서 직결과 VPN을 비교하는 3ms 기준과는 별개입니다.

기본 지역 12곳은 도쿄, 서울, 싱가포르, 오사카, 홍콩, 시드니, 오리건, 북캘리포니아, 로스앤젤레스, 시카고, 프랑크푸르트, 런던입니다. 각 지역의 AWS GameLift 측정 서버에 UDP `7770` 포트로 요청을 보냅니다. Auto Mode는 실제 매치 서버를 먼저 측정하고, 응답이 없으면 지역별 측정 서버를 대신 사용할 수 있습니다.

대시보드는 최근 60초의 핑, 지터(핑의 변동 폭), 패킷 손실률, 트래픽을 보여 줍니다. 전송량은 게임뿐 아니라 해당 네트워크 어댑터 전체를 기준으로 합니다.

</details>

<details>
<summary>개인정보, 계정 저장, 업데이트 및 삭제</summary>

Exited는 설정 폴더에 이전 이름인 `RoutePilot`을 사용합니다. 파일 탐색기에서 `%LOCALAPPDATA%\RoutePilot`을 여세요. `credentials.dat`에는 현재 Windows 사용자 계정의 DPAPI로 암호화한 서비스 자격 증명이 저장됩니다. `routes.json`에는 설정, 사용자 지정 주소, 저장한 앱 이름이 들어 있습니다. 공개 이슈에 두 파일을 첨부하지 말고 스크린샷에서는 IP 주소를 가리세요.

게임 감지 과정에서 실행 중인 프로세스, 실행 인자, 네트워크 연결, 게임 로그를 확인할 수 있습니다. 게임 서버나 사용자 지정 서버의 위치를 찾을 때는 알려진 IP 대역을 확인하고 역방향 DNS를 조회합니다. 필요하면 목적지 IP를 `ipwho.is`에 HTTPS로 전송합니다. NordVPN 서버 정보와 연결 프로필은 `api.nordvpn.com`과 `downloads.nordcdn.com`에서 가져옵니다.

- 저장한 계정을 지우려면 연결을 해제하고 Auto Mode를 중지한 뒤 제목 표시줄의 열쇠 아이콘을 누르세요. 이 PC에 저장된 정보만 삭제됩니다.
- 업데이트하려면 앱을 종료하고 새 폴더에 최신 ZIP을 푸세요. 기존 설정은 유지됩니다.
- 삭제하려면 연결을 해제하고 앱을 종료한 뒤 압축을 푼 폴더를 삭제하세요. 저장한 계정과 설정까지 지우려면 위 파일 두 개도 삭제하세요.

</details>

<details>
<summary>소스에서 실행하고 빌드하기</summary>

64비트 Python 3.12와 WebView2 런타임을 설치하고 프로젝트 루트에서 PowerShell을 여세요. 실제 VPN에 연결하려면 관리자 권한이 필요합니다. `scripts\build_release.py`를 실행하면 공식 OpenVPN 2.6.22와 Wintun 0.14.1을 자동으로 받아 SHA-256 검증 후 `vendor\openvpn`에 배치하고 독립 실행 ZIP으로 패키징합니다.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe src\main.py
.\.venv\Scripts\python.exe -X utf8 scripts\build_release.py
```

[ZIP 빌드 및 기여 방법](./CONTRIBUTING.md) · [아키텍처](./docs/ARCHITECTURE.md) · [UI 연동 규격](./docs/UI_CONTRACT.md) · [게임 감지](./docs/GAME_FRAMEWORK.md)

</details>

[English](#english) · [한국어 처음으로](#한국어) · [Security](./SECURITY.md) · [MIT license](./LICENSE) · [Third-party notices](./THIRD_PARTY_NOTICES.md)
