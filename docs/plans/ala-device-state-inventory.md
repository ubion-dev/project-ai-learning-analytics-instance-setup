# ALA 장비 상태 목록 (R1)

작성일: 2026-12-23 · 기준 코드: `0.1.0rc45`(`a512047`) · 상태: 코드 조사 결과에 독립 대조 지적을 반영. 실제 장비에서 확인한 내용은 없다.

인용한 `파일:줄`은 모두 기준 커밋 `a512047`의 번호다. '게시된 RC45까지'는 `0.1.0rc45`와 그 이전 버전, '수정 포함 버전(번호 미정)'은 D-01·D-02·D-03·D-06·D-07의 수정이 들어갈 이후 버전을 뜻한다. 후자는 아직 배포되지 않았다.

RC42에서 RC45로 오면서 새로 생기거나 없어진 항목은 없다. `install.sh`와 `scripts/`는 바뀌지 않았고, 동작이 달라진 S-117, S-119, S-215, S-501, S-506, S-803만 고쳤다.

`설정 원복 → 간편 설정 → 재부팅 → 유지 확인`을 반복하기 위해, ala가 장비에 남기는 상태를 모두 모은 목록이다.
원복 대상을 확정하는 문서가 아니다. 허용 목록은 R2에서 이 문서의 번호로 정하고 사용자 승인을 받는다.

## 1. 읽는 법

### 전제

- 기준점은 **패키지와 ala 프로그램은 설치된 채로, ala가 넣은 설정만 없는 상태**다.
- 방식은 설정 전용 리셋 스크립트다. 디스크 이미지와 LVM 스냅샷은 채택하지 않았다.
- 장비에서 간편 설정을 이미 실행했는지, 재부팅 뒤 풀리는 설정이 있는지는 모른다. 실행 전·부분 실행·완료 상태를 모두 가정한다.
- 근거는 `파일:줄`이다. `setup-*.sh`, `common.sh`, `bin/`, `lib/`는 `scripts/rocky-linux/` 아래에 있다.
- 코드에 근거가 없고 패키지·systemd·GNOME 등의 일반 동작에서 끌어낸 내용은 **추정**으로 표시한다.

### 열과 약어

| 표기 | 뜻 |
|---|---|
| 구분: **설정** | 원복 후보 |
| 구분: **패키지** / **프로그램** | 패키지·드라이버 / ala 프로그램. 유지 |
| 구분: **데이터** | 데이터·이력. 판단이 필요하며 이유를 적음 |
| **판단** | 설정이지만 원복 여부를 사용자나 리드가 정해야 함. 4장에 모음 |
| 형태: 통째 / 일부 | ala가 파일 전체를 만듦 / 기존 파일의 키·블록만 고침 |
| 잔존: 예 / 아니오 | 재부팅 뒤 남는지 |
| 스냅샷: `R` | 루트 LV에 있음. `docs/INSTALL.md:32-38` 예시에는 `/home` LV가 없어 사용자 홈도 여기에 포함됨 |
| 스냅샷: `V` | `/var` LV에 있음. 루트 스냅샷만으로는 돌아가지 않음 |
| 스냅샷: `B` | `/boot` 표준 파티션. LVM 스냅샷 대상이 아님 |
| 스냅샷: `-` | tmpfs·프로세스 상태라 해당 없음 |

스냅샷 열은 권장 파티션을 따랐을 때의 값이다. 실제 장비의 파티션은 확인하지 않았다.

### 원본 복구 근거의 등급

| 등급 | 뜻 |
|---|---|
| **A 역산** | 추가한 내용이 고정돼 있어, 그 부분만 정확히 빼면 추가 전 내용이 됨 |
| **B 직전 사본** | 덮어쓰기 직전 사본이 있을 수 있음. **설치 전 원본이라는 뜻이 아님** |
| **C 신규** | 코드가 '없을 때만 만든다'. 내용이 일치하면 삭제가 곧 원상태 |
| **D 없음** | 이전 값을 어디에도 남기지 않음 |

사본을 만드는 경로는 네 가지다.

| 경로 | 사본 위치 | 근거 |
|---|---|---|
| `backup_file` | 같은 디렉터리의 `.<파일명>.backup.<시각>.<PID>`. `.bashrc`의 사본 이름은 점이 두 개인 `..bashrc.backup.*` | `common.sh:24-27` |
| `_backup_file` | `/var/lib/ala/backups/<파일명>.<나노초>.backup` (0600) | `ala/display.py:582-591` |
| Chrome 정책 | `/var/lib/rocky-setup/chrome-policy-backups/did-display.<나노초>.<PID>.json` | `lib/chrome_policy.py:90-93` |
| Bash 보조 | `~/.bashrc.ala-backup.XXXXXX` | `setup-bash-assist.sh:128-129` |

세 가지 주의점이 있다.

- 재실행으로 다시 덮어쓰면 ala가 쓴 내용의 사본도 생긴다. 가장 오래된 사본도 'ala가 처음 고치기 직전'까지만 보여 준다.
- 대상 파일이 없었으면 사본도 없다. 따라서 '사본 없음'만으로 신규 생성이라고 단정할 수 없다. 사본이 지워졌을 수도 있다.
- 설치 로그의 `[적용] 설정: <경로>` 줄은 그 실행이 파일을 썼다는 보조 근거다(`common.sh:99`). 로그는 S-501에 남는다. ala를 거치지 않고 셸 스크립트를 직접 실행했다면 로그가 없다.

## 2. 상태 목록

### 2.1 시스템 설정 (S-101 ~ S-139)

영역은 모두 시스템(root)이다.

| ID | 대상 | 만드는 곳 | 변경 | 잔존 | 재부팅·재로그인 뒤 적용 경로 | 구분 | 스냅샷 |
|---|---|---|---|---|---|---|---|
| S-101 | `/etc/dconf/profile/user`의 `system-db:rocky_setup` 줄 | `common.sh:152-175` | 생성/수정 | 예 | 파일 자체. 세션이 시작될 때 읽음 | 설정 | R |
| S-102 | `/etc/dconf/db/rocky_setup.d/00-display` (화면 꺼짐·잠금·절전 5개 키) | `setup-display.sh:21-34` | 생성/수정 | 예 | S-106으로 컴파일된 뒤 세션에서 적용 | 설정 | R |
| S-103 | `/etc/dconf/db/rocky_setup.d/locks/display` | `setup-display.sh:22,36-42` | 생성/수정 | 예 | 위와 같음. 사용자 값보다 우선 | 설정 | R |
| S-104 | `/etc/dconf/db/rocky_setup.d/10-updates` (GNOME Software 3개 키) | `setup-update-policy.sh:29-36` | 생성/수정 | 예 | 위와 같음 | 설정 | R |
| S-105 | `/etc/dconf/db/rocky_setup.d/locks/updates` | `setup-update-policy.sh:30,38-42` | 생성/수정 | 예 | 위와 같음 | 설정 | R |
| S-106 | `/etc/dconf/db/rocky_setup` (컴파일된 DB)와 `rocky_setup.d/`, `locks/` 디렉터리 | `common.sh:171,176-190` | 생성/수정 | 예 | 파일 자체. 원본을 지워도 DB가 남으면 정책이 유지됨(추정) | 설정 | R |
| S-107 | 옛 정책 디렉터리 `/etc/dconf/db/rocky-kiosk.d`를 옮긴 결과와 `.rocky-kiosk.d.migrated.*` | `common.sh:123-151` | 이동 | 예 | 옮긴 내용은 S-106에 합쳐져 적용 | 설정·판단 | R |
| S-108 | `/etc/systemd/logind.conf.d/60-rocky-kiosk.conf` | `setup-display.sh:48-52` | 생성/수정 | 예 | logind가 부팅 때 읽음 | 설정 | R |
| S-109 | 절전 target 5개 mask: `sleep` `suspend` `hibernate` `hybrid-sleep` `suspend-then-hibernate` | `setup-display.sh:53`, `common.sh:63-70` | 링크 생성 | 예 | `/etc/systemd/system/`의 `/dev/null` 링크(추정) | 설정 | R |
| S-110 | 자동 업데이트 unit 10개 mask: `dnf-automatic*` timer 4·service 4, `packagekit.service`, `packagekit-offline-update.service` | `setup-update-policy.sh:49-54` | 링크 생성, timer 중지 | 예 | 위와 같음 | 설정·판단 | R |
| S-111 | `/etc/opt/chrome/policies/managed/did-display.json` (3개 키 `false`) | `lib/chrome_policy.py:15-16,69-108`, `setup-base.sh:32` | 생성/수정 | 예 | Chrome이 시작할 때 읽음(추정) | 설정 | R |
| S-112 | `/etc/opt/chrome/policies/`, `managed/`의 소유자·권한 0755 | `lib/chrome_policy.py:59-66,84-85` | 생성/수정 | 예 | 파일 자체 | 설정·판단 | R |
| S-113 | `/etc/gdm/custom.conf`의 표식과 `AutomaticLoginEnable`, `AutomaticLogin` | `ala/display.py:156-201,707-711` | 생성/수정 | 예 | GDM이 부팅 때 읽어 자동 로그인 | 설정 | R |
| S-114 | `gdm.service` enable | `ala/display.py:720-724` | 링크 생성 | 예 | systemd 부팅 | 설정·판단 | R |
| S-115 | 기본 target을 `graphical.target`으로 지정 | `ala/display.py:725-728` | 링크 수정 | 예 | systemd 부팅 | 설정·판단 | R |
| S-116 | `/etc/systemd/user/ala-chrome.service`, 추가 화면별 `ala-chrome@<대상>.service` | `ala/display.py:73-76,120-140,712-718`, `ala/display_reset.py:437-445` | 생성/수정 | 예 | enable하지 않음. S-201 → `_session` → 시작 요청(`ala/display.py:1551`) | 설정 | R |
| S-117 | `/etc/systemd/user/ala-screen-coverage.service` | `ala/screen_coverage.py:54-76` | 생성/수정 | 예 | S-201 → `_session`이 시작(`ala/display.py:1477-1481`). 활성 GNOME 로그인이 없으면 다음 로그인으로 미룸(`ala/screen_coverage.py:93-104`) | 설정 | R |
| S-118 | `/etc/systemd/user/ala-setup-preview.service` | `ala/setup_preview.py:55-72` | 생성/수정 | 예 | 초기 준비 중에만 `_session`이 시작(`ala/display.py:1484-1491`) | 설정 | R |
| S-119 | `/usr/share/gnome-shell/extensions/ala-display@example.com/`의 `metadata.json`, `extension.js` | `ala/display.py:295-300,719`, `ala/service.py:92-105` | 생성/수정 | 예 | S-203에 등록돼 있으면 GNOME Shell이 로그인 때 로드. 화면 잠금·해제는 새 로그인으로 보지 않아 S-507 배치를 다시 적용하지 않음(`assets/gnome-extension/ala-display@example.com/extension.js:21-24`) | 설정 | R |
| S-120 | `/etc/systemd/system/ala-display-onboarding.service`, `.timer`와 timer enable | `ala/display_onboarding.py:207-246` | 생성/수정 | 예 | timer가 부팅 15초 뒤부터 15초 간격. **설정을 다시 씀** | 설정 | R |
| S-121 | `/etc/systemd/system/ala-screen-swap-recover.service`, `.timer`와 둘 다 enable | `ala/screen_swap.py:696-732` | 생성/수정 | 예 | 부팅 때 service, 이후 timer 15초 간격. **설정을 다시 쓸 수 있음** | 설정 | R |
| S-122 | `/etc/systemd/system/ala-display-reset-recover.service`, `.timer`와 둘 다 enable | `ala/display_reset.py:313-346` | 생성/수정 | 예 | 완료 뒤에도 부팅 service는 남음(`ala/display_reset.py:797-802`). **설정을 다시 쓸 수 있음** | 설정 | R |
| S-123 | `/etc/systemd/system/ala-monitor-profile.service`, `.timer`와 timer enable | `ala/monitor_profiles.py:133-162` | 생성/수정 | 예 | 부팅 15초 뒤부터 15초 간격. 저장 배치를 다시 적용 | 설정 | R |
| S-124 | `/etc/systemd/system/ala-frontend.service`, `.timer`와 timer enable | `ala/auto_update.py:23-69`, `ala/display.py:662-687` | 생성/수정 | 예 | 부팅 60초 뒤부터 60초 간격. 화면 새로고침 | 설정 | R |
| S-125 | `/etc/systemd/system/ala-runtime-nightly.service`, `.timer`와 timer enable | `ala/auto_update.py:49-57,142-167,210-223` | 생성/수정 | 예 | 매일 03시. **화면 코드·자동 시작 등록을 바꿀 수 있음** | 설정 | R |
| S-126 | `/etc/systemd/system/ala-cli-update.service`, `.timer`와 timer enable | `ala/auto_update.py:39-48,142-167,210-223` | 생성/수정 | 예 | 6시간 간격, 놓친 실행은 부팅 뒤 실행. **ala 버전을 바꿀 수 있음** | 설정 | R |
| S-127 | `/etc/docker/daemon.json`의 로그 정책 (`log-driver`, `log-opts`) | `setup-docker.sh:40-58` | 생성/수정 | 예 | dockerd가 시작할 때 읽음 | 설정·판단 | R |
| S-128 | `/etc/docker/daemon.json`의 NVIDIA runtime 등록 | `setup-nvidia-container.sh:28-36` | 생성/수정 | 예 | 위와 같음 | 설정·판단 | R |
| S-129 | 시간대 | `setup-base.sh:41` | 링크 수정 | 예 | `/etc/localtime`(추정) | 설정·판단 | R |
| S-130 | `chronyd` enable·시작 | `setup-base.sh:44`, `common.sh:58-62` | 링크 생성 | 예 | systemd 부팅 | 설정·판단 | R |
| S-131 | `sshd`, `firewalld` enable·시작 | `setup-ssh.sh:74-75`, `common.sh:58-62` | 링크 생성 | 예 | systemd 부팅 | 설정·판단 | R |
| S-132 | 방화벽 zone에 현재 SSH 수신 포트 추가 (runtime·permanent) | `setup-ssh.sh:57-70` | 규칙 추가 | permanent만 예 | firewalld. 파일은 `/etc/firewalld/zones/<zone>.xml`(추정) | 설정·판단 | R |
| S-133 | SSH 호스트 키 (없을 때 `sshd-keygen.target`으로 생성) | `setup-ssh.sh:18-19` | 생성 | 예 | sshd가 읽음. 경로는 `/etc/ssh/`(추정) | 데이터 | R |
| S-134 | `docker`, `containerd` enable·시작 | `setup-docker.sh:61-70` | 링크 생성 | 예 | systemd 부팅 | 패키지 | R |
| S-135 | 대상 계정의 로그인 셸을 `/bin/bash`로 변경 | `setup-bash.sh:127-132` | `/etc/passwd` 수정 | 예 | 로그인 | 설정·판단 | R |

#### 원복 방법과 순서

| ID | 형태 | ala 소유 판별 | 원본 근거 | 되돌리는 방법 | 순서·금지 |
|---|---|---|---|---|---|
| S-101 | 일부 | 줄 `system-db:rocky_setup`이 정확히 일치 | A. 예외: 파일이 없던 장비에서는 `user-db:user` 한 줄이 남고, 옛 `system-db:rocky-kiosk` 줄은 돌아오지 않음(`common.sh:159-167`). 둘 다 동작에는 영향 없음(추정). 사본 `.user.backup.*`은 B | 그 줄만 제거. 다른 줄은 보존 | S-106보다 **먼저**. 단, `rocky_setup.d`에 ala 것이 아닌 정책(S-107 등)이 남으면 이 줄도 유지. 지우면 그 정책까지 꺼짐. 파일 자체는 삭제 금지. dconf 패키지가 제공하는 파일일 수 있음(추정) |
| S-102~105 | 통째 | 내용이 설치된 버전의 heredoc과 바이트까지 일치. 검사 코드가 같은 원문을 씀(`ala/engine.py:48-53,273-275`) | 이전 파일이 있었다면 B | 일치하는 파일만 삭제 | 내용이 다르면 관리자 수정으로 보고 중단. 다른 버전이 쓴 내용일 수도 있으므로 `/opt/ala/releases/`의 원문과도 비교 |
| S-106 | 통째 | 이름 `rocky_setup`이 ala 고유 | C에 가까움. S-107은 예외 | `.d`에 남은 정책이 없으면 디렉터리와 DB 삭제, 있으면 `dconf update`로 다시 컴파일 | S-101~105 뒤. 숨김 사본(`.00-display.backup.*` 등)도 이 디렉터리에 있음 |
| S-107 | 이동 | 이름 | 옮기기 전 내용은 `.migrated.*`에 있음. 단순 이름 변경이면 흔적 없음 | 자동 원복하지 않고 남은 정책을 보고 | 관리자가 만든 정책이 섞였을 수 있음 |
| S-108 | 통째 | heredoc과 일치 | 이전 파일이 있었다면 B | 삭제 | logind 재시작 금지. 현재 세션이 끊길 수 있음(추정). 다음 부팅에 반영 |
| S-109 | 링크 | **표식 없음**. ala 이전에 관리자가 mask했는지 알 수 없음 | D | unit별 `systemctl unmask` | `/dev/null` 링크인지 먼저 확인. unmask 뒤 자동 절전이 살아날 수 있어 간편 설정까지 짧게 진행 |
| S-110 | 링크 | **표식 없음**. 설치되지 않은 unit도 mask함(`setup-update-policy.sh:48`) | D | unit별 `systemctl unmask`. 중지한 timer의 이전 enable 여부는 모름 | 해제하면 PackageKit이 오프라인 업데이트를 예약할 수 있음(추정). 예약이 생기면 간편 설정이 중단됨(`setup-update-policy.sh:15-18`) |
| S-111 | 통째 | 고정 파일명이고 키가 3개 이내, 값이 모두 `false` | 사본은 B | 3개 키만 제거하고, 비면 삭제 | 다른 키가 있으면 그 키를 보존. `managed/` 안에 사본을 두지 않음. Chrome이 숨김 파일도 읽음(`lib/chrome_policy.py:91`) |
| S-112 | 권한 | 없음 | D | 유지 | 다른 정책 파일이 같은 디렉터리를 씀 |
| S-113 | 일부 | 표식 `# ala managed automatic login`(`ala/display.py:24`) | 키가 원래 있었다면 값이 덮어써짐. `/var/lib/ala/backups/custom.conf.*`에서 **표식이 없는 가장 최근 사본**이 B | 표식과 두 키를 제거. 표식 없는 사본에 두 키가 있으면 그 값을 제안 | 표식이 없으면 손대지 않음. 파일 전체를 사본으로 바꾸지 않음. 실행 중인 GDM 재시작 금지 |
| S-114, S-115 | 링크 | **표식 없음** | D | 유지 권장 | 되돌리면 그래픽 로그인이 사라져 화면 반복 검증을 할 수 없음 |
| S-116 | 통째 | 표식 `# ala managed display service`(`ala/display.py:26`) | C. 표식 없는 동명 파일은 덮어쓰지 않음(`ala/display.py:716-717`) | 중지 → 사용자 systemd에서 `reset-failed` → 삭제 → 사용자 `daemon-reload` | S-201을 먼저 없애고, 서비스를 멈춘 뒤 삭제. 실패 상태는 unit을 지워도 재부팅 전까지 남을 수 있음(추정). 남으면 로그인 시작(`ala/display.py:1526-1528`)과 초기 준비(`ala/display_onboarding.py:404-405`)가 막힘. 이 파일은 계정별이 아니라 공용이다. 화면 계정의 사용자 systemd가 실행 중이 아님을 확인했으면 멈출 서비스도 지울 실패 상태도 없으므로 바로 삭제. 실행 중인데 연결하지 못할 때만 보류 |
| S-117 | 통째 | 표식(`ala/screen_coverage.py:19`) | C(`ala/screen_coverage.py:74-75`) | 위와 같음 | **S-116보다 먼저 중지**. 살아 있으면 Chrome이 사라진 출력에 대기 창을 새로 띄움(`ala/screen_coverage.py:271-296`) |
| S-118 | 통째 | 표식(`ala/setup_preview.py:16`) | C(`ala/setup_preview.py:68-69`) | 위와 같음 | S-116보다 먼저 중지 |
| S-119 | 통째 | 고정 UUID이고 내용이 `/opt/ala/releases/` 중 한 버전의 `assets/`와 일치. 현재 버전이 아니라 마지막으로 적용한 버전의 내용일 수 있음 | 이전 파일이 있었다면 B | 두 파일과 빈 디렉터리 삭제 | S-203을 먼저 해제. 로그인된 GNOME은 로그아웃 전까지 이미 로드한 확장을 계속 실행(추정) |
| S-120 | 통째 | 표식(`ala/display_onboarding.py:21`) | C(`ala/display_onboarding.py:240-241`) | timer `disable --now` → service가 실행 중이 아님을 확인 → 삭제 → `daemon-reload` | **가장 먼저 중지**. timer를 꺼도 이미 실행 중인 service는 멈추지 않음. 잠금을 쥔 채 종료를 기다리지 않음. 3장 1·2번 참고 |
| S-121 | 통째 | 표식(`ala/screen_swap.py:20`) | C(`ala/screen_swap.py:723-724`) | timer와 service 모두 disable → 삭제 | 미완료 교환이 있으면 중단. 기록 S-505보다 먼저 해제 |
| S-122 | 통째 | 표식(`ala/display_reset.py:26`) | C(`ala/display_reset.py:340-341`) | 위와 같음 | 미완료 초기화가 있으면 중단. 기록 S-506보다 먼저 해제 |
| S-123 | 통째 | 표식(`ala/monitor_profiles.py:17`) | C(`ala/monitor_profiles.py:157-158`) | 위와 같음 | 배치 시험 중이면 중단. S-507보다 먼저 해제 |
| S-124~126 | 통째 | 표식 `# ala managed local update schedule`(`ala/auto_update.py:19`) | C(`ala/auto_update.py:157-158`) | 위와 같음 | 세 기능 중 하나만 켜도, 또는 자동 운영을 켜지 않고 '최초 준비'만 실행해도(`ala/auto_update.py:183`) unit 파일 6개가 모두 생김(`ala/auto_update.py:155-161`). 이 service들은 시간 제한이 없음(`ala/auto_update.py:37`). S-125, S-126은 S-509의 `enabled` 값과 함께 맞춤. S-126을 끄지 않으면 반복 도중 버전이 바뀔 수 있음 |
| S-127 | 일부 | 값이 `local`, `20m`, `5`와 정확히 일치. 표식 없음 | A. 사본 `.daemon.json.backup.*`은 B | 유지 권장. 되돌린다면 두 키만 제거 | 적용에 Docker 재시작이 필요해 컨테이너가 영향받음 |
| S-128 | 일부 | `runtimes.nvidia`. 표식 없고 `nvidia-ctk`가 내용을 정함 | 사본은 B | 유지 권장 | GPU 컨테이너가 동작하지 않게 됨. NVIDIA 유지 방침과 묶임 |
| S-129, S-130 | 링크 | **표식 없음** | D | 유지 권장 | 시간이 틀어지면 인증서 검증과 로그 비교가 어려워짐 |
| S-131, S-132 | 규칙·링크 | **표식 없음** | D | **원복 금지 권장** | 원격 접속이 끊길 수 있음 |
| S-133 | 통째 | 없음 | 코드가 기존 키를 보존 | **삭제 금지** | 삭제하면 접속 지문이 바뀜 |
| S-134 | 링크 | 없음 | D | 유지 | Docker 유지 방침 |
| S-135 | 일부 | 없음 | D. 이전 셸을 기록하지 않음 | 유지하고 보고 | 원래 Bash였다면 변경 자체가 없음 |

S-136~S-139는 비워 둔다.

### 2.2 사용자 영역 (S-201 ~ S-219)

화면 계정의 홈에 생긴다. `root_bash`를 켰다면 S-206~S-211은 root 홈에도 생긴다(`setup-bash.sh:138-142`).
화면 계정을 바꾼 적이 있으면 S-201~S-219가 **이전 계정의 홈에도** 남을 수 있다. 계정은 S-402가 등록되기 전에만 바꿀 수 있다(`ala/service.py:67-69`).
과거 계정은 S-501의 실행별 `config.json`으로 찾는다(`ala/jobs.py:158`). 접수가 중간에 끊긴 실행은 폴더만 있고 `config.json`이나 `result.json`이 없을 수 있다(`ala/jobs.py:149-160`).
읽지 못한 기록이 있으면 '이전 계정 없음'으로 처리하지 않고 '확인 불가'로 알린 뒤 중단한다.
스냅샷은 모두 `R`이다. `/home`을 따로 나눴다면 그 LV에 속한다.

| ID | 대상 | 만드는 곳 | 변경 | 잔존 | 재부팅·재로그인 뒤 적용 경로 | 구분 |
|---|---|---|---|---|---|---|
| S-201 | `~/.config/autostart/ala-display.desktop` | `ala/display.py:143-153,608-623` | 생성/수정/삭제 | 예 | GNOME 로그인 → `ala _session`. **화면 자동 시작의 출발점**. 이전 계정에 남은 파일은 실행돼도 계정 불일치로 거부됨(`ala/display.py:818-819`) | 설정 |
| S-202 | 사용자 dconf의 `org.gnome.mutter dynamic-workspaces`, `org.gnome.desktop.wm.preferences num-workspaces` | `ala/display.py:38-41,328-380` | 수정 | 예 | dconf. **로그인마다 다시 씀**(`ala/display.py:1468-1472`) | 설정·판단 |
| S-203 | 사용자 dconf의 `org.gnome.shell enabled-extensions`에 추가한 UUID | `ala/display.py:303-325,1172` | 수정 | 예 | dconf → GNOME Shell. 로그인 때 다시 쓰지는 않음 | 설정 |
| S-204 | `~/.config/gnome-initial-setup-done` | `ala/display.py:629-638` | 생성/소유자 수정 | 예 | GNOME 첫 실행 화면을 건너뜀 | 설정·판단 |
| S-205 | 위 항목들의 상위 디렉터리 `~/.config/`, `~/.config/autostart/` | `ala/system.py:114-115` | 생성 | 예 | 해당 없음 | 설정·판단 |
| S-206 | `~/.bashrc`의 `# server-bash managed hook` 블록과 권한 0600 | `setup-bash.sh:89-105` | 생성/수정 | 예 | 대화형 Bash 시작 | 설정 |
| S-207 | `~/.bashrc`의 `# ala bash-assist load`, `# ala bash-assist attach` 블록 | `setup-bash-assist.sh:38-57,115-131` | 수정 | 예 | 대화형 Bash 시작 | 설정 |
| S-208 | `~/.bash_profile` (로그인 프로필이 전혀 없을 때만) | `setup-bash.sh:107-113` | 생성 | 예 | 로그인 셸 | 설정 |
| S-209 | `~/.config/server-bash/`의 `managed`, `init.bash`, `server.theme.sh`, `oh-my-bash.commit` | `setup-bash.sh:42-43,54,58-87,121` | 생성/수정 | 예 | S-206이 읽음 | 설정 |
| S-210 | `~/.oh-my-bash/` (git clone)과 `custom/themes/server/server.theme.sh` | `setup-bash.sh:46-57,69` | 생성/수정 | 예 | S-209의 `init.bash`가 읽음 | 설정·판단 |
| S-211 | `~/.config/server-bash/ble-0.4.0-devel3/`와 `.ala-release` | `setup-bash-assist.sh:28-30,92-113` | 생성 | 예 | S-207이 읽음 | 설정·판단 |
| S-212 | `~/.config/blesh/init.sh` (제안 글자색 한 줄) | `setup-bash-assist.sh:132-143` | 생성 | 예 | ble.sh가 읽음 | 설정 |
| S-213 | Chrome 표시 프로필: `~/.config/ala/chrome-display/`, `chrome-displays/<대상>/`과 표식 `.ala-display-profile` | `ala/display.py:850-852,1666-1677` | 생성/수정 | 예 | S-116이 실행하는 Chrome이 사용 | 데이터 |
| S-214 | 안내용 Chrome 프로필: `~/.config/ala/chrome-setup-preview/`, `chrome-wait/<대상>/` | `ala/display.py:1666-1677` | 생성/수정 | 예 | S-117, S-118이 실행하는 Chrome이 사용 | 데이터 |
| S-215 | `~/.local/state/ala/chrome-health.json`, `screens/<대상>/chrome-health.json` | `ala/display_health.py:99-103,279-291` | 생성/수정 | 예 | 실행 중 계속 갱신. 부팅 ID가 다르면 무효(`ala/display_health.py:137-138`). 자동으로 고른 출력도 `placement`에 적지만(`ala/display_health.py:614-624`) 새로 시작할 때 이어받지 않음 | 데이터 |
| S-216 | `~/.local/state/ala/control/<대상>/request.json`, `request.lock` | `ala/frontend.py:128-139,211-226` | 생성/수정 | 예 | 수명이 짧은 요청. 재부팅 뒤 재사용 안 함 | 데이터 |
| S-217 | `~/.config/chrome-did/` (수동 명령 `chrome-did`의 프로필) | `bin/chrome-did:52-54` | 생성/수정 | 예 | 자동 실행 없음 | 데이터 |
| S-218 | 사용자 홈의 사본: `..bashrc.backup.*`, `.bashrc.ala-backup.*`, `~/.config/server-bash/.*.backup.*`, `~/.oh-my-bash/custom/themes/server/.*.backup.*` | `common.sh:24-27`, `setup-bash-assist.sh:128-129`, `setup-bash.sh:37` | 생성 | 예 | 해당 없음 | 데이터 |
| S-219 | Chrome 캐시: `~/.cache/ala/chrome-display/`, `chrome-displays/<대상>/`, `chrome-setup-preview/`, `chrome-wait/<대상>/`, `~/.cache/chrome-did/` | **추정**. S-213, S-214, S-217의 프로필이 `~/.config` 아래에 있으면 Chrome이 `~/.cache` 아래 같은 상대 경로에 캐시를 둠(Chromium 문서 `docs/user_data_dir.md`). ala 코드에는 캐시 위치 지정이 없음 | 생성/수정 | 예 | 해당 프로필의 Chrome이 사용 | 데이터 |

#### 원복 방법과 순서

| ID | 형태 | ala 소유 판별 | 원본 근거 | 되돌리는 방법 | 순서·금지 |
|---|---|---|---|---|---|
| S-201 | 통째 | 표식 `# ala managed display autostart`(`ala/display.py:25`) | C(`ala/display.py:613-614`) | 표식을 확인하고 삭제. **이전 화면 계정의 홈도 확인** | timer(S-120~S-125)를 멈춘 **직후**. 남아 있으면 로그인할 때 S-202를 다시 쓰고 화면을 띄움. 홈 안의 파일은 해당 사용자 권한으로 처리 |
| S-202 | 일부 키 | **표식 없음**. 값이 `false`, `1`인지만 비교 가능 | D | 현재 값이 ala 값일 때만 `gsettings reset` | 사용자가 원래 같은 값을 썼는지 구분할 수 없음. S-201 제거 뒤 처리. 쓰려면 해당 계정의 사용자 bus가 필요하고, ala도 bus가 없으면 보류함(`ala/display.py:354-356`). 로그인하지 않은 계정은 값을 바꾸지 말고 '보류'로 보고한 뒤, 그 계정으로 로그인한 상태에서 다시 실행 |
| S-203 | 일부 | 목록 안의 고정 UUID(`ala/monitors.py:11`) | A | 목록에서 UUID만 제거 | 다른 확장은 보존. `gsettings reset` 금지. S-119 삭제보다 먼저. 사용자 bus가 없으면 S-202와 같이 보류하고, 이때 S-119도 남겨 둠 |
| S-204 | 통째 | **구분 불가**. 내용이 `yes`뿐이고 GNOME도 같은 파일을 만들 수 있음(추정) | 없을 때만 만들지만 만든 주체를 기록하지 않음 | 유지 권장 | 지우면 다음 로그인에 GNOME 첫 실행 화면이 뜰 수 있음(추정) |
| S-205 | 디렉터리 | 없음 | D | 유지 | 다른 프로그램이 함께 씀 |
| S-206 | 일부 | 블록 전체가 `setup-bash.sh:97-102`와 일치 | 내용은 A. 권한은 D이며 사본의 권한이 B | 일치하는 블록만 제거. 앞의 빈 줄 하나까지가 추가분 | S-207 제거 뒤. 부분 수정됐으면 중단. 사본으로 통째 복원 금지. 이후 사용자 변경이 사라짐 |
| S-207 | 일부 | 두 블록이 모두 일치하고 각 표식이 한 번씩(`setup-bash-assist.sh:71-78`) | A | 앞 블록과 뒤 빈 줄, 뒤 블록과 앞 빈 줄 제거 | S-206보다 **먼저**. 이 블록이 S-206을 감싸고 있음 |
| S-208 | 통째 | 내용이 한 줄로 정확히 일치 | C | 일치하면 삭제 | 같은 줄을 사용자가 직접 썼을 가능성은 배제 못 함 |
| S-209 | 통째 | `managed` 파일이 존재 | `init.bash` 등은 이전 파일이 있었다면 B | 디렉터리 삭제 또는 유지 | S-206 제거 뒤. **`managed`만 지우고 S-210을 남기면 다음 간편 설정이 차단됨**(`setup-bash.sh:46-49`, `ala/engine.py:229-230`) |
| S-210 | 통째 | S-209의 `managed`가 있고 `oh-my-bash.sh`가 있음 | C. 이미 있으면 설치를 거부 | S-209와 함께 삭제하거나 함께 유지 | 삭제하면 간편 설정마다 인터넷에서 다시 받음 |
| S-211 | 통째 | `.ala-release` 내용이 고정 해시와 일치 | C(`setup-bash-assist.sh:92-99`) | 위와 같음 | S-207 제거 뒤. S-209 디렉터리 안에 있음 |
| S-212 | 통째 | 내용이 한 줄로 정확히 일치 | C(`setup-bash-assist.sh:135-136`) | 일치하면 삭제 | 사용자가 수정했으면 보존 |
| S-213 | 통째 | 표식 파일 `ala display profile v1` | 해당 없음 | 기본 유지. 초기화하려면 대상별 디렉터리를 **통째로** 삭제. 캐시는 S-219에 따로 남음 | 로그인 정보가 들어 있을 수 있음. 표식만 지우면 다음 실행이 차단됨(`ala/display.py:1671-1673`). Chrome 종료 확인 뒤 |
| S-214 | 통째 | 위와 같음 | 해당 없음 | 삭제 가능. 안내 화면만 쓴 프로필 | S-117, S-118 종료 뒤 |
| S-215, S-216 | 통째 | 고정 경로 | 해당 없음 | 삭제 가능. 필수는 아님 | 서비스 종료 뒤. 실행 중 삭제하면 상태 판정이 `unknown`이 될 수 있음 |
| S-217 | 통째 | 표식 없음 | 해당 없음 | 유지 | 사용자가 직접 실행한 기록 |
| S-218 | 통째 | 이름 형식 | 이것이 근거 자료임 | 유지 | S-206의 권한 판단에 사용 |
| S-219 | 통째 | 경로만으로 추정. 표식 없음 | 해당 없음 | 짝이 되는 프로필과 같은 결정을 따름 | S-213, S-214를 통째로 삭제해도 남음. 실제 경로를 장비에서 확인한 뒤 대상에 넣음. Chrome 종료 뒤 |

### 2.3 ala 상태 디렉터리 (S-401 ~ S-519)

영역은 시스템(root), 잔존은 모두 '예'다. ala만 쓰는 경로라 소유 판별은 경로로 충분하고, 되돌릴 이전 원본은 없다.

| ID | 대상 | 만드는 곳 | 내용 | 구분 | 스냅샷 | 되돌리기 | 순서·금지 |
|---|---|---|---|---|---|---|---|
| S-401 | `/etc/ala/config.json`과 `/etc/ala/` | `ala/jobs.py:139-144`, `ala/service.py:321-327,402-404`, `ala/display_onboarding.py:469`, `ala/display_reset.py:431`, `ala/screen_swap.py:411` | 화면 계정·사이트·화면 구성 | 설정 | R | 삭제. 다시 쓸 구성이면 별도로 보관 | **마지막에 삭제**. 보류한 항목이 있으면 남김. 화면 계정 이름의 근거라 먼저 지우면 중단 뒤 재실행 때 S-2xx를 찾지 못함. 사이트가 저장돼 있으면 초기 안내 화면을 만들지 않음(`ala/display_onboarding.py:128-129`) |
| S-402 | `/var/lib/ala-runtime/targets/<대상>/state.json` | `ala/runtime.py:106-107,192-202` | 화면별 확정 구성·버전·수동 중지 | 설정 | V | 구성에 있는 화면만이 아니라 `targets/` 아래 **전체** 삭제 | S-403과 S-405보다 **먼저**. 읽을 때 S-403을 검증하고(`ala/runtime.py:118-120`), 초기화에서 제외된 화면의 기록도 남아 있음. `operation`이 유효하면(`ala/runtime.py:236-240`) 원복 중단. 저장된 수동 중지는 같은 부팅에서만, 새 로그인이 확인되기 전까지만 유효(`ala/runtime.py:266-273`). 남기면 이전 사이트가 확정값으로 살아 있어 초기 안내 생성이 실패함(`ala/display_onboarding.py:421-424`). 계정 변경도 막힘(`ala/service.py:67-71`) |
| S-403 | `/var/lib/ala-runtime/configs/<해시>.json` | `ala/runtime.py:166-174` | 구성 스냅샷 | 설정 | V | 삭제 | **S-505, S-506, S-402를 모두 치운 뒤** 삭제. 셋 다 이 파일을 검증하며 읽음(`ala/runtime.py:118-120`). S-505, S-506이 남아 있으면 기록 검증이 실패해(`ala/display_reset.py:83-86`, `ala/screen_swap.py:50-54`) 간편 설정을 포함한 이후 변경이 막힘(`ala/display_reset.py:165`, `ala/jobs.py:129-130`) |
| S-404 | `/var/lib/ala-runtime/display-onboarding.json` | `ala/display_onboarding.py:36-37,65-74` | 초기 준비 중 로그인 보호 | 설정 | V | 삭제 | S-120을 멈추고 S-504를 지운 뒤. 이 파일만 남으면 새 예약이 덮어씀(`ala/display_onboarding.py:327-328`) |
| S-405 | `/var/lib/ala-runtime/display-reset.json` | `ala/display_reset.py:40,109-121` | DID 초기화 보호와 제외된 화면 ID | 설정 | V | 삭제 | S-402를 모두 지운 **뒤**. 먼저 지우면 제외된 화면이 다시 등록된 화면으로 보임(`ala/runtime.py:372-380`). `pending`이면 중단. 남기면 제외된 ID를 다시 쓸 수 없음(`ala/service.py:64-66`) |
| S-406 | `/var/lib/ala-runtime/screen-coverage.json` | `ala/screen_coverage.py:34-35,77` | 출력별 대기 안내 사용 여부 | 설정 | V | 삭제 | S-117 종료 뒤 |
| S-501 | `/var/lib/ala/runs/<실행ID>/`의 `result.json`, `config.json`, `output.log` | `ala/jobs.py:111-112,145-160` | 설치 실행 이력 | 데이터 | V | 유지 | 원본 판별과 과거 계정 확인의 근거. 중단 여부는 파일의 `state`가 아니라 부팅 ID와 unit 상태로 판정(`ala/jobs.py:81-100`). 설정 중 재부팅된 기록은 파일에 `queued`·`running`으로 계속 남음. **게시된 RC45까지:** `result.json`이 없는 폴더가 있으면 '확인 불가'로 알리고 중단. 그대로 두면 간편 설정도 목록 조회에서 실패함(`ala/jobs.py:81-82,102-109,149-160`). **수정 포함 버전(번호 미정):** 이런 폴더는 작업이 시작되지 않은 '중단됨' 기록으로 읽혀 간편 설정을 막지 않음. 이 폴더만으로 원복을 중단하지 않음 |
| S-502 | `/var/lib/ala/backups/*.backup` | `ala/display.py:582-591` | S-113, S-116, S-119, S-201, S-204의 직전 사본 | 데이터 | V | 유지 | S-113 판단의 유일한 근거 |
| S-503 | `/var/lib/ala/updates/<실행ID>/state.json` | `ala/update.py:76,130-141` | ala 업데이트 이력 | 데이터 | V | 유지 | S-501과 같은 방식으로 판정(`ala/update.py:162-192`). 파일의 `state`만 보고 중단하지 않음 |
| S-504 | `/var/lib/ala/display-onboarding.json` | `ala/display_onboarding.py:32-33,57-62` | 초기 화면 준비의 진행 상태 | 설정 | V | 삭제 | `pending`이 로그인 전까지 계속되는 것은 정상(`ala/display_onboarding.py:261-265`). S-120을 멈춘 뒤, S-404보다 **먼저** 삭제. `pending`인 채 남고 구성이 달라지면 다음 간편 설정의 초기 안내 예약이 실패함(`ala/display_onboarding.py:318-320`) |
| S-505 | `/var/lib/ala-runtime/swaps/<작업ID>.json` | `ala/screen_swap.py:30-39,59-60` | 화면 교환 기록 | 데이터·판단 | V | S-403을 지운다면 그보다 먼저 삭제 또는 보관 위치로 이동 | 완료된 기록도 읽을 때 S-403을 검증함. 미완료 상태면 삭제 금지·원복 중단 |
| S-506 | `/var/lib/ala/display-resets/<작업ID>.json` | `ala/display_reset.py:39-54` | DID 초기화 기록과 백업 | 데이터·판단 | V | 위와 같음 | 위와 같음. 디렉터리에 다른 이름의 파일을 두면 오류(`ala/display_reset.py:100-102`). 자동 복구 중에는 `state`가 `running`이며(`ala/display_reset.py:568`) 이것도 미완료임 |
| S-507 | `/var/lib/ala/monitor-layout/profile.json` | `ala/monitor_profiles.py:29,70-75` | 확정한 모니터 배치 | 설정 | V | 삭제 | S-123을 멈춘 뒤. S-123도 남아 있으면 같은 계정으로 다시 설정했을 때 옛 배치를 자동 적용(`ala/monitor_profiles.py:225-251`). S-123을 지웠다면 수동 복원 재시도(`ala/service.py:112`)로만 적용됨. timer는 새 배치를 확정할 때만 다시 등록되고 그때 이 파일도 새로 씀(`ala/monitor_profiles.py:165-171`) |
| S-508 | 같은 디렉터리의 `current.json`, `restore-status.json`, `<작업ID>-decision.json`, `decision.lock` | `ala/monitor_change.py:52,86-97,227-229`, `ala/monitor_profiles.py:30,87-90` | 배치 시험 기록 | 데이터·판단 | V | S-507과 함께 삭제 가능 | S-403과 무관. 구성을 기록 안에 직접 담음(`ala/monitor_change.py:69`). `current.json`이 미완료면 원복 중단. 모든 변경이 이 파일로 차단됨(`ala/monitor_change.py:111-114`) |
| S-509 | `/var/lib/ala/automatic/state.json` | `ala/auto_update.py:72-73,98-103,210-222` | 자동 운영 켜짐·수용 확인 | 설정·판단 | V | 자동 운영을 끄는 기존 기능과 같은 결과로 맞춤(`ala/auto_update.py:226-235`) | S-125, S-126과 어긋나지 않게. 수용 확인은 사람이 다시 해야 함 |
| S-510 | `/var/lib/ala/frontend/state.json`, `worker.lock` | `ala/frontend.py:443-454` | 프론트 배포 관측 기록 | 데이터·판단 | V | 삭제 가능 | S-124를 멈춘 뒤 |
| S-511 | `/var/lib/ala/screen-control/runs/*.json`, `targets/<대상>.json` | `ala/screen_control.py:35-43,69-94` | 화면 새로고침 이력 | 데이터 | V | 유지 가능 | 재부팅 뒤 자동 재개 안 함(`ala/screen_control.py:121-123`) |
| S-512 | `/var/lib/ala/trust/last-verified.json`, `releases/<버전>.json` | `ala/signature.py:169-181` | 서명 검증 기록 | 프로그램 | V | 유지 | 자동 운영을 켜는 조건(`ala/auto_update.py:198-206`) |
| S-513 | `/var/lib/ala/verifier-cache/` | `ala/signature.py:106-117` | cosign 캐시 | 프로그램 | V | 유지 | 설정이 아님 |
| S-514 | `/var/lib/ala/prepare.json` | `ala/prepare.py:25,89-95` | 최초 OS 준비 완료 기록 | 데이터 | V | **유지** | 지우면 `ala prepare`가 OS 업데이트를 다시 실행할 수 있음 |
| S-515 | `/var/lib/ala/hardware-reboot-required.json` | `ala/hardware.py:20,258-264` | 드라이버 패키지 설치 뒤 재부팅 대기 | 데이터 | V | **유지** | 패키지를 유지하므로 기록도 유지 |
| S-516 | `/var/lib/rocky-setup/nvidia-reboot-required` | `setup-nvidia.sh:28-49,95-97` | NVIDIA 설치 뒤 재부팅 대기 | 데이터 | V | **유지** | 지우면 재부팅 전 재실행이 드라이버 오류로 판정됨(`setup-nvidia.sh:55-58`) |
| S-517 | `/var/lib/rocky-setup/chrome-policy-backups/*.json` | `lib/chrome_policy.py:90-93,133` | S-111의 직전 사본 | 데이터 | V | 유지 | S-111 판단 근거 |
| S-518 | 시스템 설정 옆의 숨김 사본: `/etc/dconf/profile/.user.backup.*`, `/etc/dconf/db/rocky_setup.d/.*.backup.*`와 `locks/.*.backup.*`, `/etc/systemd/logind.conf.d/.*.backup.*`, `/etc/docker/.daemon.json.backup.*`, `/usr/local/bin/.chrome-did.backup.*` | `common.sh:24-27,96` | 직전 사본 | 데이터 | R | 유지 | S-106 디렉터리를 지우려면 그 안의 사본을 먼저 옮겨야 함 |

S-519와 S-407~S-499는 비워 둔다.

### 2.4 ala 프로그램 (S-601 ~ S-609) — 유지

| ID | 대상 | 만드는 곳 | 변경 | 영역 | 잔존 | 스냅샷 | 유지 이유·금지 |
|---|---|---|---|---|---|---|---|
| S-601 | `/opt/ala/releases/<버전>/`과 전용 `.venv`, `INSTALLATION.json` | `install.sh:353-355,389-421` | 생성 | 시스템 | 예 | R | 실행에 필요. 옛 버전도 임의 삭제 금지. S-402, S-505, S-506의 기록과 S-117(`ala/screen_coverage.py:54`), S-118(`ala/setup_preview.py:21`), S-120(`ala/display_onboarding.py:209-210`), S-121(`ala/screen_swap.py:699-700`), S-122(`ala/display_reset.py:315`)의 unit이 특정 버전 경로를 가리킴. S-102~105, S-119의 소유 판별에도 필요 |
| S-602 | `/opt/ala/current` 링크 | `install.sh:426-431`, `ala/update.py:568-572` | 생성/수정 | 시스템 | 예 | R | 현재 버전 선택 |
| S-603 | `/usr/local/bin/ala` | `install.sh:371-374,424-425` | 생성/수정 | 시스템 | 예 | R | 표식 `# ala managed launcher v1`. S-116, S-124~126, S-201이 이 경로를 실행 |
| S-604 | `/opt/ala-verifier/cosign-<버전>` | `ala/signature.py:28-29,60-91` | 생성 | 시스템 | 예 | R | 서명 검증기 |
| S-605 | `/usr/local/bin/chrome-did` | `setup-base.sh:35-36` | 생성/수정 | 시스템 | 예 | R | 간편 설정이 설치하지만 자동 실행이 없는 명령. 이전 파일이 있었다면 사본은 B |
| S-606 | release 안의 `__pycache__` | 추정 | 생성 | 시스템 | 예 | R | Python이 root 실행 때 만드는 캐시 |

### 2.5 패키지·드라이버·저장소 (S-701 ~ S-716) — 유지

원복하지 않으므로 존재와 위치만 적는다. 의존 패키지와 scriptlet 결과는 `dnf history`로만 알 수 있고 ala는 목록을 남기지 않는다(예외: S-514, S-515).

| ID | 대상 | 만드는 곳 | 변경 | 영역 | 잔존 | 스냅샷 | 비고 |
|---|---|---|---|---|---|---|---|
| S-701 | 기본 패키지 10종 | `setup-base.sh:16-17`, `common.sh:42-57` | 설치 | 시스템 | 예 | R+V | 없는 것만 설치 |
| S-702 | `python3`, `python3-pip` | `install.sh:13-24,402-403` | 설치 | 시스템 | 예 | R+V | ala 설치 단계 |
| S-703 | Google Chrome RPM | `setup-base.sh:20-27` | 설치 | 시스템 | 예 | R+V | `/opt/google/chrome` |
| S-704 | Google 서명 키 | `setup-base.sh:24` | 추가 | 시스템 | 예 | R 또는 V(추정) | RPM DB에 등록 |
| S-705 | Bash·Bash 보조 패키지 (`bash` `git` `bash-completion` `curl` `tar` `xz` `procps-ng`) | `setup-bash.sh:25`, `setup-bash-assist.sh:20` | 설치 | 시스템 | 예 | R+V | |
| S-706 | SSH·방화벽 패키지 | `setup-ssh.sh:15` | 설치 | 시스템 | 예 | R+V | |
| S-707 | Docker 패키지 5종과 선행 패키지 | `setup-docker.sh:33,37` | 설치 | 시스템 | 예 | R+V | |
| S-708 | `/etc/yum.repos.d/docker-ce.repo` | `setup-docker.sh:34`, `common.sh:191-201` | 생성 | 시스템 | 예 | R | 이미 있으면 유지 |
| S-709 | `nvidia-container-toolkit`과 `/etc/yum.repos.d/nvidia-container-toolkit.repo` | `setup-nvidia-container.sh:20-25` | 설치·생성 | 시스템 | 예 | R+V | |
| S-710 | `nvidia-open`과 빌드 패키지 (`mokutil` `gcc` `make` `dkms` `kernel-headers` `kernel-devel-<커널>`) | `setup-nvidia.sh:59,77-91` | 설치 | 시스템 | 예 | R+V+B | S-722 참고 |
| S-711 | `/etc/yum.repos.d/cuda-rhel10.repo` | `setup-nvidia.sh:86-87` | 생성 | 시스템 | 예 | R | |
| S-712 | CRB 저장소 켜기, `epel-release` | `setup-nvidia.sh:75-76`, `setup-dev-tools.sh:13-15`, `common.sh:71-75` | 수정·설치 | 시스템 | 예 | R | 이전 켜짐 여부는 기록하지 않음 |
| S-713 | 선택 도구 `neovim` `btop` `tmux` | `setup-dev-tools.sh:18` | 설치 | 시스템 | 예 | R+V | |
| S-714 | 장치용 `kernel-modules`·펌웨어 등 누락 패키지 | `ala/hardware.py:204-212,255` | 설치 | 시스템 | 예 | R+V+B | 공식 baseos·appstream만 사용 |
| S-715 | OS 전체 업데이트 | `ala/prepare.py:419`, `setup-base.sh:39` | 수정 | 시스템 | 예 | R+V+B | 새 커널이 `/boot`에 생길 수 있음 |
| S-716 | Podman 제거 | `lib/podman_cleanup.py:86-88,116`, `ala/engine.py:622-629` | **삭제** | 시스템 | 예 | R+V | 사용자 승인 뒤에만 실행. 기준점은 제거된 상태 그대로 |

### 2.6 간접 결과 (S-721 ~ S-729) — 유지

ala 코드가 직접 쓰지 않고 패키지 설치나 서비스 실행의 결과로 생긴다. 모두 **추정**이다.

| ID | 대상 | 원인 | 잔존 | 스냅샷 | 비고 |
|---|---|---|---|---|---|
| S-721 | Chrome RPM이 만드는 저장소 파일, 예약 작업, `/etc/default/google-chrome` | S-703의 scriptlet | 예 | R | 버전에 따라 다를 수 있음 |
| S-722 | DKMS 모듈(`/var/lib/dkms`, `/usr/lib/modules/<커널>/`), initramfs, 커널 인자, `modprobe.d` | S-710, S-714의 scriptlet | 예 | R+V+B | 루트만 되돌리면 `/boot`와 어긋남 |
| S-723 | `docker` 그룹, `/var/lib/docker`, `/var/lib/containerd`, `docker0`와 방화벽 규칙 | S-707, S-134 | 규칙은 재생성, 나머지 예 | R+V | ala는 사용자를 그룹에 넣지 않음(`setup-docker.sh:78`). 이미지·볼륨은 사용자 데이터라 삭제 금지 |
| S-724 | DNF·RPM DB, 캐시, 로그 | 모든 설치 | 예 | R+V | |
| S-725 | 다른 dconf DB의 재컴파일 | `dconf update`는 모든 DB를 처리(`common.sh:187`) | 예 | R | 원본이 안 바뀌었으면 내용도 같음 |
| S-726 | ble.sh 캐시 (`~/.cache/blesh` 등) | S-207 | 예 | R | 지워도 다시 생김 |
| S-727 | journald 기록과 `ala-autostart` 로그 | `ala/display.py:1343-1352`, 각 unit | 예 또는 설정에 따름 | V | 재부팅 유지 확인의 증거. 삭제 금지 |
| S-728 | systemd timer 실행 시각 파일 (`Persistent=true`인 S-126) | systemd | 예 | V | 다시 켰을 때 놓친 실행으로 즉시 돌 수 있음 |
| S-729 | `/etc/passwd`, `/etc/dconf`, `/etc/firewalld` 도구가 만드는 `-`, `.old` 사본 | `usermod`, `firewall-cmd` | 예 | R | 한 단계 전만 남음 |

### 2.7 휘발 상태와 임시 파일 (S-801 ~ S-809)

| ID | 대상 | 만드는 곳 | 영역 | 잔존 | 스냅샷 | 처리 |
|---|---|---|---|---|---|---|
| S-801 | `/run/lock/ala/operation.lock` | `ala/jobs.py:53-70`, `install.sh:339-349` | 시스템 | 아니오 | - | **삭제 금지**. 원복 도구도 이 파일을 `flock`으로 잡아야 함. 지우면 다른 작업과 서로 다른 잠금을 쥐게 됨 |
| S-802 | 일회성 시스템 unit: `ala-setup-*`, `ala-prepare-*`, `ala-update`, `ala-auto-bootstrap`, `ala-runtime-apply-*`, `ala-runtime-swap-*`, `ala-display-reset-*`, `ala-monitor-layout-*`, `ala-screen-reload-*`, `ala-frontend-retry-*` | `ala/jobs.py:150,171-176`, `ala/update.py:444`, `ala/auto_update.py:253`, `ala/runtime.py:961,1002`, `ala/screen_swap.py:341`, `ala/display_reset.py:374`, `ala/monitor_change.py:207`, `ala/screen_control.py:154,168`, `ala/service.py:285-288` | 시스템 | 아니오 | - | 하나라도 실행 중이면 원복 중단. 강제 종료 금지. S-120~S-126의 상시 등록 service와 S-402의 `operation`도 같은 중단 조건. 3장 1번 참고 |
| S-803 | 사용자 서비스 실행 상태: `ala-chrome*`, `ala-screen-coverage`, `ala-setup-preview`, `did-chrome` | `ala/display.py:1551`, `ala/screen_coverage.py:112`, `ala/setup_preview.py:122`, `bin/chrome-did:53` | 사용자 | 아니오 | - | `systemctl --user stop`으로만 종료. `Restart=always`(`ala/display.py:133`)라 프로세스만 끝내면 되살아남. 창이 30초 동안 배치 요청에 응답하지 않을 때도 감시 프로세스가 스스로 종료해 Chrome을 다시 띄움(`ala/display_health.py:26,649-650,777-780`). 실패 상태가 남으면 초기 준비가 막힘(`ala/display_onboarding.py:404-405`) |
| S-804 | 사용자 systemd에 등록한 화면 환경 변수 6종 | `ala/display.py:27,1456-1461` | 사용자 | 아니오 | - | 그대로 둠. 로그아웃·재부팅으로 사라짐 |
| S-805 | 현재 GNOME 세션의 모니터 배치 | `ala/monitor_change.py:334`, `assets/gnome-extension/ala-display@example.com/extension.js:272-275` | 사용자 | 아니오 | - | 임시 적용이라 `monitors.xml`에 쓰지 않음(`docs/DISPLAY.md:154`). 재부팅 때 GNOME 자체 설정으로 돌아감(추정) |
| S-806 | 로드된 확장과 세션에 적용된 dconf 정책 | S-101~106, S-119 | 사용자 | 아니오 | - | 원복해도 현재 세션에는 남을 수 있음(추정). 기준점을 엄밀히 보려면 재로그인 필요 |
| S-807 | 정상 종료 때 지우는 임시 파일: `.rocky-config.*`, `.user.*`, `.daemon.json.*`, `.nvidia-daemon.json.*`, `.did-display.*`, `.ala-*`, `.ble.*`, `.bashrc.ala.*`, `~/.config/server-bash/.bashrc.*`, `.cosign-*`, `.ala-stage-*`, `.ala-launcher-*`, `.current-*`, `.rollback-*` | `common.sh:101-107,155-174`, `setup-docker.sh:41`, `setup-nvidia-container.sh:29`, `lib/chrome_policy.py:97-107`, `ala/system.py:114-131`, `setup-bash-assist.sh:60,116`, `setup-bash.sh:94`, `ala/signature.py:71`, `install.sh:299,390,427`, `ala/update.py:569` | 양쪽 | 중단됐을 때만 예 | R | 자동 삭제하지 않고 보고. 이름이 사용자 파일과 겹칠 수 있음 |
| S-808 | `/tmp`의 작업 디렉터리: `ala-update-*`, `ala-enrollment-*`, `ala-prepare-*`, `mktemp` 파일 | `ala/update.py:362`, `ala/signature.py:142`, `ala/prepare.py:288,319`, `common.sh:194`, `setup-nvidia.sh:66` | 시스템 | tmpfs면 아니오(추정) | - | 처리하지 않음 |

## 3. 순서 제약

코드에서 확인되는 제약만 모았다. 최종 처리 순서는 R2에서 정한다.

### 원복 뒤 설정을 다시 만드는 경로

| 경로 | 다시 쓰는 항목 | 근거 | 막는 방법 |
|---|---|---|---|
| S-120 초기 준비 timer (15초) | S-401~S-404, S-406, S-504, S-113~S-119, S-201~204 | `ala/display_onboarding.py:462-482`, `ala/display.py:707-744` | timer 해제, S-504 정리 |
| S-121 교환 복구 (부팅·15초) | S-401, S-402, S-201 | `ala/screen_swap.py:388-412` | 미완료 기록이 없음을 확인한 뒤 해제 |
| S-122 초기화 복구 (부팅·15초) | S-401, S-402, S-405, S-116, S-201 | `ala/display_reset.py:109-121,397-450` | 위와 같음 |
| S-123 배치 복원 (15초) | S-508, S-805 | `ala/monitor_profiles.py:210-259` | timer 해제, S-507 정리 |
| S-125 야간 작업 (03시) | S-402, S-403, S-201 | `ala/auto_update.py:355-366`, `ala/runtime.py:835-841` | timer 해제 |
| S-126 ala 업데이트 (6시간) | S-601~603, S-402, S-403 | `ala/auto_update.py:332-352,367-376`, `ala/update.py:514-517` | timer 해제 |
| S-201 로그인 자동 시작 | S-202, S-803, S-804 | `ala/display.py:1450-1496` | 파일 삭제 |

### 앞뒤가 정해진 묶음

1. S-801 잠금을 기다리지 않고 잡고, 바로 아래를 확인한다. 하나라도 해당하거나 조회에 실패하면 **바꾸지 않고 끝낸다**.
   - S-120~S-126의 service나 S-802의 일회성 unit이 실행 중이다. `Type=oneshot`은 실행 중에 `activating`으로 보이므로 `active`만 확인하면 안 된다.
   - S-402 `targets/` 전체에서 유효한 `operation`이 있다(`ala/runtime.py:236-240`). `operation`은 전환을 예약한 뒤에만 생기므로 service 상태도 함께 봐야 한다.
   - S-501, S-503의 작업이 실제로 진행 중이다. 파일이 `queued`·`running`이고, **부팅 ID가 지금과 같고, unit이 실행 중이거나 상태를 알 수 없을 때만** 해당한다(`ala/jobs.py:81-100`, `ala/update.py:162-192`). 파일 값만 보면 설정 중 재부팅된 장비에서 원복이 영구히 거부된다.
   - S-505, S-506, S-508에 미완료 기록이 있거나 S-405가 `pending`이다. 이쪽은 재부팅된 뒤에도 미완료면 중단한다.
2. S-120~S-126의 timer를 해제하고 service 상태를 **다시 한 번** 확인한다. 1번 확인과 timer 해제 사이에 새로 시작됐을 수 있다. 실행 중이면 기다리지 않고 잠금을 놓고 끝낸다. 이때 바뀐 것은 timer 해제뿐이므로 그 사실을 알리고 다시 실행하게 한다.
3. S-201을 지운 뒤 S-117 → S-118 → S-116 순서로 사용자 서비스를 멈춘다.
4. S-203 → S-119, S-101 → S-106, S-207 → S-206 → S-209 순서를 지킨다.
5. 상태 기록은 세 묶음이며 묶음 안의 순서를 지킨다.
   - 화면 구성: S-505·S-506 → S-402 → S-403, S-405. S-403을 먼저 지우고 멈추면 재실행 때 1번 확인부터 실패한다. S-405도 S-402보다 먼저 지우지 않는다.
   - 초기 준비: S-504 → S-404. S-406은 S-117을 멈춘 뒤 지운다.
   - 모니터 배치: S-123 해제 → S-507, S-508. S-403과는 무관하다.
6. S-401은 마지막이다. S-202, S-203을 포함해 보류한 항목이 하나라도 있으면 S-401도 남기고 '완료 아님'으로 끝낸다. 지우면 재실행 때 화면 계정을 찾을 수 없다.

잠금을 쥔 채 service 종료를 기다리면 서로 기다리는 상태가 된다. 야간 작업은 화면을 시작·중지할 때 같은 잠금을 기다리고(`ala/runtime.py:789`), service에 시간 제한도 없다(`ala/auto_update.py:37`).

S-504의 `pending`은 1번의 중단 조건이 아니다. 간편 설정 뒤 로그인하지 않은 장비에서는 정상 상태이며, worker가 잠금을 기다리지 않고 물러난다(`ala/display_onboarding.py:545-552`, `ala/jobs.py:54-65`).

### 현재 상태별 차이

- **간편 설정 전**: S-1xx, S-2xx, S-4xx가 없을 수 있다. 없는 항목은 오류가 아니라 '이미 원복됨'이다.
- **부분 실행**: 단계는 기본 → 업데이트 → 장치 → 셸 → SSH → 화면·Chrome → Docker → GPU → 도구 순서로 진행된다(`ala/engine.py:609-619`). 앞 단계 항목만 있을 수 있다.
- **완료**: 위 항목이 모두 있을 수 있다. 추가 화면·모니터 배치·자동 운영 항목은 해당 기능을 썼을 때만 있다.
- 어느 경우든 표식이 없는 항목(S-109, S-110, S-114, S-115, S-202, S-204)은 ala가 만들었는지 현재 상태만으로 확정할 수 없다.

## 4. 원복 여부를 정해야 하는 항목

| ID | 왜 어려운가 | 조사자 의견 |
|---|---|---|
| S-109 절전 mask | 이전 mask 여부를 알 수 없음 | 원복 포함. 검증 대상인 절전 방지의 핵심이고 간편 설정이 다시 만듦 |
| S-110 업데이트 mask | 해제한 사이 OS 업데이트가 예약되면 간편 설정이 막히고 패키지 기준점도 바뀜 | 제외. S-104, S-105는 원복해도 이 mask가 남아 있으면 PackageKit이 실행되지 않음(추정) |
| S-114, S-115 그래픽 부팅 | 이전 값이 없고, 끄면 화면 검증을 할 수 없음 | 제외 |
| S-202 작업공간 수 | 사용자가 원래 같은 값을 썼을 수 있음 | 포함. 현재 값이 ala 값과 같을 때만 기본값으로 |
| S-204 첫 실행 완료 표시 | GNOME이 만든 파일과 구분할 수 없음 | 제외 |
| S-107 옮긴 옛 정책 | 관리자 정책이 섞였을 수 있음 | 보고만 |
| S-112, S-205 디렉터리 | 다른 프로그램이 함께 씀 | 제외 |
| S-127, S-128 Docker 설정 | Docker·NVIDIA 유지 방침과 묶이고 재시작이 필요함 | 제외 |
| S-129~S-132 시간·SSH·방화벽 | 이전 값이 없고 원격 접속을 잃을 수 있음 | 제외 |
| S-135 로그인 셸 | 이전 셸을 기록하지 않음 | 제외. 바뀐 흔적만 보고 |
| S-210, S-211 내려받은 Bash 도구 | 설정이 아니라 프로그램에 가깝고 다시 받으려면 인터넷이 필요함 | S-209와 함께 유지하고 S-206, S-207, S-212만 원복. S-209를 지운다면 S-210도 함께 삭제 |
| S-213 Chrome 프로필 | 로그인 정보가 있을 수 있음. 남기면 이전 로그인 상태로 시작 | 기본 유지. 삭제는 별도 선택이며 S-219 캐시도 함께 판단 |
| S-505, S-506 작업 기록 | 이력이지만 읽을 때 S-403을 검증하므로 S-403을 지우면 남길 수 없음 | 완료된 기록만 보관 위치로 옮김 |
| S-508 배치 시험 기록 | 이력. S-403과는 무관해 남겨도 이후 변경을 막지 않음(완료 상태일 때) | S-507과 함께 원복. 완료된 기록만 보관 위치로 옮김 |
| S-509 자동 운영 | 켜려면 사람의 수용 확인이 다시 필요함 | 꺼진 상태로 맞춤 |
| S-510 프론트 기록 | 이력이면서 배포 재시도 판단에도 쓰임 | S-124를 원복한다면 함께 삭제 |

## 5. 범위 밖

- 문서가 사용자에게 직접 하라고 안내한 설정(예: sudo 규칙, `docs/INSTALL.md:106-124`)은 ala가 쓰지 않는다. 원복 도구도 다루지 않는다.
- 개발 저장소에서만 쓰는 `scripts/build-release.py`, `scripts/check-public.py`, `scripts/install-git-hooks.sh`는 장비 상태를 만들지 않는다.
- NetworkManager 연결, SELinux 정책, sshd 설정 파일, 사용자 계정 생성은 쓰기 지점이 없었다.

## 부록 A. 검색 패턴

| 목적 | 패턴 | 대상 |
|---|---|---|
| Python 파일 쓰기 | `write_text`, `write_bytes`, `open(` 쓰기 모드, `os.open(`, `os.replace`, `os.rename`, `symlink`, `os.link`, `.mkdir(`, `makedirs`, `mkdtemp`, `mkstemp`, `NamedTemporary`, `TemporaryDirectory`, `shutil.`, `unlink`, `rmtree`, `rmdir`, `chmod`, `chown`, `.touch(`, `flock` | `ala/*.py`, `entry.py`, `lib/*.py` |
| 공용 쓰기 함수 | `atomic_json`, `atomic_write`, `_write(`, `_write_managed`, `_backup_file`, `.save(` | `ala/*.py` |
| 상태를 바꾸는 명령 | `systemctl`, `systemd-run`, `gsettings`, `dconf`, `gdbus`, `usermod`, `timedatectl`, `firewall-cmd`, `nmcli`, `dnf`, `rpm`, `docker`, `podman`, `loginctl`, `grubby`, `runuser`, `curl` | `ala/*.py` |
| 외부 프로세스 실행 | `subprocess.`, `Popen`, `.execute`, `host.run(`, `posix_spawn` | `ala/*.py` |
| 고정 경로 역검사 | `/etc`, `/var`, `/usr`, `/opt`, `/run`, `/home`, `/boot`로 시작하는 문자열 | `ala/*.py`, 셸 스크립트, `install.sh` |
| 과거 버전 | git 이력의 추가·삭제 줄에서 같은 경로와 `ala-*`, `did-*`, `rocky-*` unit 이름 | `ala`, `scripts`, `install.sh`, `assets` |

셸 스크립트, `install.sh`, `bin/chrome-did`, `lib/*.py`는 전문을 읽었다. `ala/`는 쓰기 지점이 나온 모듈의 해당 함수와 호출 경로를 읽었다.
과거 이력에서 찾은 경로와 unit 이름은 모두 현재 코드에도 있었다. 저장소 이력 이전의 배포본은 확인하지 못했다.

## 부록 B. 모듈별 확인 결과

### 셸·설치 스크립트

| 파일 | 결과 |
|---|---|
| `install.sh` | S-601~603, S-702, S-801, S-807 |
| `common.sh` | S-101, S-106, S-107, S-518, S-807과 공용 함수 |
| `setup.sh` | 직접 쓰지 않음. 아래 스크립트를 순서대로 실행 |
| `setup-base.sh` | S-111, S-112, S-129, S-130, S-605, S-701, S-703, S-704, S-715 |
| `setup-display.sh` | S-102, S-103, S-108, S-109 |
| `setup-update-policy.sh` | S-104, S-105, S-110 |
| `setup-bash.sh` | S-135, S-206, S-208~210, S-705, S-807 |
| `setup-bash-assist.sh` | S-207, S-211, S-212, S-218, S-705 |
| `setup-ssh.sh` | S-131~133, S-706 |
| `setup-docker.sh` | S-127, S-134, S-707, S-708 |
| `setup-nvidia-container.sh` | S-128, S-709 |
| `setup-nvidia.sh` | S-516, S-710~712 |
| `setup-dev-tools.sh` | S-712, S-713 |
| `verify.sh` | 상태 없음. 읽기 전용 검사 |
| `bin/chrome-did` | S-217, S-219, S-803 |
| `lib/chrome_policy.py` | S-111, S-112, S-517 |
| `lib/podman_cleanup.py` | S-716 |
| `lib/nvidia_gpu.py` | 상태 없음. 장치 감지 |

### `ala/` 모듈

| 모듈 | 결과 |
|---|---|
| `engine` | 직접 쓰지 않음. 셸 스크립트·장치·화면 단계를 실행 |
| `prepare` | S-514, S-715, S-808 |
| `jobs` | S-401, S-501, S-801, S-802 |
| `runtime` | S-402, S-403, S-802. S-201 동기화를 호출 |
| `service` | S-401, S-802. S-119와 S-402 쓰기를 호출 |
| `frontend` | S-216, S-510 |
| `update` | S-503, S-602, S-802, S-808 |
| `auto_update` | S-124~126, S-509, S-802 |
| `signature` | S-512, S-513, S-604, S-808 |
| `hardware` | S-515, S-714 |
| `system` | 공용 쓰기 함수. S-205, S-807 |
| `display` | S-113~116, S-119, S-201~204, S-213, S-214, S-219, S-502, S-803, S-804 |
| `display_health` | S-215 |
| `display_onboarding` | S-120, S-401, S-402, S-404, S-504 |
| `display_reset` | S-116, S-122, S-401, S-402, S-405, S-506, S-802 |
| `monitor_change` | S-508, S-802, S-805 |
| `monitor_profiles` | S-123, S-507, S-508 |
| `screen_control` | S-511, S-802 |
| `screen_coverage` | S-117, S-406, S-803 |
| `screen_swap` | S-121, S-401, S-402, S-505, S-802 |
| `setup_preview` | S-118, S-803 |
| `monitors` | 파일 쓰기 없음. 확장에 요청해 S-805를 바꿈 |
| `cdp` | 파일 쓰기 없음. Chrome 실행과 파이프 통신 |
| `podman` | 상태 없음. 제거 계획 조회. 실제 제거는 `engine`이 실행 |
| `network` | 상태 없음. 조회만 |
| `display_journal` | 상태 없음. 로그 조회 |
| `chrome_process` | 상태 없음. 프로세스 인자 해석 |
| `monitor_layout` | 상태 없음. 배치 계산과 입력 파일 읽기 |
| `monitor_draft`, `screen_map`, `screens` | 상태 없음. 계산·조회 |
| `config`, `model`, `progress`, `substeps`, `console` | 상태 없음. 자료형·표시 |
| `cli` | 직접 쓰지 않음. 요청 전달과 내부 명령 실행 |
| `tui`, `simple_tui`, `quick_tui`, `guided`, `automatic_tui`, `chrome_tui`, `screens_tui`, `monitor_tui`, `update_tui` | 직접 쓰지 않음. `service`에 요청 |
| `terminal`, `terminal_monitors`, `terminal_screens` | 직접 쓰지 않음. 터미널 표시·입력 |
| `__init__`, `__main__`, `entry.py` | 상태 없음 |

### GNOME 확장

`assets/gnome-extension/ala-display@example.com/`은 S-119로 설치된다. 파일과 GSettings를 쓰지 않고 S-805와 창 배치만 바꾼다.
