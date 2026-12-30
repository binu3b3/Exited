/* Exited desktop UI */
(() => {
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const view = $('#view');
  const modalHost = $('#modal-host');

  const clamp = (v, a = 0, b = 1) => Math.max(a, Math.min(b, v));
  const fmt = (v, d = 0) => {
    if (v == null || !Number.isFinite(Number(v))) return '—';
    const n = Number(v);
    const clean = Math.abs(n) < 0.5 * Math.pow(10, -d) ? 0 : n;
    return clean.toFixed(d);
  };
  const esc = (str) => String(str ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
  const median = (a) => {
    if (!a.length) return null;
    const s = [...a].sort((x, y) => x - y);
    const m = s.length >> 1;
    return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
  };

  /* ---------- i18n (English default; Korean only when PC OS is Korean) ---------- */
  const STR = {
    en: {
      mode_verify: 'Verify',
      mode_verify_tip: 'Verify top candidates through live VPN tunnels (~20–25s)',
      pill_disconnected: 'Disconnected',
      pill_admin: 'Admin Required',
      pill_saving: 'Saving',
      pill_scanning: 'Scanning',
      pill_selecting: 'Selecting',
      pill_verifying: 'Verifying',
      pill_ready: 'Ready',
      pill_preparing: 'Preparing',
      pill_connecting: 'Connecting',
      pill_monitoring: 'Monitoring',
      pill_connected: 'Connected',
      pill_auto: 'Auto Mode',
      tb_cred: 'Reset credentials',
      tb_update: 'Update {ver}',
      tb_update_tip: 'New release {ver} available on GitHub Releases',
      tb_min: 'Minimize',
      tb_close: 'Close',
      intro_welcome: 'Welcome to',
      intro_tagline: 'Precision low-latency game routing',
      intro_begin: 'Sign In',
      intro_back: 'Back',
      intro_skip: 'Skip',
      intro_aria: 'Welcome to Exited',
      onb_title: 'Connect NordVPN Account',
      onb_desc: 'Enter your <b>Manual Setup</b> service credentials from the NordVPN dashboard (different from your email login).',
      onb_user: 'Service Username',
      onb_pass: 'Service Password',
      onb_show_pw: 'Toggle password visibility',
      onb_login: 'Save Credentials',
      onb_fine: 'Encrypted locally via Windows DPAPI · never stored in plaintext',
      onb_link: 'Find NordVPN service credentials ↗',
      onb_corrupt: 'Saved credentials are corrupted. Please enter them again.',
      onb_err_user: 'Enter your service username',
      onb_err_pass: 'Check your service password',
      onb_err_save: 'Could not save credentials.',
      onb_saving: 'Saving',
      onb_checking: 'Checking credential format',
      onb_encrypting: 'Encrypting in Windows secure storage (DPAPI)',
      onb_saved: 'Saved locally',
      onb_saved_sub: 'Stored securely on this PC · authenticated on VPN connect',
      sel_title: 'Select game server',
      sel_nodes: '{n} nodes · {s}s',
      sel_nodes_ready: '{n} nodes ready',
      sel_cat_err: 'Catalog error',
      sel_syncing: 'Syncing…',
      sel_elevate: 'Run as Admin',
      sel_edit: 'Edit',
      sel_done: 'Done',
      sel_reset: 'Reset Defaults',
      sel_edit_hint: 'Edit, add, or remove any server template',
      sel_add_ip: 'Add Custom IP',
      auto_title: 'Auto Mode',
      auto_exp: 'Experimental',
      auto_sub: 'Auto-detect game match server & connect lowest ping',
      auto_start: 'Start',
      auto_watch_title: 'Watching for Game Match',
      auto_watch_desc: 'Launch your game and start a match. For League of Legends, Exited automatically triggers right after Champion Select when joining the match server.',
      auto_lobby_badge: '{game} client detected · Waiting for match start',
      auto_locating_title: 'Locating Match Server',
      auto_game_lbl: 'Detected Game',
      auto_ip_lbl: 'Match Server IP',
      auto_loc_lbl: 'Detected Location',
      auto_locating_val: 'Locating…',
      auto_pending: 'Pending',
      auto_mode_lbl: 'Route Mode',
      auto_stop: 'Stop Auto Mode',
      auto_fb_q: 'Game not detected?',
      auto_fb_act: 'Choose application.',
      auto_app_change: 'Change',
      auto_app_clear: 'Auto',
      app_pick_title: 'Choose Application',
      app_pick_sub: 'Select an app to route via Split Tunnel',
      app_pick_search: 'Filter running apps or type .exe…',
      app_pick_browse: 'Browse .exe',
      app_pick_refresh: 'Refresh',
      app_pick_add: 'Add',
      app_pick_empty: 'No matching running apps. Type an .exe name above or browse.',
      app_pick_game: 'Game',
      app_pick_live: '{n} live',
      app_pick_idle: 'Running',
      app_pick_done: 'Done',
      scan_title: '{name} Route Scan',
      scan_init: 'Scanning global VPN entrances',
      scan_p1: 'Entrance Scan',
      scan_p1_t: '~1s',
      scan_p2_v: 'Tunnel Verify',
      scan_p2_vt: '~20s',
      scan_p3: 'Connect',
      scan_p3_t: '1-Click',
      scan_fcl_prep: 'Preparing /24 subnet scan',
      scan_fcl_run: 'Scanning /24 subnets {seen} / 480…',
      scan_fcl_done: '/24 subnets {alive} / {total} · {servers} servers',
      scan_lh_wait: 'Waiting for candidates',
      scan_lh_ver: 'Direct + top {n} candidates',
      scan_cols: 'Entry · Probes · Median',
      scan_low: 'Low',
      scan_high: 'High',
      scan_note_init: 'Measuring ~5,000 global VPN nodes in parallel without opening tunnels',
      scan_note_ver: 'Split-tunnel test: only ping packets use VPN — your other PC connections stay untouched',
      scan_cancel: 'Cancel',
      st_wait: 'Wait',
      st_tunnel: 'Tunnel',
      st_recv: 'Verify',
      st_retry: 'Retry',
      st_probe: 'Probe',
      st_measure: 'Ping',
      st_excl: 'Drop',
      st_base: 'Base',
      st_done: 'Done',
      st_ready: 'Ready',
      st_best: 'Best',
      rdy_direct_t: 'Your Direct Route is Fastest',
      rdy_opt_t: '{name} Optimal Route',
      rdy_direct_s: 'Monitoring live ping without VPN',
      rdy_ver_s: '{n} candidates verified · lowest median under 10% loss',
      rdy_direct_badge: 'Direct Best',
      rdy_vs_direct: 'vs Direct <s>{ms}</s> ms',
      rdy_base_done: 'Baseline measured',
      rdy_my_pc: 'My PC',
      rdy_local_isp: 'Local ISP',
      rdy_game_srv: 'Game Server',
      rdy_fail: 'Failed',
      rdy_loss: 'Loss {p}%',
      rdy_base: 'Base',
      rdy_row_tip: 'Click to connect via this route',
      rdy_start_mon: 'Start Monitoring',
      rdy_connect_via: 'Connect via {label}',
      rdy_auto_note: 'Full PC routing activates only when you click Connect · auto failover to #2',
      rdy_rescan: 'Rescan',
      cs_d1: 'Check current route', cs_d1_s: 'Default gateway',
      cs_d2: 'Connect probe target', cs_d2_s: 'Live probe',
      cs_d3: 'Start telemetry', cs_d3_s: '1s interval',
      cs_v1: 'Open OpenVPN tunnel', cs_v1_s: 'UDP 53 · TLS-Crypt',
      cs_v2: 'Virtual adapter', cs_v2_s: 'WINTUN / DCO',
      cs_v3: 'Apply IPv4 routes', cs_v3_s: '0.0.0.0/1 · 128.0.0.0/1',
      cs_v4: 'Verify traffic',
      cs_fast_select: 'Select fastest node', cs_fast_select_s: '5,000-node cache',
      cs_fast_note: 'Connects to #1 immediately · checks backup routes in background',
      cs_failover: 'Automatic failover to #2 verified server on error',
      br_title: 'Faster route found',
      br_switch: 'Switch',
      br_dismiss: 'Dismiss',
      br_probing: 'Checking {label}…',
      br_cooldown: 'Background route check queued',
      con_direct_s: 'Direct · Live monitoring without VPN',
      con_vpn_s: 'via {label} {city} · OpenVPN · {driver}',
      con_split_tag: 'Split Tunnel',
      con_full_tag: 'Full VPN',
      con_connected: 'Connected',
      con_direct_base: 'Baseline {dir} ms',
      con_saved_cmp: 'Direct <s>{dir}</s> → <span id="cur2">{cur}</span> · <span id="pct">{pct}</span>% faster',
      con_slower_cmp: 'Direct {dir} → <span id="cur2">{cur}</span> · +<span id="pct">{pct}</span>% slower',
      con_same_cmp: 'Direct {dir} → <span id="cur2">{cur}</span>',
      con_live_meas: 'Measuring live latency',
      con_game_det: 'Detecting active game',
      con_game_sub: 'Scanning game processes & sockets · 2s interval',
      con_via_vpn: 'Via VPN',
      con_direct_tag: 'Direct',
      con_running: 'Running',
      con_lobby_wait: 'Waiting for match server (Lobby)',
      con_telemetry: 'Live Telemetry',
      con_window: '1s · Last 60s',
      con_ping: 'Ping',
      con_jitter: 'Jitter',
      con_loss: 'Packet Loss',
      con_loss_total: 'Total',
      con_traffic: 'Traffic / s',
      con_def_nic: 'Default NIC',
      con_vpn_nic: 'VPN Adapter',
      con_path_direct: 'Direct ISP · No VPN',
      con_path_vpn: 'Tunnel {tip} · {drv} · {ip} {city}',
      con_route_ok: 'Routing OK',
      con_route_chk: 'Check Route',
      con_session: 'Session',
      con_data: 'Transferred',
      con_load: 'Load',
      con_change: 'Back',
      con_stop_mon: 'Stop Monitoring',
      con_disconnect: 'Disconnect',
      dock_direct: 'Direct Monitoring',
      dock_split: 'Split · Click for status',
      dock_full: 'Full VPN · Click for status',
      mod_add_title: 'Add Custom IP',
      mod_edit_title: 'Edit Server',
      mod_icon: 'Icon',
      mod_tab_flag: 'Flag',
      mod_tab_emoji: 'Emoji',
      mod_tab_img: 'Image',
      mod_emoji_ph: 'Paste emoji or 1–3 chars (e.g. 🎮)',
      mod_img_btn: 'Choose Image',
      mod_img_hint: 'PNG, JPG, WebP, or SVG (auto-resized)',
      mod_name: 'Server Name',
      mod_name_ph: 'e.g. LoL NA, Custom Tokyo',
      mod_addr: 'Target IP or Hostname to Ping',
      mod_addr_ph: 'e.g. 104.160.131.3 or server.example.com:443',
      mod_addr_hint: 'Public IPv4, IPv4:port, or domain name',
      mod_probe: 'Ping Method',
      mod_probe_icmp: 'ICMP Ping',
      mod_probe_tcp: 'TCP Port',
      mod_probe_udp: 'GameLift UDP',
      mod_routing: 'VPN Routing Mode',
      mod_route_full: 'Full VPN (All PC)',
      mod_route_split: 'Split Tunnel (App / Game Only)',
      mod_route_hint: 'Default is Full VPN. Split Tunnel routes only the target IP & chosen app traffic.',
      mod_split_apps: 'Target Applications (Optional)',
      mod_split_apps_ph: 'e.g. VALORANT-Win64-Shipping.exe',
      mod_split_apps_btn: 'Choose App',
      mod_split_apps_hint: 'Leave empty to auto-route target IP & detected games.',
      mod_city: 'Preferred VPN City (Optional)',
      mod_city_auto: 'Auto-detect from IP (Recommended)',
      mod_delete: 'Delete',
      mod_cancel: 'Cancel',
      mod_save: 'Save',
    },
    ko: {
      mode_verify: '정밀',
      mode_verify_tip: '상위 후보를 터널로 실측 검증 · 약 20~25초',
      pill_disconnected: '미연결',
      pill_admin: '관리자 권한',
      pill_saving: '저장 중',
      pill_scanning: '스캔 중',
      pill_selecting: '선택 중',
      pill_verifying: '검증 중',
      pill_ready: '준비됨',
      pill_preparing: '준비 중',
      pill_connecting: '연결 중',
      pill_monitoring: '모니터링',
      pill_connected: '연결됨',
      pill_auto: 'Auto Mode',
      tb_cred: '계정 재설정',
      tb_update: '업데이트 {ver}',
      tb_update_tip: 'GitHub Releases에 새 버전({ver})이 출시되었습니다',
      tb_min: '최소화',
      tb_close: '종료',
      intro_welcome: '환영합니다',
      intro_tagline: '게임 매치 서버 최저 핑 라우팅',
      intro_begin: 'Sign In',
      intro_back: '뒤로',
      intro_skip: '건너뛰기',
      intro_aria: 'Exited에 오신 것을 환영합니다',
      onb_title: 'NordVPN 계정 연결',
      onb_desc: 'NordVPN 대시보드 <b>수동 설정</b>의 서비스 자격 증명을 입력하세요. 로그인 이메일과는 다릅니다.',
      onb_user: '서비스 사용자 이름',
      onb_pass: '서비스 비밀번호',
      onb_show_pw: '비밀번호 표시',
      onb_login: '자격 증명 저장',
      onb_fine: 'Windows DPAPI로 이 PC에 암호화 저장됩니다 · 평문 저장 없음',
      onb_link: 'NordVPN 서비스 계정 확인 ↗',
      onb_corrupt: '저장된 계정이 손상되었습니다. 새로 입력해 주세요.',
      onb_err_user: '서비스 사용자 이름을 입력하세요',
      onb_err_pass: '서비스 비밀번호를 확인하세요',
      onb_err_save: '계정을 저장할 수 없습니다.',
      onb_saving: '저장 중',
      onb_checking: '자격 증명 형식 확인 중',
      onb_encrypting: 'Windows 보안 저장소(DPAPI)에 암호화 저장 중',
      onb_saved: '로컬 저장 완료',
      onb_saved_sub: '이 PC에 안전하게 저장됨 · VPN 연결 시 계정 인증',
      sel_title: '게임 서버 선택',
      sel_nodes: '{n}노드 · {s}s',
      sel_nodes_ready: '{n}노드 준비됨',
      sel_cat_err: '목록 오류',
      sel_syncing: '동기화 중…',
      sel_elevate: '권한 상승',
      sel_edit: '편집',
      sel_done: '완료',
      sel_reset: '기본 복원',
      sel_edit_hint: '서버 템플릿을 수정, 추가 또는 삭제할 수 있습니다',
      sel_add_ip: 'Custom IP 추가',
      auto_title: 'Auto Mode',
      auto_exp: 'Experimental',
      auto_sub: '게임 매치 시작 시 서버 위치 자동 인식 및 최저 핑 자동 연결',
      auto_start: '시작',
      auto_watch_title: '게임 매치 시작 대기 중',
      auto_watch_desc: '게임을 실행해 매치에 진입하세요. 롤(LoL)은 챔피언 선택이 끝나고 실제 매치 서버에 접속하면 자동으로 위치를 인식해 최저 핑 서버에 연결합니다.',
      auto_lobby_badge: '{game} 클라이언트 감지됨 · 매치 시작 대기 중',
      auto_locating_title: '매치 서버 위치 인식 중',
      auto_game_lbl: '감지된 게임',
      auto_ip_lbl: '매치 서버 IP',
      auto_loc_lbl: '인식된 서버 위치',
      auto_locating_val: '위치 조회 중…',
      auto_pending: '대기 중',
      auto_mode_lbl: '탐색 모드',
      auto_stop: 'Auto Mode 중지',
      auto_fb_q: '게임이 감지되지 않나요?',
      auto_fb_act: '앱 직접 선택',
      auto_app_change: '변경',
      auto_app_clear: '자동',
      app_pick_title: '애플리케이션 선택',
      app_pick_sub: '분할 터널로 라우팅할 앱을 선택하세요',
      app_pick_search: '실행 중인 앱 검색 또는 .exe 직접 입력…',
      app_pick_browse: '.exe 찾아보기',
      app_pick_refresh: '새로고침',
      app_pick_add: '추가',
      app_pick_empty: '일치하는 실행 앱이 없습니다. 위에서 .exe를 직접 입력하거나 찾아보세요.',
      app_pick_game: '게임',
      app_pick_live: '소켓 {n}',
      app_pick_idle: '실행 중',
      app_pick_done: '완료',
      scan_title: '{name} 경로 탐색',
      scan_init: '전 세계 VPN 입구 스캔 중',
      scan_p1: '입구 스캔',
      scan_p1_t: '~1초',
      scan_p2_v: '터널 검증',
      scan_p2_vt: '~20초',
      scan_p3: '연결',
      scan_p3_t: '원클릭',
      scan_fcl_prep: '/24 대역 스캔 준비',
      scan_fcl_run: '/24 대역 {seen} / 480 스캔 중…',
      scan_fcl_done: '/24 대역 {alive} / {total} · 서버 {servers}',
      scan_lh_wait: '후보 선별 대기',
      scan_lh_ver: '직결 + 상위 {n}개 후보 검증',
      scan_cols: '입구 · 프로브 · 중앙값',
      scan_low: '낮음',
      scan_high: '높음',
      scan_note_init: 'VPN 연결 없이 전 세계 5,000노드 대역을 병렬 측정합니다',
      scan_note_ver: '분할 터널 측정: 핑 테스트 패킷만 VPN을 통과하며 PC의 다른 연결은 끊기지 않습니다',
      scan_cancel: '취소',
      st_wait: '대기',
      st_tunnel: '터널',
      st_recv: '수신',
      st_retry: '재시도',
      st_probe: '프로브',
      st_measure: '측정',
      st_excl: '제외',
      st_base: '기준',
      st_done: '완료',
      st_ready: '준비',
      st_best: '최적',
      rdy_direct_t: '현재 회선이 가장 빠릅니다',
      rdy_opt_t: '{name} 최적 경로',
      rdy_direct_s: 'VPN 없이 실시간 모니터링만 시작합니다',
      rdy_ver_s: '{n}개 후보 실측 · 손실 10% 이하 중앙값 최저',
      rdy_direct_badge: '직결 최적',
      rdy_vs_direct: '직결 <s>{ms}</s> ms 대비',
      rdy_base_done: '기준 측정 완료',
      rdy_my_pc: '내 PC',
      rdy_local_isp: '로컬 회선',
      rdy_game_srv: '게임 서버',
      rdy_fail: '실패',
      rdy_loss: '손실 {p}%',
      rdy_base: '기준',
      rdy_row_tip: '클릭해 이 경로로 연결',
      rdy_start_mon: '모니터링 시작',
      rdy_connect_via: '{label} 경유로 연결',
      rdy_auto_note: '연결 버튼을 누를 때만 PC 전체 연결이 전환됩니다 · 실패 시 2순위 자동 전환',
      rdy_rescan: '다시 탐색',
      cs_d1: '현재 회선 확인', cs_d1_s: '기본 게이트웨이',
      cs_d2: '측정 서버 연결', cs_d2_s: '실시간 프로브',
      cs_d3: '텔레메트리 시작', cs_d3_s: '1초 주기',
      cs_v1: 'OpenVPN 터널 생성', cs_v1_s: 'UDP 53 · TLS-Crypt',
      cs_v2: '가상 어댑터', cs_v2_s: 'WINTUN / DCO',
      cs_v3: 'IPv4 라우팅 적용', cs_v3_s: '0.0.0.0/1 · 128.0.0.0/1',
      cs_v4: '수신 검증',
      cs_fast_select: '최적 노드 선택', cs_fast_select_s: '5,000노드 분석',
      cs_fast_note: '1순위 노드에 즉시 연결 · 백그라운드에서 대체 경로 탐색',
      cs_failover: '실패 시 검증된 2순위 서버로 자동 페일오버',
      br_title: '더 빠른 경로 발견',
      br_switch: '전환',
      br_dismiss: '닫기',
      br_probing: '{label} 경로 점검 중…',
      br_cooldown: '백그라운드 경로 최적화 대기',
      con_direct_s: '직결 · VPN 미사용 모니터링',
      con_vpn_s: '{label} {city} 경유 · OpenVPN · {driver}',
      con_split_tag: '분할 터널',
      con_full_tag: '전체 VPN',
      con_connected: '연결됨',
      con_direct_base: '기준 핑 {dir} ms',
      con_saved_cmp: '직결 <s>{dir}</s> → <span id="cur2">{cur}</span> · <span id="pct">{pct}</span>% 절감',
      con_slower_cmp: '직결 {dir} → <span id="cur2">{cur}</span> · +<span id="pct">{pct}</span>% 느림',
      con_same_cmp: '직결 {dir} → <span id="cur2">{cur}</span>',
      con_live_meas: '실시간 측정 중',
      con_game_det: '게임 감지 중',
      con_game_sub: '실행 중인 게임의 프로세스 · 소켓 확인 · 2초 주기',
      con_via_vpn: 'VPN 경유',
      con_direct_tag: '직결',
      con_running: '실행 중',
      con_lobby_wait: '매치 서버 접속 대기 중 (로비)',
      con_telemetry: '실시간 텔레메트리',
      con_window: '1초 · 최근 60초',
      con_ping: '핑',
      con_jitter: '지터',
      con_loss: '패킷 손실',
      con_loss_total: '누적',
      con_traffic: '트래픽 / s',
      con_def_nic: '기본 어댑터',
      con_vpn_nic: 'VPN 어댑터',
      con_path_direct: '현재 회선 · VPN 미사용',
      con_path_vpn: '터널 {tip} · {drv} · {ip} {city}',
      con_route_ok: '라우팅 정상',
      con_route_chk: '경로 확인 필요',
      con_session: '세션',
      con_data: '전송',
      con_load: '부하',
      con_change: '돌아가기',
      con_stop_mon: '모니터링 중지',
      con_disconnect: '연결 해제',
      dock_direct: '직결 모니터링',
      dock_split: '분할 터널 · 상태창 열기',
      dock_full: '전체 VPN · 상태창 열기',
      mod_add_title: 'Custom IP 추가',
      mod_edit_title: '서버 편집',
      mod_icon: '아이콘',
      mod_tab_flag: '국기',
      mod_tab_emoji: '이모지',
      mod_tab_img: '이미지',
      mod_emoji_ph: '이모지 또는 문자 입력 (예: 🎮)',
      mod_img_btn: '이미지 선택',
      mod_img_hint: 'PNG, JPG, WebP, SVG (자동 리사이즈)',
      mod_name: '서버 이름',
      mod_name_ph: '예: LoL NA, 커스텀 도쿄',
      mod_addr: '핑 측정 대상 IP 또는 도메인',
      mod_addr_ph: '예: 104.160.131.3 또는 server.example.com:443',
      mod_addr_hint: '공인 IPv4, IPv4:포트, 또는 호스트명 입력',
      mod_probe: '핑 측정 방식',
      mod_probe_icmp: 'ICMP 핑',
      mod_probe_tcp: 'TCP 포트',
      mod_probe_udp: 'GameLift UDP',
      mod_routing: 'VPN 라우팅 방식',
      mod_route_full: '전체 VPN (PC 전체)',
      mod_route_split: '분할 터널 (앱·게임 전용)',
      mod_route_hint: '기본은 전체 VPN이며, 분할 터널은 대상 IP 및 선택한 앱 트래픽만 VPN으로 보냅니다.',
      mod_split_apps: '분할 터널 대상 앱 (선택)',
      mod_split_apps_ph: '예: VALORANT-Win64-Shipping.exe',
      mod_split_apps_btn: '앱 선택',
      mod_split_apps_hint: '비워두면 대상 IP와 자동 감지된 게임 트래픽을 분할 라우팅합니다.',
      mod_city: '선호 VPN 도시 (선택)',
      mod_city_auto: 'IP 위치 자동 인식 (추천)',
      mod_delete: '삭제',
      mod_cancel: '취소',
      mod_save: '저장',
    },
  };

  const CITY_KO = {
    Tokyo: '도쿄', Seoul: '서울', Singapore: '싱가포르', Osaka: '오사카', 'Hong Kong': '홍콩',
    Sydney: '시드니', Oregon: '오리건', 'N. California': '북캘리포니아', 'Los Angeles': '로스앤젤레스',
    Chicago: '시카고', Frankfurt: '프랑크푸르트', London: '런던', Seattle: '시애틀',
    Vancouver: '밴쿠버', 'San Francisco': '샌프란시스코', Taipei: '타이베이', Toronto: '토론토',
    Dallas: '댈러스', Amsterdam: '암스테르담', 'New York': '뉴욕', Melbourne: '멜버른',
    Auckland: '오클랜드', Phoenix: '피닉스', '현재 회선': '현재 회선', 'Local ISP': '현재 회선',
  };

  const FLAG_OPTIONS = ['jp', 'kr', 'sg', 'hk', 'au', 'us', 'de', 'gb', 'tw', 'ca', 'nl', 'fr', 'br', 'eu'];
  const EMOJI_PRESETS = ['🎮', '⚡', '🌐', '🎯', '🔥', '🏆', '🛡', '🚀'];
  const CITY_HINT_OPTIONS = [
    'Tokyo', 'Seoul', 'Singapore', 'Osaka', 'Hong Kong', 'Taipei', 'Sydney',
    'Oregon', 'N. California', 'Los Angeles', 'Chicago', 'Dallas', 'New York',
    'Toronto', 'Frankfurt', 'Amsterdam', 'London',
  ];

  const I = {
    eye: '<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/></svg>',
    eyeOff: '<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M10.7 5.1A10 10 0 0 1 12 5c6.5 0 10 7 10 7a17 17 0 0 1-2.2 3.2M6.6 6.6C3.7 8.4 2 12 2 12s3.5 7 10 7a9.7 9.7 0 0 0 5.4-1.6M3 3l18 18M9.9 9.9a3 3 0 0 0 4.2 4.2"/></svg>',
    back: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m15 18-6-6 6-6"/></svg>',
    check: '<svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3.4" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6 9 17l-5-5"/></svg>',
    arrow: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12h14M13 6l6 6-6 6"/></svg>',
    down: '<svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M12 5v14M6 13l6 6 6-6"/></svg>',
    up: '<svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M12 19V5M6 11l6-6 6 6"/></svg>',
    bolt: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M13 2 3 14h9l-1 8 10-12h-9l1-8z"/></svg>',
    edit: '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M17 3a2.85 2.85 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5Z"/></svg>',
    x: '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M18 6 6 18M6 6l12 12"/></svg>',
    radar: '<svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M19.07 4.93A10 10 0 0 0 6.99 3.34"/><path d="M4 6h.01"/><path d="M2.29 9.62A10 10 0 1 0 21.31 8.35"/><path d="M16.24 7.76A6 6 0 1 0 8.23 16.67"/><path d="M12 18h.01"/><path d="M17.99 11.66A6 6 0 0 1 15.77 16.67"/><circle cx="12" cy="12" r="2"/><path d="m13.41 10.59 5.66-5.66"/></svg>',
  };

  const GREEN = 'rgb(56 214 156)', RED = 'rgb(242 85 90)', FG = 'rgb(242 242 242)', MUT = 'rgb(120 120 120)';
  const hue = (t) => `hsl(${145 - 145 * clamp(t)} ${62 + 12 * clamp(t)}% ${52 + 6 * clamp(t)}%)`;
  const absCol = (ms) => hue((Math.log(Math.max(4, ms)) - Math.log(8)) / (Math.log(300) - Math.log(8)));
  const relCol = (v, lo, hi) => (hi - lo < 0.01 ? 'var(--green)' : hue((v - lo) / (hi - lo)));

  // Both desktop hosts share the same screens. Tauri accepts only the tagged actions in main.rs.
  const tauri = window.__TAURI__;
  const send = (type, fields = {}) => tauri.core.invoke('dispatch', { action: { type, ...fields } });
  const native = tauri && {
    get_state: () => send('get_state'),
    save_credentials: (username, password) => send('save_credentials', { username, password }),
    delete_credentials: () => send('delete_credentials'),
    open_nord_manual_url: () => send('open_nord_manual_url'),
    open_update_url: () => send('open_update_url'),
    save_region: (region) => send('save_region', { region }),
    delete_region: (id) => send('delete_region', { id }),
    reset_regions: () => send('reset_regions'),
    start_auto_mode: () => send('start_auto_mode'),
    stop_auto_mode: () => send('stop'),
    set_auto_target_app: (process) => send('set_auto_target_app', { process }),
    list_applications: () => send('list_applications'),
    browse_application: () => send('browse_application'),
    fast_connect: (id) => send('fast_connect', { id }),
    start_scan: (id, _mode, force) => send('start_scan', { id, force }),
    cancel_scan: () => send('stop'),
    back_to_select: () => send('stop'),
    connect_optimal: () => send('connect', { host: null }),
    connect_server: (host) => send('connect', { host }),
    switch_server: (host) => send('switch_server', { host }),
    dismiss_better_route: () => send('dismiss_better_route'),
    leave_connected: () => send('dashboard', { open: false }),
    open_connected: () => send('dashboard', { open: true }),
    disconnect: () => send('stop'),
    elevate: () => send('elevate'),
    window_minimize: () => tauri.window.getCurrentWindow().minimize(),
    window_close: () => tauri.window.getCurrentWindow().close(),
  };
  const api = () => native || window.pywebview?.api;

  let appState = null;
  let currentScreen = null;
  let screenEl = null;
  let screenCtrl = null;
  let timers = [];
  let rafId = 0;
  let keyHandler = null;
  let onboardingAnimating = false;
  let credentialsOpen = false;
  let readyHoldTimer = null;
  let editMode = false;
  let lastRegionsSig = '';
  let lastConnSig = '';
  let lastLocale = 'en';

  const curLang = () => (appState?.locale === 'ko' && appState?.is_korean_os ? 'ko' : 'en');
  const t = (key, vars = null) => {
    const lang = curLang();
    let s = (STR[lang] && STR[lang][key]) ?? STR.en[key] ?? key;
    if (vars) {
      Object.entries(vars).forEach(([k, v]) => { s = s.replaceAll(`{${k}}`, String(v)); });
    }
    return s;
  };
  const cityLabel = (c) => (curLang() === 'ko' ? (CITY_KO[c] || c || '') : (c === '현재 회선' ? 'Local ISP' : (c || '')));
  const regionDisplayName = (r) => {
    if (!r) return '';
    return curLang() === 'ko' ? (r.name_ko || r.name || r.id || '') : (r.name || r.id || '');
  };

  function renderIcon(iconType, iconValue, sm = false) {
    const cls = sm ? 'flag sm' : 'flag';
    const type = iconType || 'flag';
    const val = iconValue || 'us';
    if (type === 'emoji') {
      return `<span class="${cls} emoji" aria-hidden="true">${esc(val)}</span>`;
    }
    if (type === 'image' && String(val).startsWith('data:image/')) {
      return `<span class="${cls} img" style="background-image:url('${esc(val)}')" aria-hidden="true"></span>`;
    }
    const cc = FLAG_OPTIONS.includes(String(val).toLowerCase()) ? String(val).toLowerCase() : 'us';
    return `<span class="${cls}" style="background-image:url('${document.body.dataset.assets || ''}flags/${cc}.svg')" aria-hidden="true"></span>`;
  }

  function processIcon(src, name) {
    if (typeof src === 'string' && src.startsWith('data:image/png;base64,')) {
      return `<img class="process-icon" width="32" height="32" src="${esc(src)}" alt="" draggable="false">`;
    }
    const initial = Array.from(name?.trim() || '•')[0].toUpperCase();
    return `<span class="process-initial" aria-hidden="true">${esc(initial)}</span>`;
  }

  function regionById(id, fallbackObj = null) {
    const found = (appState?.regions || []).find((r) => r.id === id);
    if (found) return found;
    if (fallbackObj) {
      return {
        id: id || '',
        name: fallbackObj.region_name || id || '',
        name_ko: fallbackObj.region_name_ko || fallbackObj.region_name || id || '',
        icon_type: fallbackObj.region_icon_type || 'flag',
        icon_value: fallbackObj.region_icon_value || 'us',
        cc: fallbackObj.region_icon_value || 'us',
      };
    }
    return { id: id || 'Tokyo', name: id || 'Tokyo', name_ko: cityLabel(id), icon_type: 'flag', icon_value: 'jp', cc: 'jp' };
  }

  const later = (fn, ms) => { const tm = setTimeout(fn, ms); timers.push(tm); return tm; };
  function clearLoops() {
    timers.forEach(clearTimeout); timers = [];
    if (readyHoldTimer) { clearTimeout(readyHoldTimer); readyHoldTimer = null; }
    cancelAnimationFrame(rafId); rafId = 0;
    keyHandler = null;
    screenCtrl = null;
  }

  function showToast(level, msg) {
    const host = $('#toasts');
    const el = document.createElement('div');
    el.className = `toast ${level || 'info'}`;
    el.textContent = msg;
    host.appendChild(el);
    setTimeout(() => el.remove(), 3800);
  }

  function setPill(kind, text, onClick = null) {
    const p = $('#pill');
    p.className = 'pill ' + (kind || '');
    p.lastElementChild.textContent = text;
    p.onclick = onClick;
    if (onClick) {
      p.setAttribute('role', 'button');
      p.tabIndex = 0;
      p.onkeydown = (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onClick(e); } };
    } else {
      p.setAttribute('role', 'status');
      p.removeAttribute('tabindex');
      p.onkeydown = null;
    }
  }

  /* ---------- Welcome to Exited — intro overlay ---------- */
  const MARK_SVG = (cls = '') => `
    <svg class="${cls}" viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path class="im-frame" pathLength="1" d="M15 4H7a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h8" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/>
      <path class="im-exit" pathLength="1" d="M9.5 12H15" stroke-width="2.6" stroke-linecap="round"/>
      <circle class="im-ping" cx="19.5" cy="12" r="2.2"/>
      <circle class="im-node" cx="19.5" cy="12" r="2.2"/>
    </svg>`;
  let introActive = null;

  function playIntro() {
    if (introActive) return introActive.promise;
    const win = $('.win');
    const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
    const ov = document.createElement('div');
    ov.className = 'intro pywebview-drag-region';
    ov.setAttribute('role', 'status');
    ov.setAttribute('aria-label', t('intro_aria'));
    ov.innerHTML = `
      <div class="intro-stage">
        ${MARK_SVG('intro-mark')}
        <div class="intro-copy" aria-hidden="true">
          <span class="intro-hi">${esc(t('intro_welcome'))}</span>
          <span class="intro-word">${'Exited'.split('').map((ch, k) => `<span style="--k:${k}">${ch}</span>`).join('')}</span>
        </div>
      </div>
      <button type="button" class="intro-skip">${esc(t('intro_skip'))}</button>`;
    win.classList.add('intro-on');
    win.appendChild(ov);

    let resolve;
    const promise = new Promise((r) => { resolve = r; });
    let holdTimer = 0;
    let finished = false;

    const finish = () => {
      if (finished) return;
      finished = true;
      clearTimeout(holdTimer);
      document.removeEventListener('keydown', onKey, true);
      ov.classList.add('out');

      const mark = $('.intro-mark', ov);
      const target = $('#brand-mark');
      const from = mark.getBoundingClientRect();
      const to = target ? target.getBoundingClientRect() : null;
      const flyMs = reduce ? 1 : 720;
      if (to && to.width && !reduce) {
        const dx = (to.left + to.width / 2) - (from.left + from.width / 2);
        const dy = (to.top + to.height / 2) - (from.top + from.height / 2);
        mark.animate(
          [{ transform: 'none' }, { transform: `translate(${dx}px, ${dy}px) scale(${to.width / from.width})` }],
          { duration: flyMs, easing: 'cubic-bezier(.16,1,.3,1)', fill: 'forwards' }
        );
      }
      setTimeout(() => {
        win.classList.remove('intro-on');
        resolve();
      }, reduce ? 0 : flyMs - 140);
      setTimeout(() => { ov.remove(); introActive = null; }, reduce ? 0 : flyMs + 80);
    };
    const onKey = (e) => {
      if (['Escape', 'Enter', ' '].includes(e.key)) { e.preventDefault(); e.stopPropagation(); finish(); }
    };
    $('.intro-skip', ov).onclick = finish;
    document.addEventListener('keydown', onKey, true);
    holdTimer = setTimeout(finish, reduce ? 900 : 3300);

    introActive = { promise };
    return promise;
  }

  /* ---------- canvas helpers ---------- */
  function prep(c) {
    if (!c) return null;
    const d = Math.min(2, devicePixelRatio || 1);
    const w = c.offsetWidth || 160;
    const h = c.offsetHeight || 46;
    c.width = Math.round(w * d);
    c.height = Math.round(h * d);
    const x = c.getContext('2d');
    x.setTransform(d, 0, 0, d, 0, 0);
    return { x, w, h, grads: Object.create(null) };
  }
  function spark(g, data, { color = '#f2f2f2', lo, hi, frac = 0, fill = true, width = 1.5, pad = 3 } = {}) {
    if (!g || data.length < 2) return;
    const { x, w, h } = g;
    x.clearRect(0, 0, w, h);
    let mn = lo, mx = hi, validCount = 0;
    if (mn == null || mx == null) {
      let dMin = Infinity, dMax = -Infinity;
      for (let i = 0; i < data.length; i++) {
        const v = data[i];
        if (v != null) { validCount++; if (v < dMin) dMin = v; if (v > dMax) dMax = v; }
      }
      if (validCount < 2) return;
      if (mn == null) mn = dMin;
      if (mx == null) mx = dMax;
    }
    const span = Math.max(mx - mn, 1e-6);
    const step = w / Math.max(1, data.length - 2);
    const pts = [];
    for (let i = 0; i < data.length; i++) {
      const v = data[i];
      if (v != null) pts.push([(i - frac) * step, h - pad - ((v - mn) / span) * (h - pad * 2)]);
    }
    if (pts.length < 2) return;
    x.beginPath(); x.moveTo(pts[0][0], pts[0][1]);
    for (let i = 1; i < pts.length - 1; i++) {
      const mxp = (pts[i][0] + pts[i + 1][0]) / 2, myp = (pts[i][1] + pts[i + 1][1]) / 2;
      x.quadraticCurveTo(pts[i][0], pts[i][1], mxp, myp);
    }
    x.lineTo(pts[pts.length - 1][0], pts[pts.length - 1][1]);
    x.lineWidth = width; x.lineJoin = 'round'; x.lineCap = 'round'; x.strokeStyle = color; x.stroke();
    if (fill) {
      x.lineTo(pts[pts.length - 1][0], h); x.lineTo(pts[0][0], h); x.closePath();
      let gr = g.grads[color];
      if (!gr) {
        gr = x.createLinearGradient(0, 0, 0, h);
        gr.addColorStop(0, color.replace(')', ' / .18)')); gr.addColorStop(1, 'rgba(0,0,0,0)');
        g.grads[color] = gr;
      }
      x.fillStyle = gr; x.fill();
    }
  }
  function drawOver(g, data, top, frac) {
    if (!g || data.length < 2) return;
    const { x, w, h } = g, step = w / Math.max(1, data.length - 2);
    x.beginPath();
    data.forEach((v, i) => {
      const px = (i - frac) * step, py = h - 3 - ((v || 0) / Math.max(top, 1)) * (h - 6);
      i ? x.lineTo(px, py) : x.moveTo(px, py);
    });
    x.strokeStyle = MUT; x.lineWidth = 1.1; x.setLineDash([2, 2]); x.stroke(); x.setLineDash([]);
  }
  function tween(el, to, d = 0, dur = 360) {
    if (!el || to == null || !Number.isFinite(Number(to))) return;
    const target = Number(to);
    const from = parseFloat(el.dataset.v ?? target);
    el.dataset.v = target;
    if (el._tweenRaf) { cancelAnimationFrame(el._tweenRaf); el._tweenRaf = 0; }
    if (document.hidden || Math.abs(target - from) < 0.05) {
      el.textContent = fmt(target, d);
      return;
    }
    const t0 = performance.now();
    const step = (now) => {
      const k = clamp((now - t0) / dur), e = 1 - Math.pow(1 - k, 3);
      el.textContent = fmt(from + (target - from) * e, d);
      if (k < 1 && el.isConnected && !document.hidden) {
        el._tweenRaf = requestAnimationFrame(step);
      } else {
        el.textContent = fmt(target, d);
        el._tweenRaf = 0;
      }
    };
    el._tweenRaf = requestAnimationFrame(step);
  }

  function smoothCaret(wrap) {
    const inp = $('input', wrap), mir = $('.mirror', wrap), car = $('.caret', wrap);
    const upd = () => {
      const focused = document.activeElement === inp;
      const s = inp.selectionStart ?? inp.value.length, e = inp.selectionEnd ?? s;
      mir.classList.toggle('secure', inp.type === 'password');
      mir.textContent = inp.value.slice(0, s);
      const max = Math.max(0, inp.clientWidth - 36 - (wrap.classList.contains('pw') ? 34 : 0));
      const x = clamp(mir.offsetWidth - inp.scrollLeft, 0, max);
      car.style.transform = `translateX(${x}px)`;
      car.classList.toggle('show', focused && s === e);
      car.classList.remove('idle'); void car.offsetWidth; car.classList.add('idle');
    };
    ['input', 'keydown', 'keyup', 'click', 'focus', 'blur', 'select', 'scroll', 'mouseup'].forEach((ev) =>
      inp.addEventListener(ev, () => requestAnimationFrame(upd))
    );
    wrap._upd = upd;
  }

  /* ---------- Application Picker Modal (Auto Mode Fallback & Custom Server Split Tunnel) ---------- */
  function openAppPickerModal({ multi = false, selected = [], onConfirm }) {
    const existingOverlay = $('#app-picker-host');
    if (existingOverlay) existingOverlay.remove();

    const host = document.createElement('div');
    host.id = 'app-picker-host';
    host.className = 'modal-backdrop';
    host.style.zIndex = '55';

    const picked = new Set((selected || []).map((x) => String(x).trim()).filter(Boolean));
    let apps = [];
    let query = '';

    host.innerHTML = `
      <div class="modal" role="dialog" aria-modal="true" aria-labelledby="ap-title">
        <div class="modal-h">
          <div>
            <h2 id="ap-title">${t('app_pick_title')}</h2>
            <span class="m-hint">${t('app_pick_sub')}</span>
          </div>
          <button type="button" class="modal-close" id="ap-x" aria-label="Close">${I.x}</button>
        </div>

        <div class="app-picker-bar">
          <input class="m-input" id="ap-search" placeholder="${esc(t('app_pick_search'))}" spellcheck="false" />
          <button type="button" class="btn sm" id="ap-add-manual" hidden>${t('app_pick_add')}</button>
          <button type="button" class="btn sm" id="ap-refresh">${t('app_pick_refresh')}</button>
        </div>

        <div class="app-list" id="ap-list">
          <div class="app-empty">${t('sel_syncing')}</div>
        </div>

        <div class="modal-f">
          <button type="button" class="btn sm" id="ap-browse">${t('app_pick_browse')}</button>
          <div class="modal-f-r">
            <button type="button" class="btn" id="ap-cancel">${t('mod_cancel')}</button>
            ${multi ? `<button type="button" class="btn primary" id="ap-done">${t('app_pick_done')}</button>` : ''}
          </div>
        </div>
      </div>`;

    $('.win').appendChild(host);

    const closePicker = () => host.remove();
    const isPicked = (proc) => [...picked].some((p) => p.toLowerCase() === proc.toLowerCase());
    const togglePick = (proc) => {
      const clean = String(proc || '').trim();
      if (!clean) return;
      if (!multi) {
        closePicker();
        if (onConfirm) onConfirm([clean]);
        return;
      }
      const existingItem = [...picked].find((p) => p.toLowerCase() === clean.toLowerCase());
      if (existingItem) picked.delete(existingItem);
      else if (picked.size < 8) picked.add(clean);
      renderList();
    };

    const renderList = () => {
      const q = query.trim().toLowerCase();
      const filtered = apps.filter((a) =>
        !q || a.display_name.toLowerCase().includes(q) || a.process.toLowerCase().includes(q)
      );
      const listEl = $('#ap-list', host);
      if (!filtered.length) {
        listEl.innerHTML = `<div class="app-empty">${t('app_pick_empty')}</div>`;
      } else {
        listEl.innerHTML = filtered.map((a) => {
          const sel = isPicked(a.process);
          const sockTxt = a.active_sockets > 0
            ? `<span class="app-live">${esc(t('app_pick_live', { n: a.active_sockets }))}</span>`
            : `<span>${t('app_pick_idle')}</span>`;
          return `
            <button type="button" class="app-row ${sel ? 'picked' : ''}" data-proc="${esc(a.process)}">
              <span class="app-row-l">
                <span class="app-row-t">
                  <span>${esc(a.display_name)}</span>
                  ${a.is_game ? `<span class="app-badge">${t('app_pick_game')}</span>` : ''}
                </span>
                <span class="app-row-s mono">${esc(a.process)}${a.remote_ips?.length ? ` · ${esc(a.remote_ips[0])}` : ''}</span>
              </span>
              <span class="app-row-r">${sockTxt}</span>
            </button>`;
        }).join('');
        $$('.app-row', listEl).forEach((row) => {
          row.onclick = () => togglePick(row.dataset.proc);
        });
      }
      const manualBtn = $('#ap-add-manual', host);
      manualBtn.hidden = !query.trim();
    };

    const loadApps = async () => {
      const listEl = $('#ap-list', host);
      listEl.innerHTML = `<div class="app-empty">${t('sel_syncing')}</div>`;
      try {
        apps = (await api()?.list_applications?.()) || [];
      } catch {
        apps = [];
      }
      renderList();
    };

    $('#ap-x', host).onclick = closePicker;
    $('#ap-cancel', host).onclick = closePicker;
    host.onclick = (e) => { if (e.target === host) closePicker(); };
    $('#ap-refresh', host).onclick = loadApps;

    const searchInp = $('#ap-search', host);
    searchInp.oninput = () => { query = searchInp.value; renderList(); };
    searchInp.onkeydown = (e) => {
      if (e.key === 'Enter' && query.trim()) {
        e.preventDefault();
        togglePick(query.trim());
      }
    };
    $('#ap-add-manual', host).onclick = () => {
      if (query.trim()) togglePick(query.trim());
    };

    $('#ap-browse', host).onclick = async () => {
      const res = await api()?.browse_application?.();
      if (res && res.ok && res.process) {
        togglePick(res.process);
      }
    };

    const doneBtn = $('#ap-done', host);
    if (doneBtn) {
      doneBtn.onclick = () => {
        closePicker();
        if (onConfirm) onConfirm([...picked]);
      };
    }

    loadApps();
    later(() => searchInp.focus(), 50);
  }

  /* ---------- Add / Edit Custom IP Server Modal ---------- */
  function openServerModal(existing = null) {
    const isEdit = Boolean(existing);
    let iconType = existing?.icon_type || 'flag';
    let iconValue = existing?.icon_value || existing?.cc || 'us';
    let probeType = existing?.probe_type || 'icmp';
    let routingMode = existing?.routing_mode === 'split' ? 'split' : 'full';
    let splitApps = Array.isArray(existing?.split_apps) ? [...existing.split_apps] : [];
    const nameInit = existing ? (curLang() === 'ko' ? (existing.name_ko || existing.name) : existing.name) : '';
    const addrInit = existing?.address || '';
    const cityInit = existing?.city_hint || '';

    modalHost.hidden = false;
    modalHost.innerHTML = `
      <div class="modal" role="dialog" aria-modal="true" aria-labelledby="m-title">
        <div class="modal-h">
          <h2 id="m-title">${isEdit ? t('mod_edit_title') : t('mod_add_title')}</h2>
          <button type="button" class="modal-close" id="m-x" aria-label="Close">${I.x}</button>
        </div>

        <div class="m-field">
          <label>${t('mod_icon')}</label>
          <div class="icon-top">
            <div id="m-icon-prev">${renderIcon(iconType, iconValue)}</div>
            <div class="icon-tabs" id="m-icon-tabs">
              <button type="button" data-t="flag" class="${iconType === 'flag' ? 'on' : ''}">${t('mod_tab_flag')}</button>
              <button type="button" data-t="emoji" class="${iconType === 'emoji' ? 'on' : ''}">${t('mod_tab_emoji')}</button>
              <button type="button" data-t="image" class="${iconType === 'image' ? 'on' : ''}">${t('mod_tab_img')}</button>
            </div>
          </div>

          <div class="flag-grid" id="m-pane-flag" ${iconType === 'flag' ? '' : 'hidden'}>
            ${FLAG_OPTIONS.map((cc) => `
              <button type="button" class="flag-opt ${iconType === 'flag' && iconValue === cc ? 'on' : ''}" data-cc="${cc}" title="${cc.toUpperCase()}">
                <span class="flag" style="background-image:url('${document.body.dataset.assets || ''}flags/${cc}.svg')"></span>
              </button>`).join('')}
          </div>

          <div class="emoji-box" id="m-pane-emoji" ${iconType === 'emoji' ? '' : 'hidden'}>
            <input class="m-input" id="m-emoji-inp" maxlength="6" placeholder="${esc(t('mod_emoji_ph'))}" value="${iconType === 'emoji' ? esc(iconValue) : ''}" />
            <div class="emoji-chips">
              ${EMOJI_PRESETS.map((em) => `<button type="button" class="emoji-chip ${iconType === 'emoji' && iconValue === em ? 'on' : ''}" data-em="${em}">${em}</button>`).join('')}
            </div>
          </div>

          <div class="img-upload" id="m-pane-image" ${iconType === 'image' ? '' : 'hidden'}>
            <span>${t('mod_img_hint')}</span>
            <button type="button" class="btn sm" id="m-img-btn">${t('mod_img_btn')}</button>
            <input type="file" id="m-img-file" accept="image/png,image/jpeg,image/webp,image/svg+xml,image/x-icon" hidden />
          </div>
        </div>

        <div class="m-field">
          <label for="m-name">${t('mod_name')}</label>
          <input class="m-input" id="m-name" maxlength="40" placeholder="${esc(t('mod_name_ph'))}" value="${esc(nameInit)}" />
        </div>

        <div class="m-field">
          <label for="m-addr">${t('mod_addr')}</label>
          <input class="m-input mono" id="m-addr" placeholder="${esc(t('mod_addr_ph'))}" value="${esc(addrInit)}" spellcheck="false" />
          <span class="m-hint">${t('mod_addr_hint')}</span>
        </div>

        <div class="m-field">
          <label>${t('mod_probe')}</label>
          <div class="seg-pills" id="m-probe-pills">
            <button type="button" class="seg-pill ${probeType === 'icmp' ? 'on' : ''}" data-p="icmp">${t('mod_probe_icmp')}</button>
            <button type="button" class="seg-pill ${probeType === 'tcp' ? 'on' : ''}" data-p="tcp">${t('mod_probe_tcp')}</button>
            <button type="button" class="seg-pill ${probeType === 'udp_gamelift' ? 'on' : ''}" data-p="udp_gamelift">${t('mod_probe_udp')}</button>
          </div>
        </div>

        <div class="m-field">
          <label>${t('mod_routing')}</label>
          <div class="seg-pills two" id="m-route-pills">
            <button type="button" class="seg-pill ${routingMode === 'full' ? 'on' : ''}" data-r="full">${t('mod_route_full')}</button>
            <button type="button" class="seg-pill ${routingMode === 'split' ? 'on' : ''}" data-r="split">${t('mod_route_split')}</button>
          </div>
          <span class="m-hint">${t('mod_route_hint')}</span>
        </div>

        <div class="m-field" id="m-split-apps-field" ${routingMode === 'split' ? '' : 'hidden'}>
          <label>${t('mod_split_apps')}</label>
          <div class="split-apps-box">
            <div class="app-chips" id="m-app-chips"></div>
            <div class="app-pick-row">
              <input class="m-input mono" id="m-app-inp" placeholder="${esc(t('mod_split_apps_ph'))}" spellcheck="false" />
              <button type="button" class="btn sm" id="m-app-add">${t('app_pick_add')}</button>
              <button type="button" class="btn sm primary" id="m-app-pick">${t('mod_split_apps_btn')}</button>
            </div>
          </div>
          <span class="m-hint">${t('mod_split_apps_hint')}</span>
        </div>

        <div class="m-field">
          <label for="m-city">${t('mod_city')}</label>
          <select class="m-select" id="m-city">
            <option value="">${t('mod_city_auto')}</option>
            ${CITY_HINT_OPTIONS.map((c) => `<option value="${esc(c)}" ${cityInit === c ? 'selected' : ''}>${esc(cityLabel(c))}</option>`).join('')}
          </select>
        </div>

        <div class="m-err" id="m-err" role="alert"></div>

        <div class="modal-f">
          ${isEdit ? `<button type="button" class="btn danger" id="m-del">${t('mod_delete')}</button>` : '<span></span>'}
          <div class="modal-f-r">
            <button type="button" class="btn" id="m-cancel">${t('mod_cancel')}</button>
            <button type="button" class="btn primary" id="m-save">${t('mod_save')}</button>
          </div>
        </div>
      </div>`;

    const closeModal = () => { modalHost.hidden = true; modalHost.innerHTML = ''; };
    const refreshPrev = () => { $('#m-icon-prev', modalHost).innerHTML = renderIcon(iconType, iconValue); };

    $('#m-x', modalHost).onclick = closeModal;
    $('#m-cancel', modalHost).onclick = closeModal;
    modalHost.onclick = (e) => { if (e.target === modalHost) closeModal(); };

    $$('#m-icon-tabs button', modalHost).forEach((btn) => {
      btn.onclick = () => {
        iconType = btn.dataset.t;
        $$('#m-icon-tabs button', modalHost).forEach((b) => b.classList.toggle('on', b === btn));
        $('#m-pane-flag', modalHost).hidden = iconType !== 'flag';
        $('#m-pane-emoji', modalHost).hidden = iconType !== 'emoji';
        $('#m-pane-image', modalHost).hidden = iconType !== 'image';
        if (iconType === 'flag' && !FLAG_OPTIONS.includes(iconValue)) iconValue = 'us';
        if (iconType === 'emoji' && (!iconValue || iconValue.startsWith('data:') || FLAG_OPTIONS.includes(iconValue))) {
          iconValue = $('#m-emoji-inp', modalHost).value.trim() || '🎮';
          $('#m-emoji-inp', modalHost).value = iconValue;
        }
        refreshPrev();
      };
    });

    $$('.flag-opt', modalHost).forEach((btn) => {
      btn.onclick = () => {
        iconType = 'flag';
        iconValue = btn.dataset.cc;
        $$('.flag-opt', modalHost).forEach((b) => b.classList.toggle('on', b === btn));
        refreshPrev();
      };
    });

    const emInp = $('#m-emoji-inp', modalHost);
    emInp.oninput = () => {
      iconType = 'emoji';
      iconValue = emInp.value.trim() || '🌐';
      $$('.emoji-chip', modalHost).forEach((b) => b.classList.toggle('on', b.dataset.em === iconValue));
      refreshPrev();
    };
    $$('.emoji-chip', modalHost).forEach((btn) => {
      btn.onclick = () => {
        iconType = 'emoji';
        iconValue = btn.dataset.em;
        emInp.value = iconValue;
        $$('.emoji-chip', modalHost).forEach((b) => b.classList.toggle('on', b === btn));
        refreshPrev();
      };
    });

    const fileInp = $('#m-img-file', modalHost);
    $('#m-img-btn', modalHost).onclick = () => fileInp.click();
    fileInp.onchange = () => {
      const f = fileInp.files && fileInp.files[0];
      if (!f) return;
      const reader = new FileReader();
      reader.onload = () => {
        const img = new Image();
        img.onload = () => {
          const cw = 128, ch = 90;
          const cv = document.createElement('canvas');
          cv.width = cw; cv.height = ch;
          const ctx = cv.getContext('2d');
          const scale = Math.max(cw / img.width, ch / img.height);
          const sw = img.width * scale, sh = img.height * scale;
          ctx.drawImage(img, (cw - sw) / 2, (ch - sh) / 2, sw, sh);
          iconType = 'image';
          iconValue = cv.toDataURL('image/png');
          refreshPrev();
        };
        img.src = String(reader.result);
      };
      reader.readAsDataURL(f);
    };

    const setProbe = (p) => {
      probeType = p;
      $$('#m-probe-pills button', modalHost).forEach((b) => b.classList.toggle('on', b.dataset.p === p));
    };
    $$('#m-probe-pills button', modalHost).forEach((b) => { b.onclick = () => setProbe(b.dataset.p); });

    const renderSplitApps = () => {
      const box = $('#m-app-chips', modalHost);
      if (!box) return;
      box.hidden = splitApps.length === 0;
      box.innerHTML = splitApps.map((app) => `
        <span class="app-chip mono">
          <span>${esc(app)}</span>
          <button type="button" data-rm="${esc(app)}" aria-label="Remove ${esc(app)}">×</button>
        </span>`).join('');
      $$('button[data-rm]', box).forEach((b) => {
        b.onclick = () => {
          splitApps = splitApps.filter((x) => x.toLowerCase() !== b.dataset.rm.toLowerCase());
          renderSplitApps();
        };
      });
    };
    renderSplitApps();

    const addSplitApp = (raw) => {
      const clean = String(raw || '').trim().replace(/^["']|["']$/g, '').split(/[\\/]/).pop().trim();
      if (!clean) return;
      if (!splitApps.some((x) => x.toLowerCase() === clean.toLowerCase()) && splitApps.length < 8) {
        splitApps.push(clean);
        renderSplitApps();
      }
    };

    const appInp = $('#m-app-inp', modalHost);
    $('#m-app-add', modalHost).onclick = () => {
      addSplitApp(appInp.value);
      appInp.value = '';
    };
    appInp.onkeydown = (e) => {
      if (e.key === 'Enter') {
        e.preventDefault();
        addSplitApp(appInp.value);
        appInp.value = '';
      }
    };
    $('#m-app-pick', modalHost).onclick = () => {
      openAppPickerModal({
        multi: true,
        selected: splitApps,
        onConfirm(list) {
          splitApps = list.slice(0, 8);
          renderSplitApps();
        },
      });
    };

    $$('#m-route-pills button', modalHost).forEach((b) => {
      b.onclick = () => {
        routingMode = b.dataset.r === 'split' ? 'split' : 'full';
        $$('#m-route-pills button', modalHost).forEach((x) => x.classList.toggle('on', x.dataset.r === routingMode));
        $('#m-split-apps-field', modalHost).hidden = routingMode !== 'split';
      };
    });

    const addrEl = $('#m-addr', modalHost);
    addrEl.oninput = () => {
      const v = addrEl.value.trim().toLowerCase();
      if (v.includes('gamelift-ping') && v.endsWith('.api.aws')) setProbe('udp_gamelift');
      else if (/:\d+$/.test(v)) setProbe('tcp');
    };

    const delBtn = $('#m-del', modalHost);
    if (delBtn && existing) {
      delBtn.onclick = async () => {
        const res = await api().delete_region(existing.id);
        if (res && !res.ok) {
          $('#m-err', modalHost).textContent = res.error || 'Error';
        } else {
          closeModal();
        }
      };
    }

    $('#m-save', modalHost).onclick = async () => {
      const nameVal = $('#m-name', modalHost).value.trim();
      const addrVal = addrEl.value.trim();
      const cityVal = $('#m-city', modalHost).value;
      const errEl = $('#m-err', modalHost);
      errEl.textContent = '';

      if (iconType === 'image' && !String(iconValue).startsWith('data:image/')) {
        errEl.textContent = t('mod_img_hint');
        return;
      }

      const payload = {
        id: existing ? existing.id : '',
        name: nameVal,
        name_ko: isEdit && curLang() === 'ko' ? nameVal : (existing && nameVal === existing.name ? existing.name_ko : nameVal),
        cc: iconType === 'flag' ? iconValue : (existing?.cc || 'us'),
        icon_type: iconType,
        icon_value: iconValue,
        address: addrVal,
        probe_type: probeType,
        routing_mode: routingMode,
        split_apps: routingMode === 'split' ? splitApps : [],
        city_hint: cityVal,
        is_template: existing ? Boolean(existing.is_template) : false,
      };
      const res = await api().save_region(payload);
      if (res && !res.ok) {
        errEl.textContent = res.error || 'Invalid input';
      } else {
        closeModal();
      }
    };

    later(() => $('#m-name', modalHost)?.focus(), 60);
  }

  /* ---------- templates ---------- */
  const T = {
    onboarding: () => `
      <div class="welcome">
        <div class="w-aura" aria-hidden="true"></div>
        <div class="w-horizon" aria-hidden="true"></div>
        <div class="w-stage">
          <div class="w-lockup" aria-label="Exited">
            <svg class="w-mark" viewBox="0 0 24 24" fill="none" aria-hidden="true">
              <path class="wm-frame" pathLength="1" d="M15 4H7a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h8" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"/>
              <path class="wm-exit" pathLength="1" d="M9.5 12H15" stroke-width="2.5" stroke-linecap="round"/>
              <circle class="wm-ping wm-ping-1" cx="19.5" cy="12" r="2.2"/>
              <circle class="wm-ping wm-ping-2" cx="19.5" cy="12" r="2.2"/>
              <circle class="wm-node" cx="19.5" cy="12" r="2.2"/>
            </svg>
            <span class="w-word" aria-hidden="true">${'Exited'.split('').map((ch, k) => `<span style="--k:${k}">${ch}</span>`).join('')}</span>
          </div>
          <p class="w-tag">${esc(t('intro_tagline'))}</p>
        </div>
        <button class="btn primary lg" id="begin" type="button">${esc(t('intro_begin'))}</button>
      </div>
      <div class="cred" id="cform" inert>
        <button id="return" type="button">${I.back} ${esc(t('intro_back'))}</button>
        <div class="cred-hero" data-s>
          <h1>${t('onb_title')}</h1>
        </div>
        <div class="fields">
          <div class="field" data-s>
            <label for="cu">${t('onb_user')}</label>
            <div class="input" id="wu"><input id="cu" autocomplete="username" spellcheck="false" placeholder="qQ8x2LkP9vB3" /><span class="mirror" aria-hidden="true"></span><i class="caret" aria-hidden="true"></i></div>
          </div>
          <div class="field" data-s>
            <label for="cp">${t('onb_pass')}</label>
            <div class="input pw" id="wp"><input id="cp" type="password" autocomplete="current-password" placeholder="••••••••••••" /><span class="mirror" aria-hidden="true"></span><i class="caret" aria-hidden="true"></i>
              <button class="eye" id="eye" type="button" aria-label="${esc(t('onb_show_pw'))}">${I.eye}</button></div>
          </div>
        </div>
        <p class="err-msg" id="cerr" role="alert"></p>
        <div data-s style="display:flex;flex-direction:column;gap:12px">
          <button class="btn primary lg" id="csub" type="button"><span class="lbl">${t('onb_login')}</span></button>
          <div style="text-align:center"><button type="button" id="nord-url" class="fine-link" aria-haspopup="dialog">${t('onb_link')}</button></div>
        </div>
      </div>
      <div class="auth" id="auth" aria-live="polite">
        <div class="ringbox" id="ring">
          <svg viewBox="0 0 132 132" aria-hidden="true">
            <circle class="bgc" cx="66" cy="66" r="46" fill="transparent" stroke="#1c1c1c" stroke-width="3"/>
            <g class="arcwrap"><circle class="arc" cx="66" cy="66" r="46" fill="none" stroke-width="3" stroke-linecap="round" transform="rotate(-90 66 66)"/></g>
            <path class="tick" d="M48 67l12 12 24-26" fill="none" stroke-width="4" stroke-linecap="round" stroke-linejoin="round"/>
          </svg>
        </div>
        <div class="auth-t"><b id="at">${t('onb_saving')}</b><span id="as">${t('onb_checking')}</span></div>
      </div>`,

    select: (s) => `
      <div class="s-head" data-s>
        <div class="s-head-l">
          <h1 class="s-title">${t('sel_title')}</h1>
          <span class="s-meta mono" id="s-meta"></span>
        </div>
        <div class="s-head-r">
          <button type="button" class="btn sm ${editMode ? 'primary' : ''}" id="btn-edit">${editMode ? t('sel_done') : t('sel_edit')}</button>
        </div>
      </div>
      <div class="alert-bar" id="s-alert" hidden></div>
      <button type="button" class="auto-card" id="btn-auto" data-s>
        <span class="auto-ic">${I.bolt}</span>
        <span class="auto-body">
          <span class="auto-title">${t('auto_title')} <span class="exp-tag">${t('auto_exp')}</span></span>
          <span class="auto-sub">${t('auto_sub')}</span>
        </span>
        <span class="auto-go">${t('auto_start')} ${I.arrow}</span>
      </button>
      <div class="edit-bar" id="edit-bar" ${editMode ? '' : 'hidden'}>
        <span>${t('sel_edit_hint')}</span>
        <div class="edit-bar-btns">
          <button type="button" class="btn sm" id="btn-reset">${t('sel_reset')}</button>
        </div>
      </div>
      <div class="cities-wrap">
        <div class="cities" role="list">
          ${(s.regions || []).map((c) => `
            <div class="city ${editMode ? 'editing' : ''}" data-s data-id="${esc(c.id)}" role="listitem" tabindex="0">
              <div class="city-acts">
                <button type="button" class="icon-btn act-edit" data-id="${esc(c.id)}" title="${esc(t('sel_edit'))}">${I.edit}</button>
                ${editMode ? `<button type="button" class="icon-btn del act-del" data-id="${esc(c.id)}" title="${esc(t('mod_delete'))}">${I.x}</button>` : ''}
              </div>
              ${renderIcon(c.icon_type || 'flag', c.icon_value || c.cc)}
              <span class="city-name">${esc(regionDisplayName(c))}</span>
              ${!c.is_template && c.address ? `<span class="city-sub mono">${esc(c.address)}</span>` : ''}
            </div>`).join('')}
          <button type="button" class="city city-add" id="btn-add-ip" data-s role="listitem">
            <span class="add-plus">+</span>
            <span class="city-name">${t('sel_add_ip')}</span>
          </button>
        </div>
      </div>`,

    auto: () => {
      const ko = curLang() === 'ko';
      return `<div class="monitor">
        <div class="listening" role="status" data-s>
          <div class="route-line" aria-hidden="true">
            <svg class="route-symbol" viewBox="0 0 24 24" fill="none" aria-hidden="true">
              <path d="M15 4H7a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h8" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/>
              <path class="rs-exit" d="M9.5 12H15" stroke-width="2.4" stroke-linecap="round"/>
              <circle class="rs-node" cx="19.5" cy="12" r="2.2"/>
            </svg>
          </div>
          <h1 id="detect"></h1>
          <p id="guidance"></p>
          <p id="match-note"></p>
          <div class="auto-app-chip" id="auto-app-chip" hidden>
            <span class="dot" aria-hidden="true"></span>
            <span class="app-nm mono" id="auto-app-name"></span>
            <button type="button" id="auto-app-change">${esc(t('auto_app_change'))}</button>
            <button type="button" id="auto-app-clear">${esc(t('auto_app_clear'))}</button>
          </div>
          <div class="auto-fallback" id="auto-fallback">
            <span>${esc(t('auto_fb_q'))}</span>
            <button type="button" class="link-inline" id="auto-choose-app">${esc(t('auto_fb_act'))}</button>
          </div>
        </div>
        <dl data-s>${[ko ? '매치 서버' : 'Match server', t('auto_loc_lbl')].map((label, i) => `<div><dt>${label}</dt><dd id="detail-${i}">—</dd></div>`).join('')}</dl>
        <button type="button" class="btn lg" id="auto-stop" data-s><i></i>${t('auto_stop')}<kbd>Esc</kbd></button>
      </div>`;
    },

    scanning: (s) => {
      const reg = regionById(s.scan?.region_id, s.scan);
      return `
      <div class="c-head" data-s>
        ${renderIcon(reg.icon_type || 'flag', reg.icon_value || reg.cc, true)}
        <div>
          <div class="t">${esc(t('scan_title', { name: regionDisplayName(reg) }))}</div>
          <div class="s" id="hs">${esc(s.scan?.message || t('scan_init'))}</div>
        </div>
      </div>
      <div class="phases" data-s>
        <div class="ph on" id="ph1"><span>${t('scan_p1')}<em>${t('scan_p1_t')}</em></span><i><b></b></i></div>
        <div class="ph" id="ph2"><span>${t('scan_p2_v')}<em>${t('scan_p2_vt')}</em></span><i><b></b></i></div>
        <div class="ph" id="ph3"><span>${t('scan_p3')}<em>${t('scan_p3_t')}</em></span><i><b></b></i></div>
      </div>
      <div class="field-card" data-s>
        <canvas id="fld" aria-label="VPN subnet scan"></canvas>
        <div class="fc-foot"><span id="fcl" class="mono">${t('scan_fcl_prep')}</span><span class="legend">${t('scan_low')}<b></b>${t('scan_high')}</span></div>
      </div>
      <div class="list-h" data-s><span id="lh">${t('scan_lh_wait')}</span><span>${t('scan_cols')}</span></div>
      <div class="rank" id="rank" aria-live="polite"></div>
      <div class="c-foot">
        <p class="note" id="note">${t('scan_note_init')}</p>
        <button class="btn" id="cancel" type="button">${t('scan_cancel')} <kbd>Esc</kbd></button>
      </div>`;
    },

    ready: (s) => {
      const sc = s.scan;
      const reg = regionById(sc.region_id, sc);
      const routes = sc.routes || [];
      const win = routes.find((r) => r.id === sc.winner) || routes[0];
      const direct = !win || win.id === 'direct';
      const bestMs = sc.best_ms ?? win?.median_ms;
      const dirMs = sc.direct_ms;
      const saved = sc.saved_ms || 0;
      const pct = sc.saved_pct || 0;
      const A = direct ? 0 : (win.entrance_ms ?? 0);
      const B = direct ? (bestMs ?? 0) : Math.max(0.5, (bestMs ?? 0) - A);
      const validVals = routes.filter((x) => x.median_ms != null && (x.loss_pct ?? 0) <= 10).map((x) => x.median_ms);
      const lo = validVals.length ? Math.min(...validVals) : 0;
      const hi = validVals.length ? Math.max(...validVals) : 100;

      return `
      <div class="card hero" data-s>
        <div class="hero-top">
          ${renderIcon(reg.icon_type || 'flag', reg.icon_value || reg.cc, true)}
          <div>
            <div class="t">${direct ? t('rdy_direct_t') : esc(t('rdy_opt_t', { name: regionDisplayName(reg) }))}</div>
            <div class="s">${direct ? t('rdy_direct_s') : esc(t('rdy_ver_s', { n: routes.filter((r) => r.id !== 'direct').length }))}</div>
          </div>
        </div>
        <div class="hero-num">
          <div class="big mono g">${fmt(bestMs)}<small>ms</small></div>
          <div class="save">
            ${saved > 0.5 && !direct ? `<b class="mono">−${fmt(saved)} ms · ${fmt(pct, 0)}%</b>` : `<b class="mono neutral">${t('rdy_direct_badge')}</b>`}
            <span class="mono">${dirMs != null ? t('rdy_vs_direct', { ms: fmt(dirMs) }) : t('rdy_base_done')}</span>
          </div>
        </div>
        <div class="route">
          <div class="node"><b>${t('rdy_my_pc')}</b><span>${t('rdy_local_isp')}</span></div>
          ${direct
            ? `<div class="link-seg" style="--d:1.4s"><span class="mono">${fmt(bestMs)} ms</span><i></i><i></i></div>`
            : `<div class="link-seg" style="--d:.7s"><span class="mono">A ${fmt(A)}</span><i></i><i></i></div>
               <div class="node hl"><b class="mono">${esc(win.label)}</b><span>${esc(cityLabel(win.city))} · NordVPN</span></div>
               <div class="link-seg" style="--d:1.3s"><span class="mono">B ${fmt(B)}</span><i></i><i></i></div>`}
          <div class="node"><b>${esc(regionDisplayName(reg))}</b><span>${t('rdy_game_srv')}</span></div>
        </div>
      </div>
      <div class="card res" data-s>
        ${routes.map((x) => {
          const out = x.status === 'failed' || (x.loss_pct != null && x.loss_pct > 10);
          const col = out ? 'var(--red)' : (x.median_ms != null ? relCol(x.median_ms, lo, hi) : 'var(--mut)');
          const deltaTxt = out
            ? (x.status === 'failed' ? t('rdy_fail') : t('rdy_loss', { p: fmt(x.loss_pct, 0) }))
            : x.id === 'direct'
              ? t('rdy_base')
              : dirMs != null && x.median_ms != null
                ? (() => {
                    const diff = Math.round(x.median_ms) - Math.round(dirMs);
                    return diff < 0 ? `−${-diff}` : (diff > 0 ? `+${diff}` : '±0');
                  })()
                : t('st_ready');
          return `<div class="res-row ${x.id === sc.winner ? 'w' : ''} ${out ? 'out' : ''}" data-host="${esc(x.id)}" title="${out ? esc(x.error || t('rdy_fail')) : esc(t('rdy_row_tip'))}">
            <i class="d" style="background:${col}"></i>
            <div class="nm"><b class="mono">${esc(x.label)}</b><span>${esc(cityLabel(x.city))}</span></div>
            <span class="sv mono">${esc(deltaTxt)}</span>
            <span class="ms mono" style="color:${out ? '' : col}">${x.estimated ? '~' : ''}${fmt(x.median_ms)}</span>
          </div>`;
        }).join('')}
      </div>
      <div class="r-actions" id="ract" data-s>
        <button class="btn primary lg" id="go" type="button" ${sc.winner ? '' : 'disabled'}>
          <span class="fill" id="fill"></span>
          <span class="lbl">${direct ? t('rdy_start_mon') : esc(t('rdy_connect_via', { label: win.label }))} ${I.arrow}</span>
        </button>
        <div class="sub-row">
          <span class="note" id="auto-note">${t('rdy_auto_note')}</span>
          <div class="sub-btns">
            <button class="btn sm" id="rescan" type="button">${t('rdy_rescan')}</button>
          </div>
        </div>
      </div>`;
    },

    connecting: (s) => {
      const sc = s.scan || {};
      const reg = regionById(sc.region_id, sc);
      const isSplit = sc.routing_mode === 'split';
      const steps = [
        ['select', t('cs_fast_select'), t('cs_fast_select_s')],
        ['tunnel', t('cs_v1'), t('cs_v1_s')],
        ['adapter', t('cs_v2'), t('cs_v2_s')],
        ['routing', t('cs_v3'), isSplit ? 'Split Tunnel' : t('cs_v3_s')],
        ['verify', t('cs_v4'), regionDisplayName(reg)],
      ];
      return `
      <div class="fast-conn">
        <div class="card hero" data-s>
          <div class="hero-top">
            ${sc.auto_initiated ? processIcon(sc.process_icon, reg.name) : renderIcon(reg.icon_type || 'flag', reg.icon_value || reg.cc, true)}
            <div>
              <div class="t">
                ${esc(regionDisplayName(reg))}
                ${sc.auto_initiated ? `<span class="exp-tag">${t('auto_title')}</span>` : ''}
                ${isSplit ? `<span class="tag gr">${t('con_split_tag')}</span>` : ''}
              </div>
              <div class="s" id="fc-msg">${esc(sc.message || t('pill_connecting'))}</div>
            </div>
          </div>
        </div>
        <div class="card csteps" id="fc-steps" data-s aria-live="polite">
          ${steps.map((st, idx) => `<div class="cstep ${idx === 0 ? 'run' : ''}" data-stage="${st[0]}"><i></i><span>${esc(st[1])}</span><em class="mono">${esc(st[2])}</em></div>`).join('')}
        </div>
        <div class="sub-row" data-s>
          <span class="note">${t('cs_fast_note')}</span>
          <button class="btn sm" id="fc-abort" type="button">${t('scan_cancel')} <kbd>Esc</kbd></button>
        </div>
      </div>`;
    },

    connected: (s) => {
      const conn = s.connection;
      const reg = regionById(conn.region_id, conn);
      const direct = conn.mode === 'direct';
      const srv = direct ? null : (conn.server || null);
      const dirMs = Number.isFinite(conn.direct_baseline_ms) && conn.direct_baseline_ms > 0 ? conn.direct_baseline_ms : null;
      const initMs = s.telemetry?.current_ms ?? null;
      const vpnSubtitle = srv
        ? esc(t('con_vpn_s', { label: srv.label || 'VPN', city: cityLabel(srv.city), driver: conn.driver || 'OpenVPN' }))
        : esc(`OpenVPN · ${conn.driver || 'VPN'}`);
      const vpnPath = srv
        ? esc(t('con_path_vpn', { tip: conn.tunnel_ip || '—', drv: conn.driver || 'VPN', ip: srv.ip || '—', city: cityLabel(srv.city) }))
        : esc(`Tunnel ${conn.tunnel_ip || '—'} · ${conn.driver || 'VPN'}`);
      let svdCls = 'mono';
      let svdText = t('con_connected');
      let cmpHtml = t('con_live_meas');
      if (direct) {
        svdCls = 'mono neutral';
        svdText = t('rdy_direct_badge');
        cmpHtml = dirMs != null ? esc(t('con_direct_base', { dir: fmt(dirMs) })) : t('con_live_meas');
      } else if (dirMs != null && initMs != null) {
        const rDir = Math.round(dirMs);
        const rCur = Math.round(initMs);
        const delta = rDir - rCur;
        const pct = Math.abs(dirMs - initMs) / dirMs * 100;
        if (delta > 0) {
          svdText = `−${delta} ms`;
          cmpHtml = t('con_saved_cmp', { dir: String(rDir), cur: String(rCur), pct: fmt(pct, 0) });
        } else if (delta < 0) {
          svdCls = 'mono slower';
          svdText = `+${-delta} ms`;
          cmpHtml = t('con_slower_cmp', { dir: String(rDir), cur: String(rCur), pct: fmt(pct, 0) });
        } else {
          svdCls = 'mono neutral';
          svdText = '±0 ms';
          cmpHtml = t('con_same_cmp', { dir: String(rDir), cur: String(rCur) });
        }
      }
      const br = !direct ? (s.better_route || null) : null;
      return `
      <div class="card hero" data-s>
        <div class="hero-top">
          ${conn.auto_mode ? processIcon(conn.process_icon, reg.name) : renderIcon(reg.icon_type || 'flag', reg.icon_value || reg.cc, true)}
          <div>
            <div class="t">
              ${esc(regionDisplayName(reg))}
              ${conn.auto_mode ? `<span class="exp-tag">${t('auto_title')}</span>` : ''}
              ${!direct ? `<span class="tag gr">${conn.routing_mode === 'split' ? t('con_split_tag') : t('con_full_tag')}</span>` : ''}
            </div>
            <div class="s">${direct ? t('con_direct_s') : vpnSubtitle}</div>
          </div>
        </div>
        <div class="hero-num">
          <div class="big mono g"><span id="cur">${fmt(initMs)}</span><small>ms</small></div>
          <div class="save">
            <b class="${svdCls}" id="svd">${svdText}</b>
            <span class="mono" id="dir-cmp">${cmpHtml}</span>
          </div>
        </div>
      </div>
      <div class="better-banner" id="better-banner" ${br ? '' : 'hidden'} role="region" aria-live="polite">
        <div class="bb-l">
          <span class="bb-ic" aria-hidden="true">${I.bolt}</span>
          <div class="bb-copy">
            <b class="bb-title">${t('br_title')}</b>
            <span class="bb-sub mono" id="bb-sub">${br ? esc(`${br.label} · ${cityLabel(br.city)} · ${fmt(br.ms)} ms (−${fmt(br.saved_ms)} ms)`) : ''}</span>
          </div>
        </div>
        <div class="bb-r">
          <button type="button" class="btn sm primary" id="btn-switch-route">${t('br_switch')}</button>
          <button type="button" class="bb-x" id="btn-dismiss-route" aria-label="${esc(t('br_dismiss'))}">${I.x}</button>
        </div>
      </div>
      <div class="card game" id="game" data-s aria-live="polite">
        <div class="gm" id="gm"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="color:var(--mut)" aria-hidden="true"><circle cx="12" cy="12" r="3"/><path d="M19.07 4.93A10 10 0 0 0 6.99 3.34M2.29 9.62A10 10 0 1 0 21.31 8.35"/></svg></div>
        <div class="g-body"><b id="gn">${t('con_game_det')}</b><span id="ge">${t('con_game_sub')}</span></div>
        <div class="g-ping" id="gp" hidden><b class="mono g"><span id="gv">—</span><small>ms</small></b><canvas id="gc"></canvas></div>
      </div>
      <div class="card live" data-s>
        <div class="live-h"><span><i></i>${t('con_telemetry')}</span><span class="mono">${t('con_window')}</span></div>
        <div class="tiles">
          <div class="tile"><div class="tile-h">${t('con_ping')}<span class="tile-v mono" id="tp">—</span></div><canvas id="c-ping"></canvas>
            <div class="sub2 mono"><span>min <b id="pmin">—</b></span><span>avg <b id="pavg">—</b></span><span>p95 <b id="p95">—</b></span></div></div>
          <div class="tile"><div class="tile-h">${t('con_jitter')}<span class="tile-v mono"><span id="tj">—</span><small>ms</small></span></div><canvas id="c-jit"></canvas>
            <div class="sub2 mono"><span>max <b id="pmax">—</b> ms</span></div></div>
          <div class="tile"><div class="tile-h">${t('con_loss')}<span class="tile-v mono"><span id="tl">—</span><small>%</small></span></div><canvas id="c-loss"></canvas>
            <div class="sub2 mono"><span>${t('con_loss_total')} <b id="lsum">—</b></span></div></div>
          <div class="tile"><div class="tile-h">${t('con_traffic')}<span class="tile-v mono">${I.down} <span id="trx">—</span><small>KB/s</small></span></div><canvas id="c-tr"></canvas>
            <div class="sub2 mono"><span>${I.up} <b id="ttx">—</b> KB/s</span><span>${direct ? t('con_def_nic') : t('con_vpn_nic')}</span></div></div>
        </div>
        <div class="routing mono">
          <span class="path">${direct ? t('con_path_direct') : vpnPath} → <span id="dst">${esc(conn.target_ip || regionDisplayName(reg))}</span></span>
          <span class="ok" id="route-ok"><i></i>${direct ? t('pill_monitoring') : t('con_route_ok')}</span>
        </div>
      </div>
      <div class="session" data-s>
        <span>${t('con_session')} <b class="mono" id="ss">00:00:00</b></span>
        <span>${t('con_data')} <b class="mono" id="sb">—</b></span>
        ${!direct && srv && Number.isFinite(srv.load) ? `<span>${t('con_load')} <b class="mono">${srv.load}%</b></span>` : ''}
        <span class="shadow-hint" id="shadow-hint" hidden></span>
      </div>
      <div class="actions" data-s>
        <button class="btn" id="chg" type="button">${I.back} ${t('con_change')}</button>
        <button class="btn danger" id="dc" type="button">${direct ? t('con_stop_mon') : t('con_disconnect')}</button>
      </div>`;
    },
  };

  /* ---------- screen controllers ---------- */
  const INIT = {
    onboarding(el, s) {
      setPill('', t('pill_disconnected'));
      const u = $('#cu', el), p = $('#cp', el), err = $('#cerr', el), sub = $('#csub', el);
      smoothCaret($('#wu', el)); smoothCaret($('#wp', el));
      if (s.credentials_corrupt) {
        err.textContent = t('onb_corrupt');
        err.classList.add('show');
      }
      const link = $('#nord-url', el);
      const ko = curLang() === 'ko';
      const nordUrl = 'https://my.nordaccount.com/dashboard/nordvpn/';
      const guide = document.createElement('dialog');
      guide.className = 'nord-guide walk';
      guide.setAttribute('aria-labelledby', 'guide-title');
      const steps = ko ? [
        ['NordVPN', 'Nord Account에 로그인한 뒤 NordVPN을 선택하세요.'],
        ['Set up NordVPN manually', '아래로 스크롤해 Advanced Settings에서 이 항목을 누르세요.'],
        ['Service credentials', '수동 설정 화면에서 이 탭을 선택하세요.'],
        ['Verify email', '이메일로 받은 인증 코드는 Nord Account 웹사이트에만 입력하세요.'],
        ['Username / Password', '각 항목 오른쪽의 Copy를 눌러 Exited의 해당 입력란에 하나씩 붙여넣으세요.'],
      ] : [
        ['NordVPN', 'Sign in to Nord Account and select NordVPN.'],
        ['Set up NordVPN manually', 'Scroll down to Advanced Settings and select this option.'],
        ['Service credentials', 'Open this tab on the manual setup page.'],
        ['Verify email', 'Enter the code from your email only on the Nord Account website.'],
        ['Username / Password', 'Use Copy to the right of each value and paste them one at a time into Exited.'],
      ];
      const text = (kr, en) => (ko ? kr : en);
      const shots = ['51503341491601', '51503331965073', '51503341496337', '51503331966225'];
      const source = (document.body.dataset.assets || '') + 'guide/';
      const frames = shots.map((id) => `<img draggable="false" src="${source}${id}.png" alt="">`).join('');
      guide.innerHTML = `<header><span>Nord Account</span><button type="button" autofocus aria-label="${text('닫기', 'Close')}">×</button></header>
        <h2 id="guide-title">${text('서비스 자격 증명 찾기', 'Find service credentials')}</h2>
        <div class="walk-view" aria-hidden="true"><div class="movie">${frames}<div class="mail-note"><div class="envelope"></div><strong>Verify email</strong><span>${text('메일로 받은 코드는 Nord Account에만 입력하세요.', 'Enter your email code only on Nord Account.')}</span></div><div class="walk-pointer"><i></i></div></div></div>
        <div class="walk-rail">${steps.map(([name], i) => `<button type="button" aria-label="${i + 1}. ${name}"><i></i></button>`).join('')}</div>
        <div class="walk-copy" aria-live="polite"><strong></strong><p></p></div>
        <div class="walk-controls"><button type="button">← ${text('이전', 'Back')}</button><button type="button"></button><button type="button"></button></div>
        <footer><a href="${nordUrl}" target="_blank" rel="noopener noreferrer">${text('Nord Account 열기', 'Open Nord Account')} ↗</a><button type="button">${text('완료', 'Done')}</button></footer>`;
      el.append(guide);
      const get = (selector) => guide.querySelector(selector);
      const [prev, play, next] = guide.querySelectorAll('.walk-controls button');
      const rail = [...guide.querySelectorAll('.walk-rail button')];
      const pointer = get('.walk-pointer'), layers = [...guide.querySelectorAll('.movie img')], note = get('.mail-note');
      const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;
      let current = 0, elapsed = 0, playing = !reduced, frame = 0, last = 0;
      const length = () => (current === 4 ? 7200 : current === 3 ? 4200 : 5100);
      function controls() {
        prev.disabled = current === 0;
        next.textContent = current === 4 ? text('처음부터', 'Restart') : text('다음 →', 'Next →');
        play.textContent = elapsed >= length() ? text('다시 보기', 'Replay') : playing ? text('일시정지', 'Pause') : text('재생', 'Play');
      }
      function selectStep(i) {
        current = i; elapsed = 0; last = 0;
        get('.walk-copy strong').textContent = `${i + 1} / 5   ${steps[i][0]}`;
        get('.walk-copy p').textContent = steps[i][1];
        rail.forEach((item, k) => item.setAttribute('aria-current', k === i ? 'step' : 'false'));
        controls(); paint();
        if (!reduced) get('.walk-copy').animate([{ opacity: 0, transform: 'translateY(7px)' }, { opacity: 1, transform: 'none' }], { duration: 400 });
      }
      const ease = (x) => { const v = Math.max(0, Math.min(1, x)); return v * v * (3 - 2 * v); };
      const poses = [[0, 2.8, 116, 90, 79, 89], [1, 2.78, 215, 222, 205, 238], [2, 3.12, 268, 128, 275, 123], [2, 3.12, 268, 128, 275, 123], [3, 1.85, 320, 209, 468, 198]];
      const mix = (a, b, k) => a + (b - a) * k;
      const place = ([id, z, cx, cy, tx, ty]) => {
        const x = Math.max(700 - 700 * z, Math.min(0, 350 - cx * z));
        const y = Math.max(375 - 375 * z, Math.min(0, 187.5 - cy * z));
        return { id, z, x, y, px: x + tx * z, py: y + ty * z };
      };
      function paint() {
        const tm = reduced && !playing ? length() - 200 : elapsed;
        const n = current, end = place(poses[n]), old = place(poses[Math.max(0, n - 1)]);
        const intro = ease(tm / 1450), dissolve = ease((tm - 420) / 780), zoom = ease((tm - (n ? 940 : 480)) / 1710);
        const clickAt = n === 4 ? 3360 : 3300;
        const click = tm - clickAt - (n === 4 && tm > 4660 ? 2180 : 0);
        const punch = Math.sin(Math.PI * ease(click / 380)) * 0.022;
        layers.forEach((layer, id) => {
          const incoming = id === end.id;
          const outgoing = id === old.id && n > 0 && n !== 4;
          const visible = incoming || outgoing;
          layer.style.visibility = visible ? 'visible' : 'hidden';
          if (!visible) return;
          let z, x, y, opacity;
          if (n === 3) {
            z = mix(old.z, 1.45, intro); x = mix(old.x, -130, intro); y = mix(old.y, -42, intro); opacity = 1 - 0.88 * intro;
          } else if (incoming) {
            const entry = n === 1 ? 1.62 : n === 4 ? 1.45 : 1;
            z = mix(entry, end.z, zoom);
            x = mix(n === 1 ? -45 : n === 4 ? -130 : 0, end.x, zoom);
            y = mix(n === 1 ? 82 * (1 - intro) : n === 4 ? -42 : 0, end.y, zoom);
            opacity = n === 0 ? 1 : n === 4 ? mix(0.12, 1, intro) : dissolve;
            x -= (end.px - x) * punch; y -= (end.py - y) * punch; z *= 1 + punch;
          } else {
            z = mix(old.z, n === 1 ? 1.62 : 1, intro);
            x = mix(old.x, n === 1 ? -45 : 0, intro); y = mix(old.y, n === 1 ? -235 : 0, intro);
            opacity = 1 - dissolve;
          }
          layer.style.opacity = opacity;
          layer.style.transform = `translate3d(${x / 7}%,${y / 3.75}%,0) scale(${z})`;
        });
        const mail = n === 3 ? intro : n === 4 ? 1 - intro : 0;
        note.style.opacity = mail; note.style.transform = `translateY(${(1 - mail) * (n === 4 ? -22 : 22)}px) scale(${0.85 + 0.15 * mail})`;
        const movement = ease((tm - 650) / 2450);
        const arc = Math.sin(movement * Math.PI);
        const x = mix(n ? old.px : 508, end.px, movement) + arc * 36;
        const y = mix(n ? old.py : 275, end.py, movement) - arc * 55 + (n === 4 ? 37 * end.z * ease((tm - 4170) / 1050) : 0);
        pointer.style.left = x / 7 + '%'; pointer.style.top = y / 3.75 + '%';
        pointer.style.opacity = 1 - mail; pointer.style.transform = `scale(${1 - punch * 10})`;
        const pulse = ease(click / 690);
        pointer.firstChild.style.cssText = `opacity:${click >= 0 ? 1 - pulse : 0};transform:scale(${0.2 + pulse * 1.65})`;
        rail.forEach((item, k) => { item.firstChild.style.transform = `scaleX(${k < current ? 1 : k === current ? Math.min(1, elapsed / length()) : 0})`; });
      }
      function run(now) {
        if (!guide.open || !guide.isConnected || !playing) return;
        if (!document.hidden) {
          elapsed += last ? Math.min(75, now - last) : 0;
          if (elapsed >= length()) {
            if (current === 4) { playing = false; controls(); paint(); return; }
            selectStep(current + 1);
          }
          paint();
        }
        last = now; frame = requestAnimationFrame(run);
      }
      function startWalk() { cancelAnimationFrame(frame); last = 0; controls(); if (playing) frame = requestAnimationFrame(run); }
      function jump(i) { if (i === 5) { playing = true; i = 0; } selectStep(Math.max(0, i)); startWalk(); }
      rail.forEach((item, i) => { item.onclick = () => jump(i); });
      prev.onclick = () => jump(current - 1);
      next.onclick = () => jump(current + 1);
      play.onclick = () => { if (elapsed >= length()) return jump(5); playing = !playing; startWalk(); };
      get('header button').onclick = get('footer button').onclick = () => guide.close();
      guide.onclose = () => cancelAnimationFrame(frame);
      guide.addEventListener('keydown', (event) => {
        event.stopPropagation();
        if (event.key === 'ArrowRight') next.click();
        if (event.key === 'ArrowLeft') prev.click();
      });
      function showGuide() { if (!guide.open) { guide.showModal(); playing = !reduced; jump(0); } }
      guide.onclick = (event) => {
        if (event.target === guide) {
          const r = guide.getBoundingClientRect();
          if (event.clientX < r.left || event.clientX > r.right || event.clientY < r.top || event.clientY > r.bottom) guide.close();
        }
      };
      function openGuideOnly(event) {
        event.preventDefault();
        showGuide();
      }
      function openNord(event) {
        if (document.querySelector('#pv-screens')) return;
        event.preventDefault();
        Promise.resolve().then(() => api().open_nord_manual_url()).then((result) => {
          if (result?.ok === false) throw Error();
        }).catch(() => {
          guide.querySelector('header span').textContent = ko ? '직접 열기: my.nordaccount.com' : 'Visit my.nordaccount.com manually';
        });
      }
      link.onclick = openGuideOnly;
      guide.querySelector('a').onclick = openNord;
      $('#eye', el).onclick = () => {
        const show = p.type === 'password'; p.type = show ? 'text' : 'password';
        $('#eye', el).innerHTML = show ? I.eyeOff : I.eye;
        p.focus(); $('#wp', el)._upd();
      };
      const fail = (w, msg) => {
        w.classList.remove('err'); void w.offsetWidth; w.classList.add('err');
        err.textContent = msg; err.classList.add('show'); $('input', w).focus();
      };
      [u, p].forEach((i) => i.addEventListener('input', () => { i.parentElement.classList.remove('err'); err.classList.remove('show'); }));

      const submit = async () => {
        if (onboardingAnimating) return;
        const uv = u.value.trim(), pv = p.value;
        if (!uv) return fail($('#wu', el), t('onb_err_user'));
        if (pv.length < 4) return fail($('#wp', el), t('onb_err_pass'));
        document.activeElement.blur();
        onboardingAnimating = true;
        const form = $('#cform', el), auth = $('#auth', el), ring = $('#ring', el);
        form.classList.add('gone'); setPill('busy', t('pill_saving'));
        const swap = (titleTxt, subTxt) => {
          const at = $('#at', el), as = $('#as', el);
          if (titleTxt) { at.textContent = titleTxt; at.classList.remove('swap'); void at.offsetWidth; at.classList.add('swap'); }
          as.textContent = subTxt; as.classList.remove('swap'); void as.offsetWidth; as.classList.add('swap');
        };
        form.inert = true;
        let res;
        const transition = new Promise((resolve) => setTimeout(resolve, 320));
        const pending = setTimeout(() => auth.classList.add('on'), 320);
        try { res = await api().save_credentials(uv, pv); } catch { res = null; }
        clearTimeout(pending);
        await transition;
        form.inert = false;
        if (res?.ok) { form.style.visibility = 'hidden'; auth.classList.add('on'); }
        if (!res || !res.ok) {
          onboardingAnimating = false;
          form.classList.remove('gone'); form.style.visibility = ''; auth.classList.remove('on');
          setPill('', t('pill_disconnected'));
          return fail($('#wp', el), res?.error || t('onb_err_save'));
        }
        p.value = '';
        later(() => swap(null, t('onb_encrypting')), 550);
        later(() => ring.classList.add('full'), 950);
        later(() => {
          ring.classList.add('ok');
          $('#at', el).style.color = 'var(--green)';
          swap(t('onb_saved'), t('onb_saved_sub'));
          setPill('', t('pill_disconnected'));
        }, 1300);
        later(() => {
          onboardingAnimating = false;
          if (appState) mountScreen(appState.screen, appState);
        }, 2350);
      };
      sub.onclick = submit;
      [u, p].forEach((i) => i.addEventListener('keydown', (e) => {
        if (e.key !== 'Enter' || e.nativeEvent?.isComposing || e.isComposing || e.keyCode === 229) return;
        e.preventDefault(); i === u && !p.value ? p.focus() : submit();
      }));
      const welcome = $('.welcome', el), fields = $('#cform', el), start = $('#begin', el);
      const toggle = (open) => {
        if (onboardingAnimating) return;
        credentialsOpen = open;
        el.classList.toggle('enter', open);
        welcome.inert = open;
        fields.inert = !open;
        if (open) {
          later(() => u.focus({ preventScroll: true }), 180);
        } else {
          u.value = p.value = ''; p.type = 'password';
          $('#eye', el).innerHTML = I.eye;
          [u, p].forEach((input) => input.dispatchEvent(new Event('input')));
          start.focus({ preventScroll: true });
        }
      };
      start.onclick = () => toggle(true);
      $('#return', el).onclick = () => toggle(false);
      keyHandler = (e) => { if (e.key === 'Escape' && credentialsOpen) toggle(false); };
      if (s.credentials_corrupt || credentialsOpen) toggle(true);
    },

    select(el, s) {
      const updateSelectMeta = (st) => {
        if (st.connection && st.connection.active) {
          const isDir = st.connection.mode === 'direct';
          setPill('ok', isDir ? t('pill_monitoring') : t('pill_connected'), () => api().open_connected());
        } else if (!st.elevated) {
          setPill('warn', t('pill_admin'), () => api().elevate());
        } else {
          setPill('', t('pill_disconnected'));
        }
        const meta = $('#s-meta', el);
        if (meta) {
          if (st.fleet_status === 'ready' && st.fleet) {
            meta.textContent = t('sel_nodes', { n: st.fleet.total_servers.toLocaleString(), s: st.fleet.elapsed_sec });
          } else if (st.catalog_status === 'ready') {
            meta.textContent = t('sel_nodes_ready', { n: st.catalog_count.toLocaleString() });
          } else if (st.catalog_status === 'error') {
            meta.textContent = t('sel_cat_err');
          } else {
            meta.textContent = t('sel_syncing');
          }
        }
        const ab = $('#s-alert', el);
        if (ab) {
          if (st.error && st.error.error) {
            ab.hidden = false;
            ab.innerHTML = `<span>${esc(st.error.error)}</span>${st.error.code === 'needs_admin' ? `<button class="btn primary" id="elev-btn" type="button">${t('sel_elevate')}</button>` : ''}`;
            const eb = $('#elev-btn', ab);
            if (eb) eb.onclick = () => api().elevate();
          } else {
            ab.hidden = true;
            ab.innerHTML = '';
          }
        }
      };
      updateSelectMeta(s);

      $('#btn-edit', el).onclick = () => {
        editMode = !editMode;
        forceMount('select', appState || s);
      };
      const resetBtn = $('#btn-reset', el);
      if (resetBtn) {
        resetBtn.onclick = async () => {
          const res = await api().reset_regions();
          if (res && !res.ok && res.error) showToast('error', res.error);
        };
      }
      $('#btn-auto', el).onclick = async () => {
        const res = await api().start_auto_mode();
        if (res && !res.ok && res.error) showToast('error', res.error);
      };
      $('#btn-add-ip', el).onclick = () => openServerModal(null);

      $$('.act-edit', el).forEach((btn) => {
        btn.onclick = (e) => {
          e.stopPropagation();
          const reg = (appState?.regions || []).find((r) => r.id === btn.dataset.id);
          if (reg) openServerModal(reg);
        };
      });
      $$('.act-del', el).forEach((btn) => {
        btn.onclick = async (e) => {
          e.stopPropagation();
          const res = await api().delete_region(btn.dataset.id);
          if (res && !res.ok && res.error) showToast('error', res.error);
        };
      });

      $$('.city:not(.city-add)', el).forEach((card) => {
        const activate = async (event) => {
          const id = card.dataset.id;
          if (editMode) {
            const reg = (appState?.regions || []).find((r) => r.id === id);
            if (reg) openServerModal(reg);
            return;
          }
          card.classList.add('picked');
          const res = api().fast_connect && !event.shiftKey
            ? await api().fast_connect(id, false)
            : await api().start_scan(id, 'verify', false);
          if (res && !res.ok) {
            card.classList.remove('picked');
            if (res.error) showToast('error', res.error);
          }
        };
        card.onclick = activate;
        card.onkeydown = (e) => { if (e.target === card && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); activate(e); } };
      });

      screenCtrl = { update: updateSelectMeta };
    },

    auto(el, s) {
      const ko = curLang() === 'ko';
      setPill('ok', t('pill_auto'));
      const put = (id, value) => {
        const node = $('#' + id, el);
        if (node && node.textContent !== value) node.textContent = value;
      };
      const chooseApp = () => {
        const curApp = appState?.auto_mode?.target_app;
        openAppPickerModal({
          multi: false,
          selected: curApp ? [curApp] : [],
          async onConfirm(list) {
            const chosen = list && list[0];
            if (!chosen) return;
            const res = await api()?.set_auto_target_app?.(chosen);
            if (res && !res.ok && res.error) showToast('error', res.error);
          },
        });
      };

      const updateAuto = (st) => {
        const am = st.auto_mode || {}, m = am.match, geo = am.geo;
        const found = !!m?.remote_ip, locating = am.status === 'locating';
        const active = am.game_detected ?? !!(am.lobby_game || m?.game);
        const phase = found || locating ? 2 : active ? 1 : 0;
        const dl = $('dl', el);
        if (dl) dl.hidden = !found && !geo && !locating;
        const targetApp = am.target_app || null;
        const name = [m?.game, am.lobby_game?.name, am.lobby_game].find((v) => typeof v === 'string' && v.trim());
        const city = [geo?.city, geo?.country].filter(Boolean).join(', ');
        const titles = ko
          ? [targetApp ? `${targetApp} 대기 중` : '게임을 실행하세요', name || '게임 감지됨', city || '서버 위치 확인 중']
          : [targetApp ? `Waiting for ${targetApp}` : 'Start your game', name || 'Game detected', city || 'Locating server'];
        const hints = ko
          ? [
              targetApp ? '선택한 앱의 서버 연결이 감지되면 분할 터널로 연결합니다.' : '게임이 시작되면 자동으로 감지합니다.',
              targetApp ? '서버 트래픽이 열리면 분할 터널로 최적 경로를 비교합니다.' : '매치가 시작되면 서버 경로를 비교합니다.',
              city ? '매치 서버 위치를 확인했습니다.' : '매치 서버를 찾았습니다.',
            ]
          : [
              targetApp ? 'Split Tunnel starts automatically when this app connects.' : 'Exited detects your game automatically.',
              targetApp ? 'Comparing routes via Split Tunnel once server traffic starts.' : 'Routes are compared when your match starts.',
              city ? 'Match server located.' : 'Match server detected.',
            ];
        put('detect', titles[phase]);
        put('guidance', hints[phase]);
        put('match-note', st.error?.error || '');
        el.dataset.phase = city ? 'located' : String(phase);

        const chip = $('#auto-app-chip', el);
        const fb = $('#auto-fallback', el);
        if (chip && fb) {
          chip.hidden = !targetApp;
          fb.hidden = Boolean(targetApp);
          if (targetApp) put('auto-app-name', `Split Tunnel · ${targetApp}`);
        }

        const endpointTxt = found
          ? [[m.remote_ip, m.remote_port].filter(Boolean).join(':'), m.proto || ''].filter(Boolean).join(' ')
          : t('auto_pending');
        put('detail-0', endpointTxt);
        put('detail-1', city || (found || locating ? t('auto_locating_val') : '—'));
      };
      updateAuto(s);
      $('#auto-choose-app', el).onclick = chooseApp;
      $('#auto-app-change', el).onclick = chooseApp;
      $('#auto-app-clear', el).onclick = async () => {
        const res = await api()?.set_auto_target_app?.(null);
        if (res && !res.ok && res.error) showToast('error', res.error);
      };
      $('#auto-stop', el).onclick = () => api().stop_auto_mode();
      keyHandler = (e) => { if (e.key === 'Escape') api().stop_auto_mode(); };
      screenCtrl = { update: updateAuto };
    },

    scanning(el, s) {
      setPill('busy', t('pill_scanning'));
      const rank = $('#rank', el), hs = $('#hs', el), lh = $('#lh', el), note = $('#note', el);
      const ph = (n) => $('#ph' + n, el);
      const phBar = (n, v) => { const b = $('b', ph(n)); if (b) b.style.width = (clamp(v) * 100) + '%'; };
      $('#cancel', el).onclick = () => api().cancel_scan();
      keyHandler = (e) => { if (e.key === 'Escape') api().cancel_scan(); };

      const g = prep($('#fld', el));
      const COLS = 32, ROWS = 15, N = COLS * ROWS;
      const gx = g ? g.w / COLS : 14, gy = g ? g.h / ROWS : 10;
      const dots = Array.from({ length: N }, (_, i) => ({
        i,
        cx: gx * (i % COLS) + gx / 2,
        cy: gy * ((i / COLS) | 0) + gy / 2,
        ms: null,
        col: '#262626',
        t: (i / N) * 850,
        cand: false,
      }));
      const order = dots.map((_, i) => i).sort(() => Math.random() - 0.5);
      order.forEach((idx, k) => { dots[idx].t = (k / N) * 820 + Math.random() * 60; });

      let t0 = performance.now(), fleetLoaded = false, dimT = 0, scanDone = false, lastDraw = 0;
      const fclEl = $('#fcl', el);
      const rowEls = new Map();
      const probeData = new Map();

      const applyFleetDots = (sc) => {
        if (fleetLoaded || !sc.fleet_rtts || !sc.fleet_rtts.length) return;
        fleetLoaded = true;
        dimT = performance.now();
        const rtts = sc.fleet_rtts;
        const candSet = new Set((sc.routes || []).filter((r) => r.id !== 'direct').map((r) => r.entrance_ms));
        let marked = 0;
        for (let i = 0; i < N; i++) {
          const val = rtts[i % rtts.length];
          dots[i].ms = val;
          dots[i].col = val != null ? absCol(val) : '#262626';
          if (val != null && candSet.has(val) && marked < 4) {
            dots[i].cand = true;
            marked++;
          }
        }
        const fs = sc.fleet_stats;
        if (fs) {
          fclEl.textContent = t('scan_fcl_done', {
            alive: fs.alive_subnets,
            total: fs.total_subnets,
            servers: fs.total_servers.toLocaleString(),
          });
        }
        ph(1).classList.replace('on', 'done'); phBar(1, 1);
        ph(2).classList.add('on');
        lh.textContent = t('scan_lh_ver', { n: Math.max(0, (sc.routes?.length || 1) - 1) });
        note.textContent = t('scan_note_ver');
      };

      const draw = (now) => {
        if (!g) return;
        if (document.hidden) {
          if (!scanDone) rafId = requestAnimationFrame(draw);
          return;
        }
        const dimmed = dimT ? clamp((now - dimT) / 500) : 0;
        const minStep = (fleetLoaded && dimmed >= 1) ? 55 : 28;
        if (lastDraw && now - lastDraw < minStep && !scanDone) {
          rafId = requestAnimationFrame(draw);
          return;
        }
        lastDraw = now;
        const dt = now - t0, { x, w, h } = g;
        x.clearRect(0, 0, w, h);
        let seen = 0;
        for (let i = 0; i < N; i++) {
          const d = dots[i];
          const on = fleetLoaded || dt >= d.t;
          if (on) seen++;
          const pop = on ? clamp((dt - d.t) / 220) : 0;
          x.globalAlpha = on ? (d.cand ? 1 : 1 - dimmed * 0.78) : 1;
          x.fillStyle = on ? d.col : '#1a1a1a';
          x.beginPath(); x.arc(d.cx, d.cy, 1.6 + (on ? (1 - pop) * 1.4 + 0.45 : 0), 0, 7); x.fill();
          if (d.cand && dimmed) {
            x.globalAlpha = dimmed; x.strokeStyle = '#f2f2f2'; x.lineWidth = 1;
            x.beginPath(); x.arc(d.cx, d.cy, 5 + Math.sin(now / 260 + d.i) * 0.8, 0, 7); x.stroke();
          }
        }
        x.globalAlpha = 1;
        if (!fleetLoaded) {
          fclEl.textContent = t('scan_fcl_run', { seen: Math.min(seen, 480) });
          phBar(1, Math.min(0.92, dt / 900));
        }
        if (!scanDone) rafId = requestAnimationFrame(draw);
      };
      rafId = requestAnimationFrame(draw);

      const ensureRows = (sc) => {
        const routes = sc.routes || [];
        routes.forEach((r, idx) => {
          if (!rowEls.has(r.id)) {
            const n = document.createElement('div');
            n.className = 'row';
            n.style.top = (idx * 42) + 'px';
            n.innerHTML = `<i class="d"></i><div class="nm"><b class="mono">${esc(r.label)}</b><span>${esc(cityLabel(r.city))}</span></div>
              <span class="entr mono">${r.id === 'direct' ? '—' : (r.entrance_ms != null ? 'A ' + fmt(r.entrance_ms, 0) : '—')}</span>
              <span class="probes">${'<i></i>'.repeat(6)}</span>
              <span class="ms mono">—</span><span class="st">${t('st_wait')}</span>`;
            rank.appendChild(n);
            rowEls.set(r.id, n);
            probeData.set(r.id, []);
            requestAnimationFrame(() => requestAnimationFrame(() => n.classList.add('in')));
          }
          const n = rowEls.get(r.id);
          const isCur = ['connecting', 'checking', 'retrying', 'testing'].includes(r.status);
          n.classList.toggle('cur', isCur);
          n.classList.toggle('out', r.status === 'failed' || (r.loss_pct != null && r.loss_pct > 10));
          const stEl = $('.st', n);
          if (r.status === 'connecting') stEl.innerHTML = `<span class="tag run"><span class="spin"></span>${t('st_tunnel')}</span>`;
          else if (r.status === 'checking') stEl.innerHTML = `<span class="tag run"><span class="spin"></span>${t('st_recv')}</span>`;
          else if (r.status === 'retrying') stEl.innerHTML = `<span class="tag run"><span class="spin"></span>${t('st_retry')}</span>`;
          else if (r.status === 'testing') stEl.innerHTML = `<span class="tag run"><span class="spin"></span>${r.id === 'direct' ? t('st_measure') : t('st_probe')}</span>`;
          else if (r.status === 'failed') { stEl.innerHTML = `<span class="tag bad">${t('st_excl')}</span>`; $('.d', n).style.background = 'var(--red)'; }
          else if (r.status === 'done') {
            const lostOut = r.loss_pct != null && r.loss_pct > 10;
            stEl.innerHTML = lostOut
              ? `<span class="tag bad">${t('st_excl')}</span>`
              : (r.id === 'direct' ? `<span class="tag gr" style="color:var(--mut);background:var(--s2)">${t('st_base')}</span>` : `<span class="dim">${t('st_done')}</span>`);
            if (r.median_ms != null) {
              $('.ms', n).textContent = fmt(r.median_ms);
              const c = lostOut ? 'var(--red)' : absCol(r.median_ms);
              $('.ms', n).style.color = c; $('.d', n).style.background = c;
            }
          } else if (r.status === 'ready') {
            stEl.innerHTML = `<span class="dim">${t('st_ready')}</span>`;
            if (r.median_ms != null) $('.ms', n).textContent = '~' + fmt(r.median_ms);
          }
          if (Array.isArray(r.probes) && r.probes.length) {
            const ps = $$('.probes i', n);
            r.probes.forEach((v, k) => {
              if (!ps[k]) return;
              ps[k].classList.add('hit');
              if (v == null) ps[k].classList.add('lost');
              else ps[k].style.background = absCol(v);
            });
          }
        });
      };

      const updateScan = (st) => {
        const sc = st.scan;
        if (!sc) return;
        hs.textContent = sc.message || '';
        applyFleetDots(sc);
        ensureRows(sc);
        if (fleetLoaded) {
          const p2 = clamp((sc.progress - 0.16) / 0.84);
          phBar(2, p2);
          setPill('busy', t('pill_verifying'));
        }
        if (sc.phase === 'complete') {
          scanDone = true;
          ph(2).classList.replace('on', 'done'); phBar(2, 1);
          const routes = sc.routes || [];
          routes.forEach((r, i) => {
            const n = rowEls.get(r.id);
            if (!n) return;
            n.style.top = (i * 42) + 'px';
            if (r.id === sc.winner) {
              n.classList.add('win-row');
              $('.st', n).innerHTML = `<span class="tag ok">${t('st_best')}</span>`;
            }
          });
          setPill('', t('pill_ready'));
        }
      };

      const onProbe = (routeId, seq, rtt) => {
        const n = rowEls.get(routeId);
        if (!n) return;
        const ps = $$('.probes i', n);
        if (ps[seq]) {
          ps[seq].classList.add('hit');
          if (rtt == null) ps[seq].classList.add('lost');
          else ps[seq].style.background = absCol(rtt);
        }
        const arr = probeData.get(routeId) || [];
        if (rtt != null) arr.push(rtt);
        probeData.set(routeId, arr);
        const m = median(arr);
        if (m != null) $('.ms', n).textContent = fmt(m);
      };

      updateScan(s);
      screenCtrl = { update: updateScan, onProbe };
    },

    ready(el, s) {
      setPill('', t('pill_ready'));
      const sc = s.scan;
      const reg = regionById(sc.region_id, sc);
      const direct = sc.winner === 'direct';
      const goBtn = $('#go', el), fill = $('#fill', el);
      let connectStarted = false;
      let autoTimer = null;

      const cancelAuto = () => {
        if (autoTimer) { clearTimeout(autoTimer); autoTimer = null; }
        fill.classList.remove('run');
      };

      const showConnectingChecklist = (isDirect) => {
        setPill('busy', isDirect ? t('pill_preparing') : t('pill_connecting'));
        const steps = isDirect
          ? [['tunnel', t('cs_d1'), t('cs_d1_s')], ['routing', t('cs_d2'), t('cs_d2_s')], ['verify', t('cs_d3'), t('cs_d3_s')]]
          : [['tunnel', t('cs_v1'), t('cs_v1_s')], ['adapter', t('cs_v2'), t('cs_v2_s')], ['routing', t('cs_v3'), t('cs_v3_s')], ['verify', t('cs_v4'), regionDisplayName(reg)]];
        const box = $('#ract', el);
        if (!box) return;
        box.style.animation = 'none';
        box.innerHTML = `<div class="card csteps" aria-live="polite">${steps.map((st) => `<div class="cstep" data-stage="${st[0]}"><i></i><span>${esc(st[1])}</span><em class="mono">${esc(st[2])}</em></div>`).join('')}</div>
          <div class="sub-row"><span class="note">${t('cs_failover')}</span><button class="btn sm" id="abort" type="button">${t('scan_cancel')}</button></div>`;
        box.classList.remove('swap'); void box.offsetWidth; box.classList.add('swap');
        $('#abort', el).onclick = () => api().cancel_scan();
        const first = $('.cstep', box);
        if (first) first.classList.add('run');
      };

      const doConnect = async (hostOverride = null) => {
        if (connectStarted) return;
        connectStarted = true;
        cancelAuto();
        const isDir = hostOverride ? hostOverride === 'direct' : direct;
        showConnectingChecklist(isDir);
        const res = hostOverride ? await api().connect_server(hostOverride) : await api().connect_optimal();
        if (res && !res.ok) {
          connectStarted = false;
          if (res.error) showToast('error', res.error);
          if (appState) mountScreen(appState.screen, appState);
        }
      };

      if (s.screen === 'connecting') {
        connectStarted = true;
        showConnectingChecklist(false);
      }

      if (goBtn) goBtn.onclick = () => doConnect();
      const rescanBtn = $('#rescan', el);
      if (rescanBtn) rescanBtn.onclick = () => { cancelAuto(); api().start_scan(sc.region_id, 'verify', true); };

      $$('.res-row:not(.out)', el).forEach((row) => {
        row.onclick = () => doConnect(row.dataset.host);
      });
      keyHandler = (e) => { if (e.key === 'Escape') { cancelAuto(); api().back_to_select(); } };

      const stageOrder = ['tunnel', 'adapter', 'routing', 'verify'];
      screenCtrl = {
        onConnectStage(stage, detail) {
          const box = $('#ract', el);
          if (!box) return;
          const idx = stageOrder.indexOf(stage);
          $$('.cstep', box).forEach((stepEl) => {
            const si = stageOrder.indexOf(stepEl.dataset.stage);
            if (si < idx) {
              stepEl.classList.remove('run'); stepEl.classList.add('ok');
              stepEl.querySelector('i').innerHTML = I.check;
            } else if (si === idx) {
              stepEl.classList.add('run');
              if (detail) stepEl.querySelector('em').textContent = detail;
            }
          });
        },
        update(st) {
          if (st.screen === 'connecting' && !connectStarted) {
            connectStarted = true;
            cancelAuto();
            showConnectingChecklist(false);
          }
        },
      };
    },

    connecting(el, s) {
      setPill('busy', t('pill_connecting'));
      const stageOrder = ['select', 'tunnel', 'adapter', 'routing', 'verify'];
      const msgEl = $('#fc-msg', el);
      const box = $('#fc-steps', el);
      $('#fc-abort', el).onclick = () => api().cancel_scan();
      keyHandler = (e) => { if (e.key === 'Escape') api().cancel_scan(); };

      screenCtrl = {
        onConnectStage(stage, detail) {
          if (!box) return;
          const idx = stageOrder.indexOf(stage);
          if (idx < 0) return;
          $$('.cstep', box).forEach((stepEl) => {
            const si = stageOrder.indexOf(stepEl.dataset.stage);
            if (si < idx) {
              stepEl.classList.remove('run'); stepEl.classList.add('ok');
              stepEl.querySelector('i').innerHTML = I.check;
            } else if (si === idx) {
              stepEl.classList.add('run');
              if (detail) stepEl.querySelector('em').textContent = detail;
            }
          });
        },
        update(st) {
          if (msgEl && st.scan?.message) msgEl.textContent = st.scan.message;
        },
      };
    },

    connected(el, s) {
      const conn = s.connection;
      const direct = conn.mode === 'direct';
      const dirMs = Number.isFinite(conn.direct_baseline_ms) && conn.direct_baseline_ms > 0 ? conn.direct_baseline_ms : null;
      setPill('ok', direct ? t('pill_monitoring') : t('pill_connected'));

      const H = { ping: [], jit: [], loss: [], rx: [], tx: [], game: [] };
      let G = null, pushT = performance.now(), tickMs = 1000, hasGameFresh = false;
      let gameDetectedName = null, gameDetectedIp = null, gameIcon = null;

      // Smooth 60fps canvas scroll when visible; completely halted (0% CPU/GPU) when minimized/hidden.
      const paintCharts = (frac = 0) => {
        if (!G || document.hidden || !el.isConnected) return;
        if (!G.gc && !$('#gp', el).hidden) G.gc = prep($('#gc', el));
        const validP = H.ping.filter((v) => v != null);
        const lastP = validP.length ? validP[validP.length - 1] : null;
        const pc = direct || dirMs == null || (lastP != null && lastP <= dirMs + 0.05) ? GREEN : RED;
        if (validP.length >= 2) {
          spark(G.ping, H.ping, { color: pc, frac, lo: Math.min(...validP) - 2, hi: Math.max(...validP) + 2 });
        }
        const validJ = H.jit.filter(Number.isFinite);
        if (validJ.length >= 2) {
          spark(G.jit, H.jit, { color: (validJ[validJ.length - 1] || 0) > 6 ? RED : GREEN, frac, lo: 0, hi: Math.max(8, ...validJ) });
        }
        if (H.loss.length >= 2) {
          spark(G.loss, H.loss, { color: H.loss.slice(-4).some((v) => v > 0) ? RED : GREEN, frac, lo: 0, hi: 100 });
        }
        if (H.rx.length >= 2) {
          const top = Math.max(20, ...H.rx, ...H.tx) * 1.1;
          spark(G.tr, H.rx, { color: FG, frac, lo: 0, hi: top });
          if (H.tx.length >= 2) drawOver(G.tr, H.tx, top, frac);
        }
        if (G.gc && H.game.length >= 2) {
          spark(G.gc, H.game, { color: GREEN, frac: hasGameFresh ? frac : 1, fill: false, width: 1.3, pad: 2 });
        }
      };

      const stopChartLoop = () => {
        if (rafId) {
          cancelAnimationFrame(rafId);
          rafId = 0;
        }
      };

      const chartFrame = (now) => {
        rafId = 0;
        if (document.hidden || !el.isConnected) return;
        if (G) paintCharts(clamp((now - pushT) / tickMs));
        rafId = requestAnimationFrame(chartFrame);
      };

      const ensureChartLoop = () => {
        if (document.hidden || !el.isConnected) {
          stopChartLoop();
          return;
        }
        if (!rafId) rafId = requestAnimationFrame(chartFrame);
      };

      later(() => {
        G = { ping: prep($('#c-ping', el)), jit: prep($('#c-jit', el)), loss: prep($('#c-loss', el)), tr: prep($('#c-tr', el)), gc: null };
        ensureChartLoop();
      }, 30);

      const applyTelemetry = (tm) => {
        if (!tm) return;
        const now = performance.now();
        const dt = now - pushT;
        if (dt > 400 && dt < 2500) tickMs = tickMs * 0.7 + dt * 0.3;
        pushT = now;
        const hist = tm.history || [];
        H.ping = hist.map((p) => p.ping);
        H.jit = hist.map((p) => p.jitter);
        H.loss = hist.map((p) => (p.lost ? 100 : 0));
        if (!H.rx.length) {
          H.rx = hist.slice(-60, -1).map((h) => h.rx).filter(Number.isFinite);
          H.tx = hist.slice(-60, -1).map((h) => h.tx).filter(Number.isFinite);
        }
        if (Number.isFinite(tm.rx_kbps)) {
          H.rx.push(tm.rx_kbps);
          if (H.rx.length > 60) H.rx.shift();
        }
        if (Number.isFinite(tm.tx_kbps)) {
          H.tx.push(tm.tx_kbps);
          if (H.tx.length > 60) H.tx.shift();
        }

        const p = Number.isFinite(tm.current_ms) ? tm.current_ms : null;
        const ok = direct || dirMs == null || (p != null && p <= dirMs + 0.05);
        const curEl = $('#cur', el);
        if (p != null) {
          curEl.textContent = fmt(p);
          curEl.parentElement.style.color = ok ? 'var(--green)' : 'var(--red)';
        } else {
          curEl.textContent = '—';
          curEl.parentElement.style.color = 'var(--red)';
        }

        const svdEl = $('#svd', el);
        const cmpEl = $('#dir-cmp', el);
        if (!direct && dirMs != null && p != null) {
          const rDir = Math.round(dirMs);
          const rCur = Math.round(p);
          const delta = rDir - rCur;
          const pct = Math.abs(dirMs - p) / dirMs * 100;
          if (delta > 0) {
            svdEl.className = 'mono';
            svdEl.textContent = `−${delta} ms`;
            cmpEl.innerHTML = t('con_saved_cmp', { dir: String(rDir), cur: String(rCur), pct: fmt(pct, 0) });
          } else if (delta < 0) {
            svdEl.className = 'mono slower';
            svdEl.textContent = `+${-delta} ms`;
            cmpEl.innerHTML = t('con_slower_cmp', { dir: String(rDir), cur: String(rCur), pct: fmt(pct, 0) });
          } else {
            svdEl.className = 'mono neutral';
            svdEl.textContent = '±0 ms';
            cmpEl.innerHTML = t('con_same_cmp', { dir: String(rDir), cur: String(rCur) });
          }
        } else if (!direct) {
          svdEl.className = 'mono';
          svdEl.textContent = t('con_connected');
          cmpEl.textContent = t('con_live_meas');
        }

        $('#tp', el).innerHTML = p != null ? `${fmt(p)}<small>ms</small>` : '—';
        $('#tp', el).style.color = p != null ? (ok ? 'var(--green)' : 'var(--red)') : 'var(--fg)';
        $('#pmin', el).textContent = fmt(tm.min_ms);
        $('#pavg', el).textContent = fmt(tm.avg_ms);
        $('#p95', el).textContent = fmt(tm.p95_ms);
        const validJit = H.jit.filter(Number.isFinite);
        $('#pmax', el).textContent = validJit.length ? fmt(Math.max(...validJit)) : '—';

        const tj = $('#tj', el);
        if (Number.isFinite(tm.jitter_ms)) {
          tj.textContent = fmt(tm.jitter_ms);
          tj.parentElement.style.color = tm.jitter_ms > 6 ? 'var(--red)' : 'var(--green)';
        } else {
          tj.textContent = '—';
          tj.parentElement.style.color = 'var(--fg)';
        }

        const tl = $('#tl', el);
        if (Number.isFinite(tm.loss_pct) && (tm.sent || 0) > 0) {
          tl.textContent = fmt(tm.loss_pct, 1);
          tl.parentElement.style.color = tm.loss_pct > 1 ? 'var(--red)' : 'var(--green)';
          $('#lsum', el).textContent = String(Math.max(0, (tm.sent || 0) - (tm.received || 0)));
        } else {
          tl.textContent = '—';
          tl.parentElement.style.color = 'var(--fg)';
          $('#lsum', el).textContent = '—';
        }

        $('#trx', el).textContent = Number.isFinite(tm.rx_kbps) ? fmt(tm.rx_kbps, 0) : '—';
        $('#ttx', el).textContent = Number.isFinite(tm.tx_kbps) ? fmt(tm.tx_kbps, 0) : '—';

        const sec = tm.uptime_sec || 0;
        const hh = String((sec / 3600) | 0).padStart(2, '0');
        const mm = String(((sec / 60) | 0) % 60).padStart(2, '0');
        const ss = String(sec % 60).padStart(2, '0');
        $('#ss', el).textContent = `${hh}:${mm}:${ss}`;
        $('#sb', el).textContent = Number.isFinite(tm.total_mb) ? `${fmt(tm.total_mb, 1)} MB` : '—';

        const rok = $('#route-ok', el);
        if (rok) rok.innerHTML = `<i></i>${tm.routed ? (direct ? t('pill_monitoring') : t('con_route_ok')) : t('con_route_chk')}`;

        const games = tm.games || [];
        const card = $('#game', el);
        if (games.length > 0) {
          const gm = games[0];
          const name = gm.game?.trim() || (curLang() === 'ko' ? '게임 감지됨' : 'Game detected');
          const ep = gm.endpoints && gm.endpoints[0];
          const epIp = ep ? ep.remote_ip : null;
          const icon = appState?.connection?.process_icon;
          if (gameDetectedName !== name || gameIcon !== icon) {
            gameDetectedName = name;
            gameIcon = icon;
            card.classList.add('found');
            $('#gm', el).innerHTML = processIcon(icon, gm.game);
            $$('.g-body,.gm,.g-ping', card).forEach((n) => { n.classList.remove('swap'); void n.offsetWidth; n.classList.add('swap'); });
          }
          if (gameDetectedIp !== epIp) {
            gameDetectedIp = epIp;
            H.game = [];
            if (G && G.gc) G.gc.x.clearRect(0, 0, G.gc.w, G.gc.h);
          }
          const routedTag = ep ? (ep.routed_via_vpn ? t('con_via_vpn') : t('con_direct_tag')) : (direct ? t('con_direct_tag') : t('con_running'));
          $('#gn', el).innerHTML = `${esc(name)} <span class="tag gr">${esc(routedTag)}</span>`;
          $('#ge', el).innerHTML = ep
            ? `<span class="mono">${esc(ep.remote_ip)}:${esc(String(ep.remote_port))} · ${esc(ep.proto)}</span>`
            : t('con_lobby_wait');
          if (ep) $('#dst', el).textContent = ep.remote_ip;
          const gp = Number.isFinite(gm.ping_ms) ? gm.ping_ms : null;
          hasGameFresh = gp != null;
          if (gp != null) {
            $('#gp', el).hidden = false;
            if (G && !G.gc) G.gc = prep($('#gc', el));
            H.game.push(gp);
            if (H.game.length > 40) H.game.shift();
            $('#gv', el).textContent = fmt(gp);
            $('#gv', el).parentElement.style.color = gp > 150 ? 'var(--red)' : 'var(--green)';
          } else if (ep) {
            $('#gp', el).hidden = false;
            $('#gv', el).textContent = '—';
            $('#gv', el).parentElement.style.color = 'var(--mut)';
          } else {
            $('#gp', el).hidden = true;
          }
        } else if (gameDetectedName !== null) {
          gameDetectedName = null;
          gameDetectedIp = null;
          gameIcon = null;
          hasGameFresh = false;
          H.game = [];
          card.classList.remove('found');
          $('#gm', el).innerHTML = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="color:var(--mut)" aria-hidden="true"><circle cx="12" cy="12" r="3"/><path d="M19.07 4.93A10 10 0 0 0 6.99 3.34M2.29 9.62A10 10 0 1 0 21.31 8.35"/></svg>';
          $('#gn', el).textContent = t('con_game_det');
          $('#ge', el).textContent = t('con_game_sub');
          $('#gp', el).hidden = true;
        }
        ensureChartLoop();
      };

      let activeBetterHost = s.better_route?.host || null;
      const syncBetterRoute = (st) => {
        const banner = $('#better-banner', el);
        const subEl = $('#bb-sub', el);
        const hintEl = $('#shadow-hint', el);
        const br = !direct ? (st?.better_route || null) : null;
        activeBetterHost = br ? br.host : null;
        if (banner) {
          banner.hidden = !br;
          if (br && subEl) {
            subEl.textContent = `${br.label} · ${cityLabel(br.city)} · ${fmt(br.ms)} ms (−${fmt(br.saved_ms)} ms)`;
          }
        }
        if (hintEl) {
          const sh = !direct ? (st?.shadow_status || 'idle') : 'idle';
          if (sh === 'probing' && st?.shadow_target) {
            hintEl.hidden = false;
            hintEl.textContent = t('br_probing', { label: st.shadow_target });
          } else if (sh === 'cooldown') {
            hintEl.hidden = false;
            hintEl.textContent = t('br_cooldown');
          } else {
            hintEl.hidden = true;
            hintEl.textContent = '';
          }
        }
      };
      syncBetterRoute(s);

      const switchBtn = $('#btn-switch-route', el);
      if (switchBtn) {
        switchBtn.onclick = async () => {
          if (!activeBetterHost) return;
          switchBtn.disabled = true;
          const res = await api().switch_server(activeBetterHost);
          if (res && !res.ok) {
            switchBtn.disabled = false;
            if (res.error) showToast('error', res.error);
          }
        };
      }
      const dismissBtn = $('#btn-dismiss-route', el);
      if (dismissBtn) {
        dismissBtn.onclick = () => api().dismiss_better_route();
      }

      $('#chg', el).onclick = () => api().leave_connected();
      $('#dc', el).onclick = () => api().disconnect();
      if (s.telemetry) applyTelemetry(s.telemetry);
      screenCtrl = { onTelemetry: applyTelemetry, update: syncBetterRoute, onVisible: ensureChartLoop, onHidden: stopChartLoop };
    },
  };

  /* ---------- persistent bottom-right connected dock ---------- */
  function syncDock(s, liveTelemetry = null) {
    const dock = $('#conn-dock');
    if (!dock) return;
    const conn = s && s.connection;
    const show = Boolean(conn && conn.active && s.screen !== 'connected' && s.screen !== 'onboarding');
    dock.hidden = !show;
    if (!show) return;
    const isDir = conn.mode === 'direct';
    const srv = conn.server;
    const reg = regionById(conn.region_id, conn);
    $('#dock-title').textContent = isDir
      ? `${regionDisplayName(reg)} · ${t('dock_direct')}`
      : `${srv ? srv.label : ''} ${srv ? cityLabel(srv.city) : regionDisplayName(reg)}`.trim();
    $('#dock-sub').textContent = isDir
      ? t('dock_direct')
      : (conn.routing_mode === 'split' ? t('dock_split') : t('dock_full'));
    const curMs = (liveTelemetry && liveTelemetry.current_ms != null)
      ? liveTelemetry.current_ms
      : (s.telemetry && s.telemetry.current_ms != null ? s.telemetry.current_ms : null);
    $('#dock-ms').textContent = curMs != null ? `${fmt(curMs)} ms` : '—';
  }

  /* ---------- screen router ---------- */
  function syncHeader(s) {
    document.documentElement.lang = curLang();
    $('#tb-cred').title = t('tb_cred');
    $('#tb-min').title = t('tb_min');
    $('#tb-min').setAttribute('aria-label', t('tb_min'));
    $('#tb-close').title = t('tb_close');
    $('#tb-close').setAttribute('aria-label', t('tb_close'));

    $('#tb-cred').hidden = s.screen === 'onboarding' || s.busy || !!s.connection || !!s.auto_mode?.enabled;

    const updBtn = $('#tb-update');
    if (updBtn) {
      const upd = s.update;
      const showUpd = Boolean(upd && upd.available && upd.latest);
      updBtn.hidden = !showUpd;
      if (showUpd) {
        const lbl = $('#tb-update-lbl');
        if (lbl) lbl.textContent = upd.latest;
        const tip = t('tb_update_tip', { ver: upd.latest });
        updBtn.title = tip;
        updBtn.setAttribute('aria-label', tip);
      }
    }

    syncDock(s);
  }

  function mountScreen(name, s) {
    const target = (name === 'connecting' && !s.scan?.fast_connect && s.scan?.routes?.length)
      ? 'ready'
      : name;
    const regionsSig = JSON.stringify(s.regions || []);
    const connSig = target === 'connected'
      ? JSON.stringify([s.connection?.mode, s.connection?.routing_mode, s.connection?.region_id, s.connection?.server?.host, s.connection?.driver, s.connection?.direct_baseline_ms])
      : '';
    const langNow = curLang();
    const needsFullRemount =
      currentScreen !== target ||
      !screenEl ||
      langNow !== lastLocale ||
      (target === 'select' && regionsSig !== lastRegionsSig) ||
      (target === 'connected' && connSig !== lastConnSig);

    lastLocale = langNow;
    lastRegionsSig = regionsSig;
    lastConnSig = connSig;

    if (!needsFullRemount) {
      syncHeader(s);
      if (screenCtrl && screenCtrl.update) screenCtrl.update(s);
      return;
    }

    if (currentScreen === 'scanning' && target === 'ready' && !readyHoldTimer) {
      if (screenCtrl && screenCtrl.update) screenCtrl.update(s);
      readyHoldTimer = setTimeout(() => {
        readyHoldTimer = null;
        if (appState && (appState.screen === 'ready' || appState.screen === 'connecting')) {
          forceMount('ready', appState);
        }
      }, 950);
      return;
    }
    forceMount(target, s);
  }

  function forceMount(target, s) {
    clearLoops();
    currentScreen = target;
    const old = view.querySelector('.screen:not(.leave)');
    if (old) { old.classList.add('leave'); setTimeout(() => old.remove(), 260); }
    const el = document.createElement('section');
    el.className = 'screen';
    el.dataset.screen = target;
    el.innerHTML = T[target](s);
    $$('[data-s]', el).forEach((n, i) => n.style.setProperty('--i', i));
    view.appendChild(el);
    screenEl = el;
    $('.win').dataset.screen = target;
    syncHeader(s);
    if (target !== 'onboarding') credentialsOpen = false;
    if (INIT[target]) INIT[target](el, s);
  }

  /* ---------- bridge (RoutePilotBridge kept as alias so main.py works unchanged) ---------- */
  window.ExitedBridge = window.RoutePilotBridge = {
    onEvent(evt) {
      if (!evt) return;
      if (evt.type === 'state' && evt.state) {
        appState = evt.state;
        if (!onboardingAnimating) mountScreen(evt.state.screen, evt.state);
      } else if (evt.type === 'probe') {
        if (screenCtrl && screenCtrl.onProbe) screenCtrl.onProbe(evt.route_id, evt.seq, evt.rtt);
      } else if (evt.type === 'connect_stage') {
        if (screenCtrl && screenCtrl.onConnectStage) screenCtrl.onConnectStage(evt.stage, evt.detail);
      } else if (evt.type === 'telemetry') {
        if (appState) syncDock(appState, evt.telemetry);
        if (screenCtrl && screenCtrl.onTelemetry) screenCtrl.onTelemetry(evt.telemetry);
      } else if (evt.type === 'toast') {
        showToast(evt.level, evt.message);
      }
    },
  };

  /* ---------- chrome bindings ---------- */
  document.addEventListener('keydown', (e) => {
    const pickerHost = $('#app-picker-host');
    if (pickerHost && e.key === 'Escape') {
      pickerHost.remove();
      return;
    }
    if (pickerHost) return;
    if (!modalHost.hidden && e.key === 'Escape') {
      modalHost.hidden = true;
      modalHost.innerHTML = '';
      return;
    }
    if (!modalHost.hidden && e.key === 'Tab') {
      const f = $$('button:not([disabled]),input:not([disabled]),select,[tabindex]:not([tabindex="-1"])', modalHost);
      if (f.length) {
        const first = f[0], last = f[f.length - 1];
        if (!modalHost.contains(document.activeElement)) { e.preventDefault(); first.focus(); return; }
        if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); return; }
        if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); return; }
      }
      return;
    }
    if (!modalHost.hidden) return;
    if (keyHandler) keyHandler(e);
  });
  $('#tb-min').onclick = () => api().window_minimize();
  $('#tb-close').onclick = () => api().window_close();
  const tbUpdateBtn = $('#tb-update');
  if (tbUpdateBtn) tbUpdateBtn.onclick = () => api().open_update_url();
  $('#tb-cred').onclick = async () => {
    const res = await api().delete_credentials();
    if (res && !res.ok && res.error) showToast('error', res.error);
  };
  const connDockBtn = $('#conn-dock');
  if (connDockBtn) connDockBtn.onclick = () => api().open_connected();
  document.addEventListener('visibilitychange', () => {
    document.body.classList.toggle('app-hidden', document.hidden);
    if (document.hidden) {
      if (screenCtrl && screenCtrl.onHidden) screenCtrl.onHidden();
    } else if (screenCtrl && screenCtrl.onVisible) {
      screenCtrl.onVisible();
    }
  });
  window.addEventListener('blur', () => document.body.classList.add('app-unfocused'));
  window.addEventListener('focus', () => {
    document.body.classList.remove('app-unfocused');
    if (screenCtrl && screenCtrl.onVisible) screenCtrl.onVisible();
  });
  window.addEventListener('beforeunload', () => clearLoops());
  async function initialize() {
    if (native) {
      document.addEventListener('mousedown', (e) => {
        if (e.button === 0 && e.target.closest('.pywebview-drag-region') && !e.target.closest('button,#pill')) {
          tauri.window.getCurrentWindow().startDragging();
        }
      });
      await tauri.event.listen('exited', ({ payload }) => window.ExitedBridge.onEvent(payload));
    }
    const s = await api().get_state();
    if (!appState) window.ExitedBridge.onEvent({ type: 'state', state: s });
  }
  if (native) initialize().catch(() => showToast('error', 'Could not initialize Exited. Restart the app.'));
  else window.addEventListener('pywebviewready', initialize);
})();
