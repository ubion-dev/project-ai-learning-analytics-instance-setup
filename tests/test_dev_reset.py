"""원복 도구의 모의 테스트. 임시 디렉터리와 합성 데이터만 쓰고 실제 명령을 실행하지 않는다."""
from contextlib import contextmanager
from copy import deepcopy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
from types import SimpleNamespace

import pytest

from ala import (__version__, auto_update, display, display_onboarding, display_reset, jobs, monitor_change,
                 monitor_profiles, screen_coverage, screen_swap, setup_preview)
from ala.config import Config
from ala.monitor_layout import build_plan, read_settings
from ala.monitors import UUID
from ala.runtime import RuntimeStore
from ala.system import Command, Paths, atomic_json
from test_monitor_layout import current_state

ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


tool = load('ala_dev_reset', ROOT / 'scripts/dev/ala_dev_reset.py')
# 태그의 코드와 조합해 실행하면 그 버전으로, 아직 지원하지 않는 개발 중 코드면 마지막 지원 버전으로 시험한다.
VERSION = __version__ if __version__ in tool.SUPPORTED_VERSIONS else tool.SUPPORTED_VERSIONS[-1]
OLD = '0.1.0rc1'
BOOT = 'synthetic-boot'
PREVIOUS = '/home/' + 'previous'  # 이전 화면 계정의 홈
OTHER = display.unit_name('other')
SCRIPTS = ROOT / 'scripts/rocky-linux'
BASHRC = b'# mine\nalias ll="ls -l"\n'
GDM = '# site\n[daemon]\nWaylandEnable=true\n\n[security]\n'
WORKSPACE = {'/org/gnome/mutter/dynamic-workspaces': ('false', 'true'),
             '/org/gnome/desktop/wm/preferences/num-workspaces': ('1', '4')}


class Crash(RuntimeError):
    pass


class Machine:
    """systemd·GNOME·조회 명령의 모의 실행기."""
    MUTATING = {'stop', 'reset-failed', 'disable', 'daemon-reload', 'unmask', 'set', 'reset', 'update'}

    def __init__(self, paths, people):
        self.paths, self.people = paths, people
        self.uids = {name: 5000 + i for i, name in enumerate(people)}
        self.online = set(people)
        self.system = {}   # 이름: ActiveState
        self.user = {name: {} for name in people}
        self.loaded = set()  # daemon-reload 전까지 systemd가 기억하는 unit
        self.extra = ''    # list-units에 더할 줄
        self.extensions = {name: [] for name in people}
        self.dconf = {name: {} for name in people}
        self.system_dconf = {}
        self.calls, self.changes = [], []
        self.fail, self.hook = None, None
        self.packages = 'bash-0:5.2-1.x86_64\n'
        self.locked = None
        self.dconf_mode = 0o666

    def run(self, argv, *, timeout=10, env=None):
        argv = list(argv)
        assert all(isinstance(a, str) for a in argv)
        self.calls.append(argv)
        account = None
        if argv[0] == 'runuser':
            account, argv = argv[2], argv[argv.index('-i') + 1:]
            while '=' in argv[0]:
                argv = argv[1:]
        verb = next((a for a in argv[1:] if not a.startswith('--')), '')
        if argv[0] in ('systemctl', 'gsettings', 'dconf') and verb in self.MUTATING:
            assert self.locked is None or self.locked(), '잠금 밖의 변경'
            self.changes.append((account, *argv))
        if self.hook:
            self.hook(account, argv)
        if self.fail and self.fail(account, argv):
            return Command(1, '', 'synthetic failure')
        return getattr(self, '_' + argv[0].replace('-', '_'))(account, argv, verb)

    def _getent(self, account, argv, verb):
        name = argv[2]
        if name == 'root':
            return Command(0, 'root:x:0:0:root:/root:/bin/bash\n')
        if name not in self.people:
            return Command(2)
        return Command(0, f'{name}:x:{self.uids[name]}:{self.uids[name]}::/home/{name}:/bin/bash\n')

    def _fragment(self, account, name):
        return ('/etc/systemd/user/' if account else '/etc/systemd/system/') + name

    def _systemctl(self, account, argv, verb):
        args = [a for a in argv[1:] if not a.startswith('--')]
        if account and account not in self.online:
            return Command(1, '', 'no bus')
        states = self.user[account] if account else self.system
        if verb == 'show':
            if len(args) == 1:
                return Command(0, 'Version=257\n')
            name = args[1]
            if name.startswith('user@'):
                uid = int(name[5:-8])
                active = any(self.uids[p] == uid and p in self.online for p in self.people)
                return Command(0, f'LoadState=loaded\nActiveState={"active" if active else "inactive"}\n')
            path = self._fragment(account, name)
            known = self.paths.at(path).is_file() or (account, name) in self.loaded or name in states and not name.endswith('.timer')
            state = states.get(name, 'inactive')
            return Command(0, f'LoadState={"loaded" if known else "not-found"}\nActiveState={state}\n'
                              f'Result={"exit-code" if state == "failed" else "success"}\nFragmentPath={path if known else ""}\n')
        if verb == 'list-units':
            return Command(0, ''.join(f'{n} loaded {s} {s} text\n' for n, s in states.items() if n.endswith('.service'))
                           + ('' if account else self.extra))
        if verb == 'disable':
            name = args[1]
            parent = 'timers' if name.endswith('.timer') else 'graphical'
            self.paths.at(f'/etc/systemd/system/{parent}.target.wants/{name}').unlink(missing_ok=True)
            if '--now' in argv:
                assert name.endswith('.timer'), '잠금 안에서 service 종료를 기다림'
                states[name] = 'inactive'
        elif verb == 'stop':
            assert account, '시스템 service를 중지함'
            states[args[1]] = 'inactive'
        elif verb == 'reset-failed':
            states[args[1]] = 'inactive'
        elif verb == 'daemon-reload':
            self.loaded = {(a, n) for a, n in self.loaded if a != account}
            for name in [n for n in states if not self.paths.at(self._fragment(account, n)).exists()]:
                if states[name] in ('inactive', 'failed'):
                    del states[name]
        elif verb == 'unmask':
            self.paths.at('/etc/systemd/system/' + args[1]).unlink()
        else:
            raise AssertionError(argv)
        return Command(0)

    def _gsettings(self, account, argv, verb):
        if verb == 'get':
            assert argv[2:] == ['org.gnome.shell', 'enabled-extensions']
            values = self.extensions[account]
            return Command(0, (repr(values) if values else '@as []') + '\n')
        assert account in self.online, '사용자 bus 없이 GNOME 설정을 바꿈'
        if verb == 'writable':
            return Command(0, 'true\n')
        if verb == 'set':
            assert argv[2:4] == ['org.gnome.shell', 'enabled-extensions']
            self.extensions[account] = json.loads(argv[4].replace("'", '"'))
        else:
            self.dconf[account].pop('/' + argv[2].replace('.', '/') + '/' + argv[3], None)
        return Command(0)

    def _dconf(self, account, argv, verb):
        if verb == 'update':
            # 실제 명령처럼 모든 DB를 새 파일로 바꾼다. 권한은 0666에 현재 umask를 적용한 값이다.
            for source in self.paths.at('/etc/dconf/db').glob('*.d'):
                target = source.with_suffix('')
                target.unlink(missing_ok=True)
                os.close(os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, self.dconf_mode))
                target.write_bytes(b'compiled')
            database = self.paths.at(tool.POLICY_DB)
            latest = max(self.paths.at(p).stat().st_mtime_ns for p in (tool.POLICY, tool.POLICY + '/locks'))
            os.utime(database, ns=(latest + 1, latest + 1))
            return Command(0)
        value = self.system_dconf.get(argv[-1], '')
        if '-d' not in argv:
            value = self.dconf[account].get(argv[-1], value)
        return Command(0, value and value + '\n')

    def _rpm(self, *_): return Command(0, self.packages)
    def _uname(self, *_): return Command(0, '6.12-synthetic\n')
    def _sshd(self, *_): return Command(0, 'port 22\npermitrootlogin no\n')
    def _firewall_cmd(self, *_): return Command(0, 'public (default, active)\n  interfaces: eth0\n  services: ssh\n')


def write(paths, name, content, mode=0o644):
    path = paths.at(name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content if isinstance(content, bytes) else content.encode())
    path.chmod(mode)
    return path


def template(script, label):
    return tool.heredoc((SCRIPTS / script).read_bytes(), label)


def bashrc(original=BASHRC):
    """setup-bash.sh와 setup-bash-assist.sh가 만드는 내용."""
    hook = original + template('setup-bash.sh', 'HOOK')
    return (template('setup-bash-assist.sh', 'BLE_LOAD') + b'\n' + hook + b'\n'
            + template('setup-bash-assist.sh', 'BLE_ATTACH'))


def snapshot(root, skip=()):
    result = {}
    for path in sorted(root.rglob('*')):
        name = '/' + str(path.relative_to(root))
        if any(name == s or name.startswith(s + '/') for s in skip):
            continue
        info = path.lstat()
        result[name] = (stat.S_IMODE(info.st_mode), os.readlink(path) if path.is_symlink()
                        else path.read_bytes() if path.is_file() else 'directory')
    return result


@pytest.fixture(autouse=True)
def accounts_share_this_uid(monkeypatch):
    """합성 계정의 파일도 테스트 실행자의 소유다. uid 번호는 모의 systemd에서만 쓴다."""
    original = tool.Home.__init__

    def init(self, root, account):
        original(self, root, account)
        self.files.owner = os.getuid()
    monkeypatch.setattr(tool.Home, '__init__', init)


@pytest.fixture
def bare(tmp_path, monkeypatch):
    """ala는 설치됐지만 간편 설정을 한 적이 없는 장비."""
    monkeypatch.setattr('ala.__version__', VERSION)
    paths = Paths(tmp_path / 'root')
    write(paths, '/proc/sys/kernel/random/boot_id', BOOT)
    for version in (OLD, VERSION):
        base = f'/opt/ala/releases/{version}'
        for script in ('setup-display.sh', 'setup-update-policy.sh', 'setup-bash.sh', 'setup-bash-assist.sh'):
            content = (SCRIPTS / script).read_bytes()
            if version == OLD:
                content = content.replace(b'IdleAction=ignore', b'IdleAction=lock')
            write(paths, f'{base}/scripts/rocky-linux/{script}', content)
        for name in ('metadata.json', 'extension.js'):
            content = (ROOT / 'assets/gnome-extension' / UUID / name).read_bytes()
            write(paths, f'{base}/assets/gnome-extension/{UUID}/{name}',
                  content + b'\n' if version == OLD else content)
        write(paths, base + '/VERSION', version)
        write(paths, base + '/entry.py', '# synthetic\n')
        write(paths, base + '/.venv/bin/python', '# synthetic\n')
        write(paths, base + '/COMPATIBILITY.json', json.dumps({
            'schema_version': 1, 'runtime_protocol': 1, 'config_schemas': [1, 2],
            'setup_preview_protocol': 1, 'screen_coverage_protocol': 1}))
    paths.at('/opt/ala/current').symlink_to(paths.at('/opt/ala/releases/' + VERSION))
    write(paths, tool.PROFILE, 'user-db:user\nsystem-db:site\n')
    write(paths, tool.GDM, GDM)
    write(paths, '/etc/docker/daemon.json', '{"log-driver": "local"}\n')
    for home in ('/root', '/home/user', PREVIOUS):
        write(paths, home + '/.bash_profile', '# distribution default\n')
    for directory in ('/var/lib', '/etc/systemd/system', '/etc/systemd/user', '/etc/systemd/logind.conf.d',
                      '/etc/opt/chrome/policies/managed', '/usr/share/gnome-shell/extensions', '/etc/dconf/db', '/etc/ala'):
        paths.at(directory).mkdir(parents=True, exist_ok=True)
    write(paths, '/etc/systemd/user/site.service', '# not ala\n')
    write(paths, '/etc/opt/chrome/policies/managed/site.json', '{"HomepageLocation": "https://example.com"}')
    machine = Machine(paths, ['previous', 'user'])
    for uid in machine.uids.values():
        write(paths, f'/run/user/{uid}/bus', '')
    machine.extensions['user'] = ['site@example.com']
    return paths, machine


def run_record(paths, stamp, user, state='completed', **values):
    base = f'/var/lib/ala/runs/20260101T00000{stamp}Z-0000000{stamp}'
    name = base.rsplit('/', 1)[1]
    write(paths, base + '/config.json', json.dumps(Config(user=user).to_dict()), 0o600)
    write(paths, base + '/result.json', json.dumps({
        'run_id': name, 'state': state, 'boot_id': BOOT, 'unit': f'ala-setup-{name}.service',
        'started_at': '2026-01-01T00:00:00+00:00', **values}), 0o600)


@pytest.fixture
def device(bare):
    """허용 목록의 모든 항목이 있는 장비."""
    paths, machine = bare
    release = paths.at('/opt/ala/releases/' + VERSION).resolve()
    config = Config(schema_version=2, user='user', screens=(
        {'id': 'default', 'url': 'https://example.com/site', 'output': 'DP-1'}, {'id': 'other', 'output': 'DP-2'}))
    atomic_json(paths.config, config.to_dict(), 0o644)
    run_record(paths, 1, 'previous')
    run_record(paths, 2, 'user')
    # S-402, S-403
    store = RuntimeStore(paths, machine)
    states = {t: store.bootstrap(t, release, config) for t in ('default', 'other')}
    selection = states['default']['committed']
    # S-505
    operation = 'a' * 32
    screen_swap.Store(paths, machine).save({
        'schema_version': 1, 'operation_id': operation, 'state': 'completed', 'phase': 'completed', 'decision': 'commit',
        'boot_id': BOOT, 'targets': ['default', 'other'], 'unit': f'ala-runtime-swap-{operation}.service',
        'participants': {t: {k: selection for k in ('before', 'after', 'desired_before', 'desired_after')}
                         for t in ('default', 'other')}})
    # S-506, S-405
    jobs.protected_directory(paths.at('/var/lib/ala'))
    backup = {'config': config.to_dict(), 'states': states, 'running': {t: False for t in states}}
    resets = display_reset.Store(paths, machine)
    operation = 'b' * 32
    reset = {'schema_version': 1, 'operation_id': operation, 'state': 'completed', 'decision': 'commit', 'created_ns': 1,
             'boot_id': BOOT, 'unit': f'ala-display-reset-{operation}.service', 'backup': backup,
             'backup_sha256': display_reset._hash(backup), 'candidate': config.to_dict(), 'targets': ['default', 'other'],
             'after': {}, 'stop_requests': [], 'lifecycle_started': False}
    resets.save(reset)
    resets.publish(resets.load(operation), terminal=True)
    # S-504, S-404
    onboarding = {'schema_version': 1, 'state': 'pending', 'request_id': 'r', 'release': str(release),
                  'expected_config': config.to_dict()}
    display_onboarding._save(paths, onboarding)
    display_onboarding._fence(paths, onboarding, pending=True)
    # S-507, S-508
    settings = read_settings(current_state(2))
    request = deepcopy(settings['edit_template'])
    plan = build_plan(settings, request)
    backup = {'config': config.to_dict(), 'settings': settings, 'profile': None}
    operation = 'c' * 32
    layout = monitor_change.Store(paths, machine)
    layout.save({'schema_version': 1, 'operation_id': operation, 'state': 'confirmed', 'persistent': True, 'boot_id': BOOT,
                 'session': 's', 'release': str(release), 'unit': f'ala-monitor-layout-{operation}.service', 'backup': backup,
                 'backup_sha256': monitor_change._digest(backup), 'request': request, 'plan': plan,
                 'deadline_monotonic': None})
    atomic_json(layout.decision_path(operation), {'operation_id': operation, 'decision': 'confirm'})
    write(paths, '/var/lib/ala/monitor-layout/decision.lock', '', 0o600)
    profiles = monitor_profiles.Profiles(paths, machine)
    # 모의 실행기는 enable을 모르므로 등록 함수가 부르는 명령만 무시한다.
    class Registrar:
        def run(self, argv, **_): return Command(0)
    quiet = Registrar()
    profiles.write(monitor_profiles.candidate(settings, plan, 'user'))
    profiles.note('key', 'applied', '')
    monitor_profiles.register(monitor_profiles.Profiles(paths, quiet))
    # S-120~S-126
    display_onboarding._schedule(paths, quiet, release)
    screen_swap.register_recovery(release=release, paths=paths, host=quiet)
    display_reset._register(display_reset.Store(paths, quiet), release)
    auto_update.register_units(paths=paths, host=quiet)
    for base, _, boot in tool.Reset(paths, machine).system_units.values():
        for name in (base + '.timer', *([base + '.service'] if boot else [])):
            parent = 'timers' if name.endswith('.timer') else 'graphical'
            link = paths.at(f'/etc/systemd/system/{parent}.target.wants/{name}')
            link.parent.mkdir(exist_ok=True)
            link.symlink_to('/etc/systemd/system/' + name)
        machine.system.update({base + '.timer': 'active', base + '.service': 'inactive'})
    # S-509, S-510, S-406, S-116~S-119
    atomic_json(paths.at(tool.AUTOMATIC), {'schema_version': 1, 'enabled': True, 'accepted': True, 'failures': 0,
                                           'next_attempt_at': 0, 'last_result': None})
    write(paths, '/var/lib/ala/frontend/state.json', '{}', 0o600)
    write(paths, '/var/lib/ala/frontend/worker.lock', '', 0o600)
    assert screen_coverage.prepare(config, release, paths, machine)
    write(paths, '/etc/systemd/user/ala-setup-preview.service', setup_preview.unit_text(release))
    for target in ('default', 'other'):
        write(paths, '/etc/systemd/user/' + display.unit_name(target), display.unit_text(target))
    machine.user['user'] = {'ala-chrome.service': 'active', OTHER: 'failed',
                            'ala-screen-coverage.service': 'active', 'ala-setup-preview.service': 'inactive',
                            'site.service': 'active'}
    machine.loaded = {('user', n) for n in machine.user['user'] if n != 'site.service'} | {(None, n) for n in machine.system}
    for name in ('metadata.json', 'extension.js'):
        # ala만 갱신하고 간편 설정을 다시 하지 않으면 이전 버전의 확장이 남는다.
        write(paths, f'/usr/share/gnome-shell/extensions/{UUID}/{name}',
              paths.at(f'/opt/ala/releases/{OLD}/assets/gnome-extension/{UUID}/{name}').read_bytes())
    # S-101~S-113. S-108은 이전 버전의 원문이다.
    for number, path, script, label in tool.WHOLE_FILES:
        content = template(script, label)
        write(paths, path, content.replace(b'ignore', b'lock') if number == 'S-108' else content)
    write(paths, tool.PROFILE, 'user-db:user\nsystem-db:rocky_setup\nsystem-db:site\n')
    write(paths, tool.POLICY_DB, b'compiled')
    for name in tool.SLEEP_TARGETS:
        paths.at('/etc/systemd/system/' + name).symlink_to('/dev/null')
    paths.at('/etc/systemd/system/packagekit.service').symlink_to('/dev/null')
    write(paths, tool.CHROME_POLICY, json.dumps(dict.fromkeys(tool.CHROME_KEYS, False)))
    write(paths, tool.GDM, display.gdm_candidate(GDM, config))
    # S-201~S-212
    for name in ('user', 'previous'):
        write(paths, f'/home/{name}/{tool.DESKTOP}', display.desktop_text())
        write(paths, f'/home/{name}/.bashrc', bashrc(), 0o600)
        write(paths, f'/home/{name}/.config/blesh/init.sh', tool.USER_LINES[1][2])
        machine.extensions[name] = ['site@example.com', UUID]
        machine.dconf[name] = {path: ours for path, (ours, _) in WORKSPACE.items()}
    write(paths, '/home/user/.bash_profile', tool.USER_LINES[0][2])
    write(paths, '/root/.bashrc', BASHRC + template('setup-bash.sh', 'HOOK'), 0o600)
    # 제외 목록
    write(paths, '/home/user/.config/ala/chrome-display/Default/Cookies', 'login')
    write(paths, '/home/user/.config/server-bash/managed', '')
    write(paths, '/var/lib/ala/prepare.json', '{}', 0o600)
    write(paths, '/var/lib/ala/trust/last-verified.json', '{}', 0o600)
    return paths, machine


class Session:
    def __init__(self, paths, machine):
        self.paths, self.machine, self.lines, self.sleeps = paths, machine, [], []

    def tool(self, **options):
        self.lines = []
        return tool.Reset(self.paths, self.machine, out=lambda text='': self.lines.append(text),
                          sleep=self.sleeps.append, **options)

    @property
    def text(self):
        return '\n'.join(self.lines)

    def plan(self, **options):
        code = self.tool(**options).run('plan')
        found = re.search(r'계획 ID: ([0-9a-f]{16})', self.text)
        return code, found and found[1]

    def apply(self, confirm=None, **options):
        if confirm is None:
            code, confirm = self.plan(**options)
            assert code == 0, self.text
        return self.tool(**options).run('apply', confirm or 'none')

    def states(self):
        value = self.tool()
        value.run('verify')
        return value.states


@pytest.fixture
def full(device):
    return Session(*device)


@pytest.fixture
def clean(bare):
    return Session(*bare)


# --- 범위와 배포 ----------------------------------------------------------------

def test_allow_list_matches_the_approved_decision():
    text = (ROOT / 'docs/adr/0003-device-settings-reset.md').read_text()
    section = text.split('## 허용 목록')[1].split('## 제외 목록')[0]
    numbers = set()
    for row in section.splitlines():
        if row.startswith('| S-'):
            cell = row.split('|')[1]
            for first, last in re.findall(r'S-(\d+)(?:~S-(\d+))?', cell):
                numbers |= {f'S-{n}' for n in range(int(first), int(last or first) + 1)}
    assert numbers == set(tool.ALLOWED) and len(tool.ALLOWED) == 41


def test_every_allowed_item_is_planned_and_reset(full):
    code, plan = full.plan()
    assert code == 0 and plan
    planned = {line.split()[0] for line in full.lines if re.match(r'  S-\d+  ', line)}
    assert planned == set(tool.ALLOWED)
    assert full.apply(plan) == 0, full.text
    assert set(full.states().values()) == {'원복 확인', 'ala 값 없음, 원래 값 모름'}


def test_tool_is_not_part_of_the_release_bundle():
    build = load('build_release_for_reset', ROOT / 'scripts/build-release.py')
    names = {str(path.relative_to(ROOT)) for path in build.source_files(ROOT)}
    assert names and not any(name.startswith('scripts/dev') or 'dev_reset' in name for name in names)


def test_source_has_no_forbidden_operations():
    source = (ROOT / 'scripts/dev/ala_dev_reset.py').read_text()
    for word in ('shell=True', 'pkill', 'killall', 'rmtree', ' eval(', ' exec(', 'os.system', 'google-chrome',
                 'no-sandbox', "'reboot'", "'poweroff'", 'subprocess', 'import glob'):
        assert word not in source, word


def test_constant_lines_match_the_scripts():
    assert tool.USER_LINES[0][2].decode().rstrip('\n') in (SCRIPTS / 'setup-bash.sh').read_text()
    assert tool.USER_LINES[1][2].decode().rstrip('\n') in (SCRIPTS / 'setup-bash-assist.sh').read_text()


# --- 읽기 전용과 확인 -------------------------------------------------------------

@pytest.mark.parametrize('command', ['plan', 'verify'])
def test_read_commands_write_nothing(full, command):
    before = snapshot(full.paths.root)
    full.tool().run(command)
    assert snapshot(full.paths.root) == before and full.machine.changes == []


@pytest.mark.parametrize('confirm', [None, '', 'none', '0' * 16])
def test_apply_without_the_right_plan_id_is_refused(full, confirm):
    before = snapshot(full.paths.root)
    assert full.tool().run('apply', confirm) == 1
    assert '장비 설정은 바꾸지 않았습니다' in full.text
    assert snapshot(full.paths.root) == before and full.machine.changes == []


def test_plan_id_changes_with_content_but_not_with_background_state(full):
    _, first = full.plan()
    display_onboarding._wait(full.paths, full.machine, display_onboarding._load(full.paths), 'tick')
    full.machine.user['user']['ala-chrome.service'] = 'inactive'
    assert full.plan()[1] == first
    write(full.paths, '/home/user/.bashrc', bashrc() + b'export A=1\n', 0o600)
    assert full.plan()[1] != first
    assert full.tool().run('apply', first) == 1 and full.machine.changes == []


def test_command_line_defaults_and_exit_codes(capsys):
    assert tool.parse([]).command == 'plan'
    assert tool.parse(['apply', '--confirm', 'x']).confirm == 'x'
    for argv in (['reset'], ['plan', '--confirm', 'x'], ['apply', '--conf', 'x']):
        with pytest.raises(SystemExit) as stopped:
            tool.parse(argv)
        assert stopped.value.code == 1  # 2는 '보류'
    if os.geteuid():
        assert tool.main([]) == 1 and '관리자 권한' in capsys.readouterr().out


def test_execution_path_must_be_owned_by_root_and_not_shared():
    class Fake:
        def __init__(self, mode, uid=0, parents=()):
            self.info, self.parents = SimpleNamespace(st_mode=mode, st_uid=uid), parents

        def lstat(self):
            return self.info
    folder, file, link = stat.S_IFDIR | 0o755, stat.S_IFREG | 0o600, stat.S_IFLNK | 0o777
    tool.trusted(Fake(file, parents=[Fake(folder)]), directory=False)
    tool.trusted(Fake(folder, parents=[Fake(folder)]), directory=True)
    for path, directory in (
            (Fake(file, 1000), False), (Fake(file | 0o020), False), (Fake(file | 0o002), False), (Fake(link), False),
            (Fake(file), True), (Fake(folder), False), (Fake(file, parents=[Fake(folder, 1000)]), False),
            (Fake(file, parents=[Fake(folder | 0o020)]), False), (Fake(file, parents=[Fake(link)]), False)):
        with pytest.raises(tool.Abort, match='신뢰할 수 없는'):
            tool.trusted(path, directory=directory)


@pytest.mark.parametrize(('case', 'message'), [
    ('ready', 'synthetic stop'), ('not isolated', 'python -I -B'), ('tool path', 'untrusted tool'),
    ('ala path', 'untrusted ala'), ('elsewhere', '검증한 ala 버전이 아닙니다'), ('version', '검증한 ala 버전이 아닙니다'),
    ('missing', '중단')])
def test_main_checks_the_execution_path_before_loading_ala(tmp_path, monkeypatch, capsys, case, message):
    root = tmp_path.resolve()
    release = root / ('elsewhere' if case == 'elsewhere' else 'releases') / (OLD if case == 'version' else VERSION)
    (release / 'ala').mkdir(parents=True)
    if case != 'missing':
        (root / 'current').symlink_to(release)
    fake = SimpleNamespace(flags=SimpleNamespace(isolated=case != 'not isolated'), path=[], argv=[], stderr=sys.stderr)

    def trusted(path, *, directory):
        name = 'ala' if directory else 'tool'
        assert path == (release / 'ala' if directory else ROOT / 'scripts/dev/ala_dev_reset.py')
        if case == name + ' path':
            raise tool.Abort('untrusted ' + name)
        checked.append(name)
    checked = []
    monkeypatch.setattr(tool, 'sys', fake)
    monkeypatch.setattr(tool, 'trusted', trusted)
    monkeypatch.setattr(tool, 'RELEASES', str(root / 'releases'))
    monkeypatch.setattr(tool, 'Path', lambda path: root / 'current' if str(path) == '/opt/ala/current' else Path(path))
    monkeypatch.setattr(tool.os, 'geteuid', lambda: 0)
    # 검사가 빠져도 실제 장비 조회로 넘어가지 않게 여기서 멈춘다.
    monkeypatch.setattr('ala.system.platform_error', lambda *_: 'synthetic stop')
    assert tool.main([]) == 1
    text = capsys.readouterr().out
    assert message in text and '장비 설정은 바꾸지 않았습니다' in text
    assert fake.path == ([str(release)] if case == 'ready' else [])
    if case == 'ready':
        assert checked == ['tool', 'ala']


def test_refuses_a_real_host_on_an_alternate_root(tmp_path):
    from ala.system import Host
    with pytest.raises(tool.Abort):
        tool.Reset(Paths(tmp_path), Host())


# --- 원복 결과 ------------------------------------------------------------------

def test_reset_restores_shared_files_and_preserves_everything_else(full):
    paths, machine = full.paths, full.machine
    kept = {name: value for name, value in snapshot(paths.root).items() if name.startswith((
        '/opt', '/etc/docker', '/var/lib/ala/runs', '/var/lib/ala/prepare.json', '/var/lib/ala/trust', '/home/user/.config/ala',
        '/home/user/.config/server-bash', '/etc/systemd/user/site.service', '/etc/opt/chrome/policies/managed/site.json',
        '/etc/systemd/system/packagekit.service'))}
    assert full.apply() == 0, full.text
    after = snapshot(paths.root)
    assert {name: after.get(name) for name in kept} == kept
    assert paths.at(tool.PROFILE).read_text() == 'user-db:user\nsystem-db:site\n'
    assert paths.at(tool.GDM).read_text() == GDM
    for home in ('/home/user', PREVIOUS, '/root'):
        assert paths.at(home + '/.bashrc').read_bytes() == BASHRC
        assert stat.S_IMODE(paths.at(home + '/.bashrc').stat().st_mode) == 0o600
    assert paths.at(PREVIOUS + '/.bash_profile').read_text() == '# distribution default\n'
    assert not paths.at('/home/user/.bash_profile').exists()
    assert machine.extensions == {'user': ['site@example.com'], 'previous': ['site@example.com']}
    assert machine.dconf == {'user': {}, 'previous': {}}
    assert machine.user['user'] == {'site.service': 'active'}
    state = json.loads(paths.at(tool.AUTOMATIC).read_text())
    assert state['enabled'] is False and state['accepted'] is True
    assert not paths.at(tool.POLICY_DB).exists() and paths.at(tool.POLICY + '/locks').is_dir()


def test_archive_is_private_and_keeps_originals(full):
    original = full.paths.at('/home/user/.bashrc').read_bytes()
    config = full.paths.config.read_bytes()
    gdm, profile = (full.paths.at(path).read_bytes() for path in (tool.GDM, tool.PROFILE))
    assert full.apply() == 0
    archive = full.paths.at(tool.ARCHIVE)
    [run] = list(archive.iterdir())
    assert stat.S_IMODE(archive.stat().st_mode) == stat.S_IMODE(run.stat().st_mode) == 0o700
    files = {path.name[4:]: path for path in run.iterdir()}
    assert files['home__user__.bashrc'].read_bytes() == original
    assert files['etc__ala__config.json'].read_bytes() == config
    assert files['etc__gdm__custom.conf'].read_bytes() == gdm
    assert files['etc__dconf__profile__user'].read_bytes() == profile
    assert all(stat.S_IMODE(p.stat().st_mode) == 0o600 for p in run.iterdir() if p.is_file() and 'var__lib' not in p.name)
    assert (files['var__lib__ala-runtime__targets'] / 'default/state.json').is_file()


def test_screens_stop_in_order_after_timers_and_autostart_are_gone(full):
    seen = []

    def hook(account, argv):
        if 'stop' in argv:
            assert not full.paths.at('/home/user/' + tool.DESKTOP).exists()
            assert not list(full.paths.at('/etc/systemd/system/timers.target.wants').iterdir())
            seen.append(argv[-1])
    full.machine.hook = hook
    assert full.apply() == 0
    assert seen == ['ala-screen-coverage.service', 'ala-chrome.service']
    assert ('user', 'systemctl', '--user', 'reset-failed', OTHER) in full.machine.changes


def test_ala_can_read_its_state_after_reset(full):
    assert full.apply() == 0
    screen_swap.guard(paths=full.paths, host=full.machine)
    assert RuntimeStore(full.paths, full.machine).selections() == []
    assert len(jobs.JobStore(full.paths, full.machine).list()) == 2
    with jobs.change_lock(full.paths):
        pass


def test_second_apply_changes_nothing(full):
    assert full.apply() == 0
    before, count = snapshot(full.paths.root), len(full.machine.changes)
    code, plan = full.plan()
    assert code == 0 and plan is None and '이미 원복됨' in full.text
    assert full.apply('none') == 0
    assert snapshot(full.paths.root) == before and len(full.machine.changes) == count


def test_device_without_easy_setup_is_already_reset(clean):
    before = snapshot(clean.paths.root)
    code, plan = clean.plan()
    assert code == 0 and plan is None and '이미 원복됨' in clean.text, clean.text
    assert snapshot(clean.paths.root) == before


def test_sites_are_not_printed(full):
    full.plan()
    assert 'example.com/site' not in full.text
    assert full.apply() == 0 and 'example.com/site' not in full.text


# --- 중간 실패 ------------------------------------------------------------------

def outcome(paths, machine):
    skip = (tool.ARCHIVE, '/run/lock')
    return snapshot(paths.root, skip), machine.user, machine.system, machine.extensions, machine.dconf


@pytest.mark.parametrize('letter', [step[0] for step in tool.Reset.STEPS])
@pytest.mark.parametrize('when', ['before', 'after'])
def test_failure_at_each_step_can_be_resumed_from_plan(full, monkeypatch, letter, when):
    def broken(step):
        def run(self, survey):
            if when == 'after':
                step(self, survey)
            raise Crash('synthetic')
        return run
    steps = tuple((key, broken(step) if key == letter else step, title) for key, step, title in tool.Reset.STEPS)
    with monkeypatch.context() as patch:
        patch.setattr(tool.Reset, 'STEPS', steps)
        assert full.apply() == 1 and f'{letter} 단계' in full.text
    config_left = full.paths.config.exists()
    assert config_left == (letter != 'l' or when == 'before')
    assert full.apply() == 0, full.text
    assert full.plan()[1] is None


@pytest.mark.parametrize('part', range(4))
def test_failure_at_every_single_change_can_be_resumed(device, monkeypatch, tmp_path, part):
    """파일 변경과 명령마다 직전에 끊는다. 결과는 한 번에 끝낸 것과 같아야 한다. 네 묶음으로 나눠 실행한다."""
    paths, machine = device
    state = {'count': 0, 'stop': None}
    # 자식 프로세스 경로는 다른 테스트가 확인한다. 여기서는 반복 횟수가 많아 같은 프로세스에서 실행한다.
    monkeypatch.setattr(tool.Home, '_run', lambda self, action: action())
    monkeypatch.setattr(tool.Home, 'read', lambda self, name: self.files.read(self.path(name)))

    def interrupted(action, *args):
        state['count'] += 1
        if state['count'] == state['stop']:
            raise Crash('synthetic')
        return action(*args)

    for owner in (tool.Files, tool.Home):
        for name in ('remove', 'replace', *(('move', 'create', 'rmdir_if_empty') if owner is tool.Files else ())):
            original = getattr(owner, name)
            monkeypatch.setattr(owner, name, lambda self, *a, _o=original: interrupted(_o, self, *a))
    command = tool.Reset.change
    monkeypatch.setattr(tool.Reset, 'change', lambda self, *a, **k: interrupted(lambda: command(self, *a, **k)))

    seed = tmp_path / 'seed'
    shutil.copytree(paths.root, seed, symlinks=True)
    fields = ('system', 'user', 'loaded', 'extensions', 'dconf')
    memory = {name: deepcopy(getattr(machine, name)) for name in fields}

    def restore():
        shutil.rmtree(paths.root)
        shutil.copytree(seed, paths.root, symlinks=True)
        for name in fields:
            setattr(machine, name, deepcopy(memory[name]))

    restore()
    session = Session(paths, machine)
    assert session.apply() == 0, session.text
    total, expected = state['count'], deepcopy(outcome(paths, machine))
    assert total > 60
    for stop in range(1 + part, total + 1, 4):
        restore()
        state.update(count=0, stop=stop)
        assert session.apply() == 1, stop
        state.update(stop=None)
        assert session.apply() == 0, (stop, session.text)
        assert outcome(paths, machine) == expected, stop


def test_command_failure_is_reported_and_config_is_left(full):
    full.machine.fail = lambda account, argv: 'stop' in argv
    assert full.apply() == 1
    assert '바꾼 것이 있습니다' in full.text and 'timer' in full.text
    assert full.paths.config.exists() and full.paths.at('/etc/systemd/user/ala-chrome.service').exists()


def test_service_that_does_not_stop_is_a_failure(full, monkeypatch):
    original = Machine._systemctl
    monkeypatch.setattr(Machine, '_systemctl', lambda self, account, argv, verb:
                        Command(0) if verb == 'stop' else original(self, account, argv, verb))
    assert full.apply() == 1 and '종료를 확인하지 못했습니다' in full.text


@pytest.mark.parametrize('command', ['disable', 'unmask', 'reset-failed', 'reset'])
def test_command_that_reports_success_without_effect_is_a_failure(full, monkeypatch, command):
    for name in ('_systemctl', '_gsettings'):
        original = getattr(Machine, name)
        monkeypatch.setattr(Machine, name, lambda self, account, argv, verb, _o=original:
                            Command(0) if verb == command else _o(self, account, argv, verb))
    assert full.apply() == 1 and re.search('확인하지 못했습니다|초기화하지 못했습니다', full.text), full.text
    assert full.paths.config.exists()


# --- 잠금과 실행 중 작업 ------------------------------------------------------------

def test_held_lock_stops_before_any_change(full):
    _, plan = full.plan()
    before = snapshot(full.paths.root, ('/run/lock',))
    with jobs.change_lock(full.paths):
        assert full.apply(plan) == 1
    assert '잠금' in full.text and full.machine.changes == [] and full.sleeps == []
    assert snapshot(full.paths.root, ('/run/lock',)) == before


def test_state_changed_while_waiting_for_the_lock_is_refused(full, monkeypatch):
    _, plan = full.plan()
    original, snapshots = jobs.change_lock, []

    @contextmanager
    def changed_before_lock(*args, **options):
        write(full.paths, '/home/user/.bashrc', bashrc() + b'export A=1\n', 0o600)
        snapshots.append(snapshot(full.paths.root, ('/run/lock',)))
        with original(*args, **options):
            yield
    monkeypatch.setattr(jobs, 'change_lock', changed_before_lock)
    assert full.tool().run('apply', plan) == 1 and '계획 ID가 현재 상태와 다릅니다' in full.text
    assert snapshots == [snapshot(full.paths.root, ('/run/lock',))] and full.machine.changes == []


def test_output_failure_after_locking_is_not_reported_as_a_lock_failure(full):
    _, plan = full.plan()
    value = full.tool()

    def out(text=''):
        if text.startswith('[e]'):
            raise OSError(5, 'Input/output error')
        full.lines.append(text)
    value.out = out
    assert value.run('apply', plan) == 1
    assert '적용 중 오류' in full.text and '잠금을 잡지' not in full.text and '간편 설정을 먼저 실행하지 말고' in full.text
    assert full.apply() == 0, full.text


def test_every_change_happens_inside_the_lock(full):
    def locked():
        try:
            with jobs.change_lock(full.paths):
                return False
        except RuntimeError:
            return True
    full.machine.locked = locked
    assert full.apply() == 0


def test_running_service_is_retried_three_times_with_the_lock_released(full):
    full.machine.system['ala-runtime-nightly.service'] = 'activating'
    _, plan = full.plan()

    def sleep(seconds):
        full.sleeps.append(seconds)
        with jobs.change_lock(full.paths):
            pass
    value = full.tool()
    value.sleep = sleep
    before = snapshot(full.paths.root, ('/run/lock',))
    assert value.run('apply', plan) == 1
    assert full.sleeps == [5, 5] and full.machine.changes == []
    assert snapshot(full.paths.root, ('/run/lock',)) == before


def test_service_that_finishes_is_retried_successfully(full):
    full.machine.system['ala-frontend.service'] = 'active'
    _, plan = full.plan()
    value = full.tool()
    value.sleep = lambda _: full.machine.system.update({'ala-frontend.service': 'inactive'})
    assert value.run('apply', plan) == 0


def test_service_started_while_timers_are_disabled_reports_timers_off(full):
    def hook(account, argv):
        if 'disable' in argv and argv[-1] == 'ala-cli-update.timer':
            full.machine.system['ala-cli-update.service'] = 'active'
    full.machine.hook = hook
    assert full.apply() == 1
    assert 'timer)은 꺼진 상태' in full.text and full.sleeps == [5, 5]
    assert full.machine.user['user']['ala-chrome.service'] == 'active'
    assert len(list(full.paths.at(tool.ARCHIVE).iterdir())) == 1
    full.machine.hook = None
    full.machine.system['ala-cli-update.service'] = 'inactive'
    assert full.apply() == 0, full.text


# --- 시작 전 중단 ---------------------------------------------------------------

def edit(path, **values):
    data = json.loads(path.read_text())
    data.update(values)
    path.write_text(json.dumps(data))


def unfinished_layout(paths, machine):
    edit(paths.at('/var/lib/ala/monitor-layout/current.json'), state='recovery_required')


def unfinished_swap(paths, machine):
    edit(paths.at('/var/lib/ala-runtime/swaps/' + 'a' * 32 + '.json'), state='recovery_required')


def unfinished_reset(paths, machine):
    edit(paths.at('/var/lib/ala/display-resets/' + 'b' * 32 + '.json'), state='running')


def pending_fence(paths, machine):
    edit(paths.at('/var/lib/ala-runtime/display-reset.json'), pending=True)


def active_target(paths, machine):
    store = RuntimeStore(paths, machine)
    state = store.load('default')
    state['operation'] = {'operation_id': 'd' * 32, 'kind': 'runtime', 'generation': 0, 'boot_id': BOOT,
                          'expires_monotonic': 1e18}
    store._write(store.state_path('default'), state)


def running_setup(paths, machine):
    run_record(paths, 3, 'user', 'running')
    machine.system['ala-setup-20260101T000003Z-00000003.service'] = 'active'


def running_update(paths, machine):
    run = '20260101T000004Z-00000004'
    jobs.protected_directory(paths.at('/var/lib/ala/updates'))
    write(paths, f'/var/lib/ala/updates/{run}/state.json', json.dumps({
        'schema_version': 1, 'run_id': run, 'unit': 'ala-update.service', 'state': 'running', 'phase': 'downloading',
        'boot_id': BOOT, 'release': 'x', 'tag': 'v0.1.0-rc.42', 'target_version': '0.1.0rc42', 'reason': '',
        'next_action': '', 'started_at': '2026-01-01T00:00:00+00:00'}), 0o600)
    machine.system['ala-update.service'] = 'active'


def transient_unit(paths, machine):
    machine.system['ala-screen-reload-1.service'] = 'activating'


RUN_BASE = '/var/lib/ala/runs/20260101T000001Z-00000001'


def missing_run_config(paths, machine):
    paths.at(RUN_BASE + '/config.json').unlink()


def unmarked(name):
    def change(paths, machine):
        paths.at(name).write_text('[Unit]\n')
    change.__name__ = 'unmarked ' + name
    return change


def broken(name):
    def change(paths, machine):
        paths.at(name).write_text('{')
    change.__name__ = 'broken ' + name
    return change


def linked(name):
    def change(paths, machine):
        path = paths.at(name)
        moved = path.rename(path.with_name(path.name + '.real'))
        path.symlink_to(moved)
    change.__name__ = 'linked ' + name
    return change


def writable_config(paths, machine):
    paths.config.chmod(0o666)


def unknown_entry(paths, machine):
    write(paths, '/var/lib/ala-runtime/configs/notes.txt', 'mine')


def unsupported_version(paths, machine):
    link = paths.at('/opt/ala/current')
    link.unlink()
    link.symlink_to(paths.at('/opt/ala/releases/' + OLD))


def listing_fails(paths, machine):
    machine.fail = lambda account, argv: 'list-units' in argv


def extension_list_fails(paths, machine):
    machine.fail = lambda account, argv: argv[0] == 'gsettings' and 'get' in argv


def logged_out(paths, machine):
    machine.online.discard('previous')


def policy_locked(paths, machine):
    original = machine._gsettings
    machine._gsettings = lambda account, argv, verb: Command(0, 'false\n') if verb == 'writable' else original(account, argv, verb)


STATE = '/var/lib/ala-runtime/'


@pytest.mark.parametrize(('change', 'guidance'), [
    (unfinished_layout, 'recover --operation-id'), (unfinished_swap, 'S-505'), (unfinished_reset, '초기화 작업 복구'),
    (pending_fence, '초기화 작업 복구'), (active_target, 'S-402'), (running_setup, 'S-501'), (running_update, 'S-503'),
    (transient_unit, 'S-802'), (missing_run_config, 'config.json이 없어'),
    (broken(RUN_BASE + '/config.json'), 'S-501'), (broken(RUN_BASE + '/result.json'), 'S-501'),
    (broken('/var/lib/ala/monitor-layout/current.json'), 'S-508'), (broken('/var/lib/ala/monitor-layout/profile.json'), 'S-507'),
    (broken(STATE + 'swaps/' + 'a' * 32 + '.json'), 'S-505'), (broken('/var/lib/ala/display-resets/' + 'b' * 32 + '.json'), 'S-506'),
    (broken(STATE + 'display-reset.json'), 'S-405'), (broken(STATE + 'targets/default/state.json'), 'S-402'),
    (broken('/var/lib/ala/display-onboarding.json'), 'S-504'), (broken(STATE + 'display-onboarding.json'), 'S-404'),
    (broken(STATE + 'screen-coverage.json'), 'S-406'), (broken(tool.AUTOMATIC), 'S-509'), (broken(tool.CONFIG), 'S-401'),
    (unmarked('/etc/systemd/system/ala-frontend.timer'), 'S-124'), (unmarked('/etc/systemd/user/' + OTHER), 'S-116'),
    (unmarked('/home/user/' + tool.DESKTOP), 'S-201'), (unmarked(PREVIOUS + '/' + tool.DESKTOP), 'S-201'),
    (linked('/etc/systemd/system/ala-frontend.timer'), '심볼릭 링크'), (linked('/home/user/' + tool.DESKTOP), '심볼릭 링크'),
    (linked('/home/user/.config'), '심볼릭 링크'), (linked('/var/lib/ala/frontend'), '심볼릭 링크'),
    (linked(STATE + 'configs'), '심볼릭 링크'), (linked('/opt/ala/releases/' + OLD), '심볼릭 링크'),
    (writable_config, 'S-401'), (unknown_entry, 'notes.txt'), (unsupported_version, VERSION), (listing_fails, '조회 실패'),
    (extension_list_fails, '조회 실패'), (logged_out, 'previous'), (policy_locked, '잠가서'),
], ids=lambda value: getattr(value, '__name__', None))
def test_unsafe_state_stops_everything_without_a_change(full, change, guidance):
    _, plan = full.plan()
    change(full.paths, full.machine)
    before = snapshot(full.paths.root)
    assert full.tool().run('plan') == 1
    assert guidance in full.text
    assert full.tool().run('apply', plan) == 1 and '장비 설정은 바꾸지 않았습니다' in full.text
    assert snapshot(full.paths.root) == before and full.machine.changes == []


def test_interrupted_setup_from_another_boot_does_not_block(full):
    run_record(full.paths, 3, 'user', 'running', boot_id='previous-boot')
    assert full.apply() == 0, full.text


def test_run_that_never_started_follows_a_release_that_cannot_read_it(full, monkeypatch):
    """0.1.0rc42의 JobStore는 result.json이 없으면 FileNotFoundError를 낸다."""
    original = jobs.JobStore.load

    def load(self, run_id):
        (self.directory(run_id) / 'result.json').read_text()
        return original(self, run_id)
    monkeypatch.setattr(jobs.JobStore, 'load', load)
    _, plan = full.plan()
    full.paths.at(RUN_BASE + '/result.json').unlink()
    before = snapshot(full.paths.root)
    for command in (('plan',), ('apply', plan)):
        assert full.tool().run(*command) == 1 and 'D-07' in full.text and RUN_BASE in full.text
    assert snapshot(full.paths.root) == before and full.machine.changes == []


@pytest.mark.parametrize('with_config', [True, False])
def test_run_that_never_started_is_skipped_when_ala_reports_it_interrupted(full, with_config):
    base = '/var/lib/ala/runs/20260101T000005Z-00000005'
    full.paths.at(base).mkdir(mode=0o700)
    if with_config:  # 실행된 적이 없으므로 계정 근거로 쓰지 않는다.
        write(full.paths, base + '/config.json', json.dumps(Config(user='never').to_dict()), 0o600)
    assert full.apply() == 0, full.text
    assert base in full.text and 'never' not in full.text
    assert full.paths.at(base).is_dir()


def test_missing_config_needs_an_explicit_account(full):
    full.paths.config.unlink()
    shutil.rmtree(full.paths.at('/var/lib/ala/runs'))
    assert full.plan()[0] == 1 and '--user' in full.text
    assert full.plan(user='nobody-here')[0] == 1
    assert full.plan(user='root')[0] == 1
    assert full.apply(user='user') == 0, full.text


def test_removed_previous_account_is_only_noted(full):
    full.machine.people.remove('previous')
    code, _ = full.plan()
    assert code == 0 and 'previous은 더 이상 없어' in full.text


def test_logged_out_account_that_is_already_reset_does_not_block(full):
    full.machine.online.discard('previous')
    full.machine.extensions['previous'], full.machine.dconf['previous'] = [], {}
    assert full.apply() == 0, full.text


# --- 보류 ----------------------------------------------------------------------

def test_logout_during_the_run_is_held_and_can_be_resumed(full):
    def hook(account, argv):
        if account == 'user' and argv[:2] == ['gsettings', 'set']:
            full.machine.online.discard('user')
            full.machine.fail = lambda who, args: who == 'user' and args[:2] == ['gsettings', 'set']
    full.machine.hook = hook
    assert full.apply() == 2, full.text
    assert full.paths.config.exists()
    for guidance in ('간편 설정을 먼저 실행하지 말고', '화면 서비스 중지', 'timer)은 꺼진 상태', '바꾸기 전 사본: ' + tool.ARCHIVE):
        assert guidance in full.text
    full.machine.hook = full.machine.fail = None
    assert full.tool().run('verify') == 2 and '보류' in full.text
    full.machine.online.add('user')
    assert full.apply() == 0, full.text


# --- 보고만 하는 항목 ---------------------------------------------------------------

def test_admin_edits_are_left_and_reported(full):
    paths = full.paths
    edits = {
        'S-104': (tool.POLICY + '/10-updates', b'[org/gnome/software]\nallow-updates=true\n'),
        'S-108': ('/etc/systemd/logind.conf.d/60-rocky-kiosk.conf', b'[Login]\nIdleAction=poweroff\n'),
        'S-111': (tool.CHROME_POLICY, b'{"TranslateEnabled": false, "HomepageLocation": "https://example.com"}'),
        'S-113': (tool.GDM, b'[daemon]\nAutomaticLoginEnable=True\nAutomaticLogin=user\n'),
        'S-119': (f'/usr/share/gnome-shell/extensions/{UUID}/extension.js', b'// edited\n'),
        'S-206': ('/home/user/.bashrc', bashrc().replace(b'unset __ala_blesh_attach', b'true')),
        'S-208': ('/home/user/.bash_profile', tool.USER_LINES[0][2] + b'export A=1\n'),
        'S-212': ('/home/user/.config/blesh/init.sh', tool.USER_LINES[1][2] + b'bleopt x=1\n'),
    }
    for path, content in edits.values():
        write(paths, path, content)
    assert full.apply() == 3, full.text
    for path, content in edits.values():
        assert paths.at(path).read_bytes() == content
    states = full.states()
    left = {number for number, state in states.items() if state == '남음'}
    assert left == set(edits) | {'S-101', 'S-106', 'S-207'}
    assert paths.at(tool.PROFILE).read_text().count('system-db:rocky_setup') == 1
    assert (None, 'dconf', 'update') in full.machine.changes and paths.at(tool.POLICY_DB).exists()
    assert not paths.at(tool.POLICY + '/00-display').exists() and not paths.config.exists()
    # 두 번째 실행은 변경 없음, 종료 코드는 같다.
    count = len(full.machine.changes)
    assert full.plan() == (0, None)
    assert full.apply('none') == 3 and full.tool().run('verify') == 3 and len(full.machine.changes) == count


@pytest.mark.parametrize('content', [dict.fromkeys(tool.CHROME_KEYS, True),
                                     dict.fromkeys([*tool.CHROME_KEYS, 'BookmarkBarEnabled'], False)])
def test_chrome_policy_with_other_values_is_left(full, content):
    path = write(full.paths, tool.CHROME_POLICY, json.dumps(content))
    assert full.apply() == 3 and full.states()['S-111'] == '남음'
    assert json.loads(path.read_text()) == content


@pytest.mark.parametrize('name', ['.bashrc', '.bash_profile'])
def test_home_file_that_the_account_cannot_change_is_left_from_the_plan(full, monkeypatch, name):
    if name == '.bashrc':  # 계정이 속하지 않은 그룹
        used = full.paths.at('/home/user/.bashrc').stat().st_gid
        monkeypatch.setattr(tool.os, 'getegid', lambda: used + 1)
        monkeypatch.setattr(tool.os, 'getgroups', lambda: [used + 2])
        expected, reason = {'S-206', 'S-207'}, '그룹'
    else:  # 홈 디렉터리에 쓸 수 없음
        home = full.paths.at('/home/user')
        home.chmod(0o555)
        expected, reason = {'S-206', 'S-207', 'S-208'}, '쓸 수 없음'
    before = full.paths.at('/home/user/' + name).read_bytes()
    try:
        assert full.plan()[0] == 0 and reason in full.text
        assert full.apply() == 3, full.text
        assert expected <= {number for number, state in full.states().items() if state == '남음'}
        assert full.paths.at('/home/user/' + name).read_bytes() == before
    finally:
        full.paths.at('/home/user').chmod(0o755)


def test_supplementary_group_of_the_account_is_kept(full, monkeypatch):
    path = full.paths.at('/home/user/.bashrc')
    used = path.stat().st_gid
    monkeypatch.setattr(tool.os, 'getegid', lambda: used + 1)
    monkeypatch.setattr(tool.os, 'getgroups', lambda: [used])
    assert full.apply() == 0, full.text
    assert path.stat().st_gid == used and path.read_bytes() == BASHRC


def test_autostart_that_cannot_be_removed_stops_before_any_change(full):
    directory = full.paths.at('/home/user/' + tool.DESKTOP).parent
    directory.chmod(0o555)
    try:
        assert full.tool().run('plan') == 1 and 'S-201' in full.text and full.machine.changes == []
    finally:
        directory.chmod(0o755)


@pytest.mark.parametrize('fail', [False, True])
def test_dconf_update_does_not_narrow_other_databases(full, fail):
    paths = full.paths
    write(paths, tool.POLICY + '/50-site', '[org/gnome/desktop/interface]\nclock-show-date=true\n')
    write(paths, '/etc/dconf/db/local.d/00-site', '[org/gnome/desktop/interface]\nclock-show-date=true\n')
    local = write(paths, '/etc/dconf/db/local', b'compiled')
    full.machine.fail = lambda account, argv: fail and 'unmask' in argv
    caller = os.umask(0o077)
    try:
        assert full.apply() == (1 if fail else 3), full.text
        assert os.umask(0o077) == 0o077  # 호출한 쪽의 값으로 돌아감
    finally:
        os.umask(caller)
    assert (None, 'dconf', 'update') in full.machine.changes
    for path in (local, paths.at(tool.POLICY_DB), paths.at('/run/lock/ala')):
        assert stat.S_IMODE(path.stat().st_mode) & 0o044 == 0o044, path
    assert '권한이 달라짐' not in full.text


def test_changed_mode_of_another_database_is_reported(full):
    write(full.paths, tool.POLICY + '/50-site', '[org/gnome/desktop/interface]\nclock-show-date=true\n')
    write(full.paths, '/etc/dconf/db/local.d/00-site', '')
    write(full.paths, '/etc/dconf/db/local', b'compiled', 0o640)
    assert full.apply() == 3 and '/etc/dconf/db/local 0640 → 0644' in full.text


@pytest.mark.parametrize('case', ['policy', 'logind', 'copy', 'docker'])
def test_unreadable_report_only_paths_do_not_stop_the_reset(full, case):
    paths = full.paths
    if case == 'policy':
        paths.at(tool.POLICY).chmod(0o775)
        expected = 3
    elif case == 'logind':
        linked('/etc/systemd/logind.conf.d')(paths, full.machine)
        expected = 3
    elif case == 'copy':
        write(paths, '/var/lib/ala/backups/custom.conf.5.backup', b'x' * (tool.LIMIT + 1), 0o600)
        expected = 0
    else:
        linked('/etc/docker/daemon.json')(paths, full.machine)
        expected = 0
    assert full.apply() == expected, full.text
    assert case == 'docker' or '확인하지 못함' in full.text
    assert not paths.config.exists() and paths.at(tool.POLICY).exists()
    assert paths.at(tool.POLICY + '/00-display').exists() == (case == 'policy')


@pytest.mark.parametrize('case', ['locks', 'profile', 'database'])
def test_policy_files_are_kept_together_when_the_group_cannot_be_checked(full, case):
    """정책 파일만 지우면 컴파일된 DB에 남은 정책이 계속 적용된다."""
    paths = full.paths
    if case == 'locks':
        paths.at(tool.POLICY + '/locks').chmod(0o775)
    else:
        linked(tool.PROFILE if case == 'profile' else tool.POLICY_DB)(paths, full.machine)
    names = [path for _, path, _, _ in tool.WHOLE_FILES[:4]] + [tool.PROFILE, tool.POLICY_DB]
    before = {name: paths.at(name).read_bytes() for name in names}
    assert full.apply() == 3, full.text
    assert {name: paths.at(name).read_bytes() for name in names} == before
    states = full.states()
    assert {states[f'S-{n}'] for n in range(101, 107)} == {'남음'} and states['S-108'] != '남음'
    assert (None, 'dconf', 'update') not in full.machine.changes and full.plan() == (0, None)


def test_other_policy_keeps_profile_line_and_database(full):
    write(full.paths, tool.POLICY + '/50-site', '[org/gnome/desktop/interface]\nclock-show-date=true\n')
    full.machine.dconf_mode = 0o600
    assert full.apply() == 3
    assert stat.S_IMODE(full.paths.at(tool.POLICY_DB).stat().st_mode) == 0o644
    assert full.paths.at(tool.POLICY + '/50-site').exists()
    assert 'system-db:rocky_setup' in full.paths.at(tool.PROFILE).read_text()


def test_links_in_report_only_items_are_not_followed(full):
    victim = write(full.paths, '/srv/victim', template('setup-display.sh', 'POLICY'))
    policy = full.paths.at(tool.POLICY + '/00-display')
    policy.unlink()
    policy.symlink_to(victim)
    mask = full.paths.at('/etc/systemd/system/sleep.target')
    mask.unlink()
    mask.symlink_to('/usr/lib/systemd/system/other.target')
    rc = full.paths.at('/home/user/.bashrc')
    target = rc.rename(full.paths.at('/srv/bashrc'))
    rc.symlink_to(target)
    before = victim.read_bytes(), target.read_bytes()
    assert full.apply() == 3, full.text
    assert policy.is_symlink() and mask.is_symlink() and rc.is_symlink()
    assert (victim.read_bytes(), target.read_bytes()) == before
    assert not full.paths.at('/etc/systemd/system/suspend.target').is_symlink()


def test_value_that_policy_also_provides_is_not_reset_forever(full):
    path = '/org/gnome/mutter/dynamic-workspaces'
    full.machine.system_dconf[path] = 'false'
    assert full.apply() == 0
    assert full.plan() == (0, None)


def test_backup_locations_are_reported_without_restoring(full):
    write(full.paths, tool.POLICY + '/.00-display.backup.20260101-000000.1', 'site policy\n')
    write(full.paths, tool.POLICY + '/.10-updates.backup.20260101-000000.1', template('setup-update-policy.sh', 'POLICY'))
    write(full.paths, '/var/lib/ala/backups/custom.conf.5.backup', '[daemon]\nAutomaticLogin=user\n', 0o600)
    assert full.apply() == 0
    assert '.00-display.backup' in full.text and '.10-updates.backup' not in full.text and 'custom.conf.5.backup' in full.text
    states = full.states()
    assert states['S-102'] == states['S-113'] == states['S-109'] == 'ala 값 없음, 원래 값 모름'
    assert states['S-104'] == '원복 확인'
    assert 'AutomaticLogin' not in full.paths.at(tool.GDM).read_text()


# --- 내용 판별 ------------------------------------------------------------------

ORIGINALS = {'HOOK': [template('setup-bash.sh', 'HOOK').strip(b'\n')],
             'BLE_LOAD': [template('setup-bash-assist.sh', 'BLE_LOAD').strip(b'\n')],
             'BLE_ATTACH': [template('setup-bash-assist.sh', 'BLE_ATTACH').strip(b'\n')]}


@pytest.mark.parametrize('original', [b'', b'a\n', b'a', b'a\n\n', b'\n', b'caf\xe9\r\nb\n'])
def test_shell_blocks_are_removed_byte_for_byte(original):
    assert tool.strip_bashrc(bashrc(original), ORIGINALS) == (original, ['S-206', 'S-207'])
    assert tool.strip_bashrc(original + template('setup-bash.sh', 'HOOK'), ORIGINALS) == (original, ['S-206'])
    assert tool.strip_bashrc(original, ORIGINALS) == (original, [])


def test_lines_added_after_the_blocks_stay_separate():
    data = bashrc(b'a').replace(b'\n\n# ala bash-assist attach', b'\n# ala bash-assist attach') + b'mine\n'
    assert tool.strip_bashrc(data, ORIGINALS)[0].split(b'\n') == [b'a', b'mine', b'']


def test_duplicate_or_edited_blocks_are_refused():
    for data in (bashrc() + template('setup-bash.sh', 'HOOK'), bashrc().replace(b'ble-attach;', b'ble-attach ;'),
                 bashrc().replace(b'# ala bash-assist load\n', b'')):
        with pytest.raises(tool.Refused) as refused:
            tool.strip_bashrc(data, ORIGINALS)
        assert refused.value.found == ['S-206', 'S-207']


@pytest.mark.parametrize('text', ['', GDM, '[security]\n', '# only\n[daemon]\n#AutomaticLogin=x\n'])
def test_gdm_keys_are_removed_exactly(text):
    ours = display.gdm_candidate(text, Config(user='user'))
    result, marked, _ = tool.strip_gdm(ours, display.MARKER)
    assert marked and result == (text if '[daemon]' in text else text + '[daemon]\n')


def test_gdm_with_ambiguous_sections_is_refused():
    for text in (f'[daemon]\n{display.MARKER}\n[daemon]\n', f'[security]\n{display.MARKER}\n[daemon]\n'):
        with pytest.raises(tool.Refused):
            tool.strip_gdm(text, display.MARKER)


# --- 파일 접근 ------------------------------------------------------------------

def test_files_reject_escape_links_and_shared_writes(tmp_path):
    files = tool.Files(tmp_path, os.getuid())
    for path in ('relative', '/a/../b', '/a//b', '/', '/./a'):
        with pytest.raises(tool.Refused):
            files.read(path)
    (tmp_path / 'real').mkdir()
    (tmp_path / 'real/file').write_text('x')
    (tmp_path / 'link').symlink_to('real')
    with pytest.raises(tool.Refused):
        files.read('/link/file')
    value = files.read('/real/file')
    (tmp_path / 'real/file').write_text('changed')
    for action in (lambda: files.remove('/real/file', value), lambda: files.replace('/real/file', b'', value)):
        with pytest.raises(tool.Refused):
            action()
    assert (tmp_path / 'real/file').read_text() == 'changed' and len(list((tmp_path / 'real').iterdir())) == 1
    (tmp_path / 'real').chmod(0o777)
    with pytest.raises(tool.Refused):
        files.read('/real/file')
    with pytest.raises(tool.Refused):
        tool.Files(tmp_path, os.getuid() + 1).names('/real')


def test_file_changed_while_the_replacement_is_written_is_not_overwritten(tmp_path, monkeypatch):
    path = tmp_path / 'file'
    path.write_text('first')
    files = tool.Files(tmp_path, os.getuid())
    value, original = files.read('/file'), os.fchmod

    def fchmod(handle, mode):
        original(handle, mode)
        path.write_text('edited meanwhile')
    monkeypatch.setattr(tool.os, 'fchmod', fchmod)
    with pytest.raises(tool.Refused):
        files.replace('/file', b'ours', value)
    assert path.read_text() == 'edited meanwhile' and [p.name for p in tmp_path.iterdir()] == ['file']


def test_home_files_must_belong_to_the_account(tmp_path):
    files = tool.Files(tmp_path, 5000, '/home/user')
    for directory in (True, False):
        kind = stat.S_IFDIR if directory else stat.S_IFREG
        for depth, uid, allowed in ((2, 0, True), (2, 5000, True), (2, 5001, False),
                                    (3, 5000, True), (3, 0, False), (3, 5001, False)):
            info = SimpleNamespace(st_mode=kind | 0o644, st_uid=uid)
            if allowed:
                files._check(info, depth, 'x', directory=directory)
            else:
                with pytest.raises(tool.Refused, match='소유자'):
                    files._check(info, depth, 'x', directory=directory)


def test_archive_must_be_private_and_new(tmp_path):
    files = tool.Files(tmp_path, os.getuid())
    (tmp_path / 'archive').mkdir(mode=0o755)
    with pytest.raises(tool.Refused, match='0700'):
        files.mkdir('/archive', exist_ok=True)
    for name in ('source', 'target'):
        (tmp_path / name).write_text(name)
    with pytest.raises(tool.Refused):
        files.move('/source', '/target')
    os.mkfifo(tmp_path / 'pipe')
    for action in (lambda: files.read('/pipe'), lambda: files.move('/pipe', '/moved')):
        with pytest.raises(tool.Refused, match='종류'):
            action()
    assert (tmp_path / 'target').read_text() == 'target' and (tmp_path / 'source').exists()


def test_home_access_cannot_leave_the_home(tmp_path):
    files = tool.Files(tmp_path, os.getuid(), '/home/user')
    with pytest.raises(tool.Refused):
        files.read('/etc/passwd')


def test_home_access_drops_privileges_before_touching_files(tmp_path, monkeypatch):
    """자식에서 권한을 낮추는 순서만 확인한다. 실제 root 동작은 장비에서만 확인할 수 있다."""
    log = tmp_path / 'log'
    monkeypatch.setattr(tool.os, 'geteuid', lambda: 0)
    for name in ('initgroups', 'setgid', 'setuid'):
        monkeypatch.setattr(tool.os, name, lambda *value, _n=name: log.open('a').write(f'{_n} {value}\n'), raising=False)
    home = tool.Home(tmp_path, tool.Account('user', 5000, 5001, '/home/user'))
    home._run(lambda: log.open('a').write('work\n'))
    assert log.read_text().splitlines() == ["initgroups ('user', 5001)", 'setgid (5001,)', 'setuid (5000,)', 'work']


# --- record와 verify ------------------------------------------------------------

def test_record_and_verify_cycle(full):
    assert full.tool().run('verify') == 1  # 되돌릴 항목이 있음
    assert full.tool().run('record') == 0 and '비교할 이전 기록이 없습니다' in full.text
    assert full.apply() == 0
    assert full.tool().run('verify') == 0 and '원복 전과 같음' in full.text
    assert full.tool().run('record') == 0 and '이전 기록과 같습니다' in full.text
    # 설정이 되살아나면 완료로 보지 않는다.
    paths = full.paths
    paths.at('/etc/systemd/system/sleep.target').symlink_to('/dev/null')
    assert full.tool().run('verify') == 1 and 'S-109' in full.text


def test_verify_without_a_reference_is_not_complete(clean):
    assert clean.tool().run('verify') == 1 and '`record`를 먼저' in clean.text
    assert clean.tool().run('record') == 0
    assert clean.tool().run('verify') == 0


def test_changed_kept_item_is_detected(full):
    assert full.tool().run('record') == 0
    assert full.apply() == 0
    full.machine.packages += 'other-0:1-1.x86_64\n'
    assert full.tool().run('verify') == 1 and 'other-0:1-1.x86_64' in full.text
    assert full.tool().run('record') == 3
    assert full.tool().run('verify') == 0


def test_kept_item_changed_during_apply_is_a_failure(full):
    def hook(account, argv):
        if 'unmask' in argv:
            full.machine.packages = ''
    full.machine.hook = hook
    assert full.apply() == 1 and '유지 항목: 달라짐' in full.text


def test_accounts_are_found_from_the_archive_after_reset(full):
    assert full.apply() == 0
    shutil.rmtree(full.paths.at('/var/lib/ala/runs'))
    write(full.paths, PREVIOUS + '/' + tool.DESKTOP, display.desktop_text())
    assert full.tool().run('verify') == 1 and 'S-201' in full.text
