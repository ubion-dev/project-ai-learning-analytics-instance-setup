#!/usr/bin/env python3
"""개발·테스트 장비에서 ala가 넣은 설정만 되돌리는 도구. 운영 배포물에는 넣지 않는다.

기준: docs/adr/0003-device-settings-reset.md. S-번호는 docs/plans/ala-device-state-inventory.md.
사용법: scripts/dev/README.md. 인자 없이 실행하면 plan과 같고 아무것도 쓰지 않는다.
"""
from __future__ import annotations

import argparse
import ast
import base64
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import time
import uuid

# 판별 원문과 기록 형식을 확인한 버전만 넣는다. 추가 절차는 README의 '새 ala 버전 추가'.
SUPPORTED_VERSIONS = ('0.1.0rc42', '0.1.0rc43', '0.1.0rc44', '0.1.0rc45')

ALLOWED = (
    'S-101', 'S-102', 'S-103', 'S-104', 'S-105', 'S-106', 'S-108', 'S-109', 'S-111', 'S-113',
    'S-116', 'S-117', 'S-118', 'S-119', 'S-120', 'S-121', 'S-122', 'S-123', 'S-124', 'S-125', 'S-126',
    'S-201', 'S-202', 'S-203', 'S-206', 'S-207', 'S-208', 'S-212',
    'S-401', 'S-402', 'S-403', 'S-404', 'S-405', 'S-406',
    'S-504', 'S-505', 'S-506', 'S-507', 'S-508', 'S-509', 'S-510',
)
UNKNOWN_ORIGINAL = ('S-109', 'S-113', 'S-202')
KEPT_WITHOUT_EVIDENCE = (
    'S-110 자동 업데이트 차단', 'S-114·S-115 그래픽 부팅', 'S-129~S-132 시간대·시각 동기화·SSH·방화벽',
    'S-135 로그인 셸', '.bashrc 권한(ala가 0600으로 바꿨을 수 있음)',
)

ARCHIVE = '/var/lib/ala-dev-reset'
RELEASES = '/opt/ala/releases'
SYSTEM_UNITS = '/etc/systemd/system'
USER_UNITS = '/etc/systemd/user'
POLICY = '/etc/dconf/db/rocky_setup.d'
POLICY_DB = '/etc/dconf/db/rocky_setup'
PROFILE = '/etc/dconf/profile/user'
PROFILE_LINE = b'system-db:rocky_setup'
GDM = '/etc/gdm/custom.conf'
CHROME_POLICY = '/etc/opt/chrome/policies/managed/did-display.json'
CHROME_KEYS = {'TranslateEnabled', 'DefaultBrowserSettingEnabled', 'PromotionsEnabled'}
CONFIG = '/etc/ala/config.json'
AUTOMATIC = '/var/lib/ala/automatic/state.json'
DESKTOP = '.config/autostart/ala-display.desktop'
SLEEP_TARGETS = ('sleep.target', 'suspend.target', 'hibernate.target', 'hybrid-sleep.target',
                 'suspend-then-hibernate.target')
# (번호, 경로, 원문이 있는 스크립트, heredoc 이름)
WHOLE_FILES = (
    ('S-102', POLICY + '/00-display', 'setup-display.sh', 'POLICY'),
    ('S-103', POLICY + '/locks/display', 'setup-display.sh', 'LOCKS'),
    ('S-104', POLICY + '/10-updates', 'setup-update-policy.sh', 'POLICY'),
    ('S-105', POLICY + '/locks/updates', 'setup-update-policy.sh', 'LOCKS'),
    ('S-108', '/etc/systemd/logind.conf.d/60-rocky-kiosk.conf', 'setup-display.sh', 'LOGIND'),
)
# 사용자가 만든 파일도 같은 이름을 쓴다. 이 줄이 전혀 없으면 ala와 무관한 파일이다.
USER_LINES = (
    ('S-208', '.bash_profile', b'if [ -f "$HOME/.bashrc" ]; then . "$HOME/.bashrc"; fi\n'),
    ('S-212', '.config/blesh/init.sh', b"ble-face -s auto_complete 'fg=240'\n"),
)
TEMPORARY = r'\.ala-[a-z0-9_]{8}'
# (번호, 경로, 디렉터리 안에 있을 수 있는 이름)
RECORDS = {
    'S-505': ('/var/lib/ala-runtime/swaps', r'[0-9a-f]{32}\.json'),
    'S-506': ('/var/lib/ala/display-resets', r'[0-9a-f]{32}\.json'),
    'S-402': ('/var/lib/ala-runtime/targets', r'[a-z][a-z0-9_-]{0,31}'),
    'S-403': ('/var/lib/ala-runtime/configs', r'[0-9a-f]{64}\.json'),
    'S-405': ('/var/lib/ala-runtime/display-reset.json', None),
    'S-504': ('/var/lib/ala/display-onboarding.json', None),
    'S-404': ('/var/lib/ala-runtime/display-onboarding.json', None),
    'S-406': ('/var/lib/ala-runtime/screen-coverage.json', None),
    'S-508': ('/var/lib/ala/monitor-layout',
              r'(?:profile|current|restore-status)\.json|[0-9a-f]{32}-decision\.json|decision\.lock'),
    'S-510': ('/var/lib/ala/frontend', r'state\.json|worker\.lock'),
}
SCREEN_ITEMS = {'S-116', 'S-117', 'S-118', 'S-120', 'S-121', 'S-122', 'S-123', 'S-402', 'S-403', 'S-404',
                'S-405', 'S-406', 'S-504', 'S-505', 'S-506', 'S-508'}
RUN = re.compile(r'[0-9]{8}T[0-9]{6}Z-[a-f0-9]{8}')
VERSION = re.compile(r'\d+\.\d+\.\d+(?:rc\d+)?')
USER = re.compile(r'[a-zA-Z_][a-zA-Z0-9_.-]{0,63}')
STOPPED = {'inactive', 'failed'}
LIMIT = 1024 * 1024
ERRORS = (OSError, ValueError, RuntimeError, KeyError, TypeError, AttributeError)


class Stop(Exception):
    """사람에게 보여 줄 중단 이유."""


class Abort(Stop):
    """조건이 맞지 않음. 변경 전이면 아무것도 바꾸지 않는다."""


class Failed(Stop):
    """변경 도중 실패."""


class Held(Stop):
    """화면 계정에 연결할 수 없어 보류."""


class Busy(Stop):
    """상시 등록 service가 실행 중. 잠금을 놓고 다시 시도한다."""
    def __init__(self, names, *, timers_off=False):
        super().__init__(', '.join(names))
        self.timers_off = timers_off


class Refused(Exception):
    """링크·소유자·종류가 예상과 다른 경로."""


# --- 파일 접근 ---------------------------------------------------------------

@dataclass(frozen=True)
class File:
    data: bytes
    dev: int
    ino: int
    mode: int
    uid: int
    gid: int

    @property
    def digest(self):
        return hashlib.sha256(self.data).hexdigest()


class Files:
    """경로를 한 단계씩 열어 심볼릭 링크를 따라가지 않는다.

    home이 없으면 관리자 경로다. 모든 단계가 owner 소유이고 다른 사용자가 쓸 수 없어야 한다.
    home이 있으면 그 계정의 홈이다. 홈 아래는 모두 그 계정 소유여야 한다.
    """
    def __init__(self, root, owner, home=None):
        self.root, self.owner = Path(root), owner
        self.home = None if home is None else self._parts(home)

    @staticmethod
    def _parts(path):
        path = str(path)
        parts = path.split('/')[1:]
        if not path.startswith('/') or not parts or any(p in ('', '.', '..') for p in parts):
            raise Refused(f'허용하지 않는 경로 형식: {path}')
        return parts

    def _check(self, info, depth, label, *, directory):
        wanted = stat.S_ISDIR if directory else stat.S_ISREG
        if not wanted(info.st_mode):
            raise Refused(f'예상과 다른 종류: {label}')
        if self.home is not None and depth <= len(self.home):
            owners = {0, self.owner}
        else:
            owners = {self.owner}
        if info.st_uid not in owners:
            raise Refused(f'예상과 다른 소유자: {label}')
        if self.home is None and info.st_mode & 0o022:
            raise Refused(f'다른 사용자가 쓸 수 있는 경로: {label}')

    def _directory(self, parts):
        """열린 디렉터리 fd. 없으면 None."""
        fd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY)
        try:
            for depth, part in enumerate(parts, 1):
                label = '/' + '/'.join(parts[:depth])
                try:
                    info = os.stat(part, dir_fd=fd, follow_symlinks=False)
                except FileNotFoundError:
                    os.close(fd)
                    return None
                if stat.S_ISLNK(info.st_mode):
                    raise Refused(f'심볼릭 링크: {label}')
                self._check(info, depth, label, directory=True)
                child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                os.close(fd)
                fd = child
                self._check(os.fstat(fd), depth, label, directory=True)
        except BaseException:
            os.close(fd)
            raise
        return fd

    @contextmanager
    def _parent(self, path):
        parts = self._parts(path)
        if self.home is not None and parts[:len(self.home)] != self.home:
            raise Refused('홈 밖의 경로')
        fd = self._directory(parts[:-1])
        try:
            yield fd, parts[-1]
        finally:
            if fd is not None:
                os.close(fd)

    def lstat(self, path):
        with self._parent(path) as (fd, name):
            if fd is None:
                return None
            try:
                return os.stat(name, dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                return None

    def _load(self, fd, name, path):
        try:
            info = os.stat(name, dir_fd=fd, follow_symlinks=False)
        except FileNotFoundError:
            return None
        if stat.S_ISLNK(info.st_mode):
            raise Refused(f'심볼릭 링크: {path}')
        depth = len(self._parts(path))
        self._check(info, depth, path, directory=False)
        handle = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
        with os.fdopen(handle, 'rb') as stream:
            info = os.fstat(stream.fileno())
            self._check(info, depth, path, directory=False)
            data = stream.read(LIMIT + 1)
        if len(data) > LIMIT:
            raise Refused(f'예상보다 큰 파일: {path}')
        return File(data, info.st_dev, info.st_ino, stat.S_IMODE(info.st_mode), info.st_uid, info.st_gid)

    def read(self, path):
        with self._parent(path) as (fd, name):
            return None if fd is None else self._load(fd, name, path)

    def link(self, path):
        """심볼릭 링크의 대상. 없으면 None, 링크가 아니면 거부."""
        with self._parent(path) as (fd, name):
            if fd is None:
                return None
            try:
                info = os.stat(name, dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                return None
            if not stat.S_ISLNK(info.st_mode) or info.st_uid != self.owner:
                raise Refused(f'예상한 링크가 아님: {path}')
            return os.readlink(name, dir_fd=fd)

    def names(self, path):
        fd = self._directory(self._parts(path))
        if fd is None:
            return None
        try:
            return sorted(os.listdir(fd))
        finally:
            os.close(fd)

    def _same(self, fd, name, path, expected):
        if fd is None or self._load(fd, name, path) != expected:
            raise Refused(f'확인한 뒤 내용이 바뀜: {path}')

    def remove(self, path, expected):
        with self._parent(path) as (fd, name):
            self._same(fd, name, path, expected)
            os.unlink(name, dir_fd=fd)
            os.fsync(fd)

    def _write(self, fd, name, data, mode, *, uid=None, gid=None, before=None):
        temporary = '.ala-dev-reset-' + uuid.uuid4().hex
        handle = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
        try:
            with os.fdopen(handle, 'wb') as stream:
                stream.write(data)
                stream.flush()
                if uid is not None:
                    created = os.fstat(stream.fileno())
                    if (created.st_uid, created.st_gid) != (uid, gid):
                        os.fchown(stream.fileno(), uid, gid)
                os.fchmod(stream.fileno(), mode)
                os.fsync(stream.fileno())
            if before is not None:
                before()
            os.rename(temporary, name, src_dir_fd=fd, dst_dir_fd=fd)
        except BaseException:
            os.unlink(temporary, dir_fd=fd)
            raise
        os.fsync(fd)

    def replace(self, path, data, expected):
        with self._parent(path) as (fd, name):
            self._same(fd, name, path, expected)
            self._write(fd, name, data, expected.mode, uid=expected.uid, gid=expected.gid,
                        before=lambda: self._same(fd, name, path, expected))

    def create(self, path, data):
        """보관 위치에만 쓴다. 이름은 매번 새로 만든다."""
        with self._parent(path) as (fd, name):
            if fd is None or self.lstat(path) is not None:
                raise Refused(f'보관 파일을 새로 만들 수 없음: {path}')
            self._write(fd, name, data, 0o600)

    def mkdir(self, path, *, exist_ok=False):
        with self._parent(path) as (fd, name):
            if fd is None:
                raise Refused(f'상위 디렉터리가 없음: {path}')
            try:
                os.mkdir(name, 0o700, dir_fd=fd)
                os.fsync(fd)
            except FileExistsError:
                if not exist_ok:
                    raise
            info = os.stat(name, dir_fd=fd, follow_symlinks=False)
            self._check(info, len(self._parts(path)), path, directory=True)
            if stat.S_IMODE(info.st_mode) != 0o700:
                raise Refused(f'보관 위치의 권한이 0700이 아님: {path}')

    def rmdir_if_empty(self, path):
        with self._parent(path) as (fd, name):
            if fd is None or self.names(path):
                return False
            os.rmdir(name, dir_fd=fd)
            os.fsync(fd)
            return True

    def move(self, source, target):
        """한 번의 이름 변경. 다른 볼륨이면 실패하고 원본을 그대로 둔다."""
        with self._parent(source) as (old, old_name), self._parent(target) as (new, new_name):
            if old is None or new is None or self.lstat(target) is not None:
                raise Refused(f'보관 위치로 옮길 수 없음: {source}')
            info = os.stat(old_name, dir_fd=old, follow_symlinks=False)
            self._check(info, len(self._parts(source)), source, directory=stat.S_ISDIR(info.st_mode))
            os.rename(old_name, new_name, src_dir_fd=old, dst_dir_fd=new)
            os.fsync(new)
            os.fsync(old)

    def chmod(self, path, mode):
        with self._parent(path) as (fd, name):
            if fd is None or self._load(fd, name, path) is None:
                raise Refused(f'파일이 없음: {path}')
            handle = os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=fd)
            try:
                os.fchmod(handle, mode)
            finally:
                os.close(handle)


@dataclass(frozen=True)
class Account:
    name: str
    uid: int
    gid: int
    home: str


class Home:
    """계정 권한으로 낮춘 자식 프로세스에서만 홈의 파일을 다룬다."""
    def __init__(self, root, account):
        self.account = account
        self.files = Files(root, account.uid, account.home)

    def path(self, name):
        return self.account.home + '/' + name

    def _run(self, action):
        reader, writer = os.pipe()
        child = os.fork()
        if child == 0:
            code = 1
            try:
                os.close(reader)
                if os.geteuid() == 0 and self.account.uid != 0:
                    os.initgroups(self.account.name, self.account.gid)
                    os.setgid(self.account.gid)
                    os.setuid(self.account.uid)
                try:
                    answer = {'ok': action()}
                except Refused as exc:
                    answer = {'refused': str(exc)}
                except Exception as exc:
                    answer = {'error': f'{type(exc).__name__}: {getattr(exc, "strerror", None) or exc}'}
                with os.fdopen(writer, 'w') as stream:
                    json.dump(answer, stream)
                code = 0
            finally:
                os._exit(code)
        os.close(writer)
        with os.fdopen(reader) as stream:
            text = stream.read(4 * LIMIT)
        _, status = os.waitpid(child, 0)
        try:
            answer = json.loads(text)
        except ValueError:
            answer = {}
        if status or not isinstance(answer, dict):
            raise OSError('계정 권한의 파일 작업이 응답하지 않았습니다.')
        if 'refused' in answer:
            raise Refused(answer['refused'])
        if 'ok' not in answer:
            raise OSError(answer.get('error', '계정 권한의 파일 작업 실패'))
        return answer['ok']

    def read(self, name):
        def action():
            value = self.files.read(self.path(name))
            return value and {**value.__dict__, 'data': base64.b64encode(value.data).decode()}
        value = self._run(action)
        return value and File(**{**value, 'data': base64.b64decode(value['data'])})

    def obstacle(self, name, gid=None):
        """계정 권한으로 바꿀 수 없는 이유. gid는 내용을 바꾼 뒤에도 지켜야 할 그룹이다."""
        def action():
            with self.files._parent(self.path(name)) as (fd, _):
                if fd is None or not os.access('.', os.W_OK | os.X_OK, dir_fd=fd):
                    return '계정이 파일이 있는 디렉터리에 쓸 수 없음'
            if gid is not None and os.geteuid() != 0 and gid not in (os.getegid(), *os.getgroups()):
                return '계정이 속하지 않은 그룹의 파일이라 그룹을 유지할 수 없음'
            return None
        return self._run(action)

    def remove(self, name, expected):
        self._run(lambda: self.files.remove(self.path(name), expected))

    def replace(self, name, data, expected):
        self._run(lambda: self.files.replace(self.path(name), data, expected))


# --- 내용 판별 (입출력 없음) ----------------------------------------------------

def _find_block(data, originals):
    for block in originals:
        start = data.find(block)
        while start >= 0:
            end = start + len(block)
            if (start == 0 or data[start - 1:start] == b'\n') and data[end:end + 1] in (b'', b'\n'):
                return start, min(end + 1, len(data))
            start = data.find(block, start + 1)
    raise Refused('ala가 넣은 구문이 원문과 다름')


def strip_bashrc(data, originals):
    """(새 내용, 제거한 번호). 구문이 하나라도 원문과 다르면 거부한다."""
    lines = data.split(b'\n')
    count = {label: lines.count(mark) for label, mark in (
        ('HOOK', b'# server-bash managed hook'), ('BLE_LOAD', b'# ala bash-assist load'),
        ('BLE_ATTACH', b'# ala bash-assist attach'))}
    found = [i for i, labels in (('S-206', ('HOOK',)), ('S-207', ('BLE_LOAD', 'BLE_ATTACH')))
             if any(count[label] for label in labels)]
    if not found:
        return data, []
    try:
        wanted = (['BLE_LOAD', 'BLE_ATTACH'] if 'S-207' in found else []) + (['HOOK'] if 'S-206' in found else [])
        if any(count[label] != 1 for label in wanted):
            raise Refused('ala가 넣은 구문의 표식 개수가 다름')
        for label in wanted:
            start, end = _find_block(data, originals[label])
            before, after = data[:start], data[end:]
            if label == 'BLE_LOAD':
                after = after[1:] if after.startswith(b'\n') else after
            elif before.endswith(b'\n'):
                before = before[:-1]
                if before and after and not before.endswith(b'\n'):
                    before += b'\n'  # 뒤에 추가된 사용자 줄이 앞줄에 붙지 않게 한다.
            data = before + after
    except Refused as exc:
        exc.found = found
        raise
    return data, found


def strip_gdm(text, marker):
    """(새 내용, 표식 있음, 자동 로그인 켜짐)."""
    section, daemons, marks, seen, output, enabled = None, 0, 0, [], [], False
    for line in text.split('\n'):
        header = re.fullmatch(r'\s*\[([^]]+)\]\s*(?:[#;].*)?', line)
        key = re.match(r'\s*(AutomaticLoginEnable|AutomaticLogin)\s*=\s*(.*)', line)
        if header:
            section = header[1].strip()
            daemons += section == 'daemon'
        elif line.strip() == marker:
            marks += 1
            if section != 'daemon':
                raise Refused('GDM 표식이 [daemon] 밖에 있음')
            continue
        elif key and section == 'daemon':
            seen.append(key[1])
            enabled |= key[1] == 'AutomaticLoginEnable' and key[2].strip().lower() == 'true'
            continue
        output.append(line)
    if not marks:
        return text, False, enabled
    if marks != 1 or daemons != 1 or len(set(seen)) != len(seen):
        raise Refused('GDM 설정에 중복된 구역·키·표식이 있음')
    return '\n'.join(output), True, enabled


def heredoc(source, label):
    found = re.search(rb"<<'?" + label.encode() + rb"'?\n(.*?)\n" + label.encode() + rb'(?:\n|$)', source, re.S)
    return None if found is None else found[1] + b'\n'


# --- 조사 결과 -----------------------------------------------------------------

@dataclass(frozen=True)
class Item:
    id: str
    target: str
    action: str            # 바꿀 일. 남길 항목이면 이유.
    state: str = 'change'  # change 또는 left
    digest: str = ''


@dataclass
class Survey:
    accounts: list
    sessions: dict
    items: list
    notes: list = field(default_factory=list)

    @property
    def changes(self):
        return [i for i in self.items if i.state == 'change']

    @property
    def left(self):
        return [i for i in self.items if i.state == 'left']

    @property
    def waiting(self):
        """연결할 수 없어 되돌리지 못하는 계정 이름."""
        return sorted({a.name for a in self.accounts if a.uid and self.sessions.get(a.name) is None
                       and any(i.id in ('S-202', 'S-203') and i.target.startswith(a.name + ' ') for i in self.changes)})

    def plan_id(self, version):
        value = [version, sorted(a.name for a in self.accounts),
                 sorted([i.id, i.target, i.action, i.state, i.digest] for i in self.items)]
        return hashlib.sha256(json.dumps(value, ensure_ascii=False).encode()).hexdigest()[:16]


class Reset:
    def __init__(self, paths, host, *, user=None, sleep=time.sleep, out=print):
        from ala.system import Host
        if paths.root != Path('/') and type(host) is Host:
            raise Abort('대체 경로에서 실제 장비 명령을 실행하지 않습니다.')
        self.paths, self.host, self.user, self.sleep, self.out = paths, host, user, sleep, out
        self.owner = 0 if paths.root == Path('/') else os.geteuid()
        self.files = Files(paths.root, self.owner)
        self.run_dir, self.counter, self.done, self.timers_off, self.before = None, 0, 0, False, None
        self.finished = []
        from ala import (auto_update, display, display_onboarding, display_reset, monitor_profiles,
                         screen_coverage, screen_swap, setup_preview)
        # 번호: (unit 이름, 표식, 부팅 때 service도 등록하는지)
        self.system_units = {
            'S-120': ('ala-display-onboarding', display_onboarding.MARKER, False),
            'S-121': ('ala-screen-swap-recover', screen_swap.MARKER, True),
            'S-122': ('ala-display-reset-recover', display_reset.MARKER, True),
            'S-123': ('ala-monitor-profile', monitor_profiles.MARKER, False),
            'S-124': ('ala-frontend', auto_update.MARKER, False),
            'S-125': ('ala-runtime-nightly', auto_update.MARKER, False),
            'S-126': ('ala-cli-update', auto_update.MARKER, False),
        }
        # 멈추는 순서이기도 하다.
        self.user_units = {
            'S-117': (re.compile(r'ala-screen-coverage\.service'), screen_coverage.MARKER, 75),
            'S-118': (re.compile(r'ala-setup-preview\.service'), setup_preview.MARKER, 45),
            'S-116': (re.compile(r'ala-chrome(?:@[a-z][a-z0-9_-]{0,31})?\.service'), display.UNIT_MARKER, 45),
        }
        self.gdm_marker, self.desktop_marker = display.MARKER, display.DESKTOP_MARKER

    # 외부 명령 ------------------------------------------------------------------

    def ask(self, argv, *, timeout=15):
        """조회. 실패하면 중단한다."""
        result = self.host.run(argv, timeout=timeout)
        if result.returncode:
            raise Abort(f'조회 실패(종료 {result.returncode}): {" ".join(argv[:3])}')
        return result.stdout

    def change(self, argv, *, timeout=60):
        self.done += 1  # 실패한 명령도 일부를 바꿨을 수 있다.
        result = self.host.run(argv, timeout=timeout)
        if result.returncode:
            raise Failed(f'명령 실패(종료 {result.returncode}): {" ".join(argv)}')

    def as_account(self, account, argv, *, runtime=None):
        environment = ['HOME=' + account.home, 'PATH=/usr/sbin:/usr/bin:/sbin:/bin', 'LANG=C.UTF-8',
                       'XDG_CURRENT_DESKTOP=GNOME']
        if runtime:
            environment += ['XDG_RUNTIME_DIR=' + runtime, f'DBUS_SESSION_BUS_ADDRESS=unix:path={runtime}/bus']
        return ['runuser', '-u', account.name, '--', 'env', '-i', *environment, *argv]

    def unit(self, name, account=None, runtime=None):
        argv = ['systemctl', *(['--user'] if account else []), 'show', name, '--property=LoadState',
                '--property=ActiveState', '--property=Result', '--property=FragmentPath']
        text = self.ask(self.as_account(account, argv, runtime=runtime) if account else argv)
        value = dict(line.split('=', 1) for line in text.splitlines() if '=' in line)
        if not value.get('ActiveState') or not value.get('LoadState'):
            raise Abort(f'서비스 상태를 확인하지 못했습니다: {name}')
        return value

    def unit_list(self, account=None, runtime=None):
        argv = ['systemctl', *(['--user'] if account else []), 'list-units', '--all', '--plain', '--no-legend',
                '--no-pager', '--type=service']
        text = self.ask(self.as_account(account, argv, runtime=runtime) if account else argv)
        rows = [line.split() for line in text.splitlines() if line.strip()]
        if any(len(row) < 4 for row in rows):
            raise Abort('서비스 목록의 형식을 확인하지 못했습니다.')
        return {row[0]: row[2] for row in rows}

    # 계정과 세션 -----------------------------------------------------------------

    def account(self, name):
        result = self.host.run(['getent', 'passwd', name])
        if result.returncode == 2:
            return None
        fields = result.stdout.strip().split(':')
        if result.returncode or len(fields) != 7 or fields[0] != name:
            raise Abort(f'계정을 조회하지 못했습니다: {name}')
        account = Account(name, int(fields[2]), int(fields[3]), fields[5])
        if (account.uid == 0) != (name == 'root'):
            raise Abort(f'일반 사용자 계정이 아닙니다: {name}')
        Files._parts(account.home)
        return account

    def find_accounts(self, notes):
        names = {}
        config = self.read_json(CONFIG, 'S-401')
        if config is not None:
            names[config.get('user')] = '현재 구성'
        for run in self.files.names('/var/lib/ala/runs') or []:
            if not RUN.fullmatch(run):
                continue
            base = '/var/lib/ala/runs/' + run
            if self.files.names(base) is None:
                raise Abort(f'실행 기록을 확인하지 못했습니다: {base}')
            if self.files.lstat(base + '/result.json') is None:
                self.need_never_started(run, base)
                notes.append(f'접수 중 중단되어 실행된 적 없는 기록(정리하지 않음): {base}')
                continue
            config = self.read_json(base + '/config.json', 'S-501')
            if config is None:
                raise Abort(f'S-501 실행 기록 폴더에 config.json이 없어 이전 화면 계정을 확인할 수 없습니다: {base}')
            names.setdefault(config.get('user'), '이전 실행 기록')
        for value in self.archives():
            for name in value['accounts']:
                names.setdefault(name, '이전 원복 기록')
        if self.user is not None:
            names[self.user] = '--user'
        names.pop('', None)
        accounts = []
        for name, source in sorted(names.items(), key=lambda pair: str(pair[0])):
            if not isinstance(name, str) or not USER.fullmatch(name) or name == 'root':
                raise Abort(f'화면 계정 이름을 확인하지 못했습니다({source}).')
            account = self.account(name)
            if account is not None:
                accounts.append(account)
            elif source in ('현재 구성', '--user'):
                raise Abort(f'화면 계정이 이 장비에 없습니다: {name}')
            else:
                notes.append(f'이전 화면 계정 {name}은 더 이상 없어 확인하지 않음')
        root = self.account('root')
        if root is None:
            raise Abort('root 계정을 조회하지 못했습니다.')
        return [*accounts, root]

    def need_never_started(self, run, base):
        """result.json이 없는 폴더는 설치된 ala의 판정을 따른다. 버전 번호로 나누지 않는다."""
        from ala.jobs import JobStore
        try:
            state = JobStore(self.paths, self.host).load(run).get('state')
        except ERRORS:
            state = None
        if state != 'interrupted':
            raise Abort(f'실행 기록 폴더에 result.json이 없습니다: {base}\n'
                        '접수 도중 중단된 기록이며, 설치된 ala가 읽지 못합니다(D-07). 이 도구는 정리하지 않습니다. '
                        '폴더를 옮기거나 지우는 일은 별도 승인이 필요한 수동 작업입니다.')

    def session(self, account):
        """사용자 systemd에 연결할 runtime 경로. 로그인하지 않았으면 None."""
        state = self.unit(f'user@{account.uid}.service')['ActiveState']
        if state in STOPPED:
            return None
        runtime = f'/run/user/{account.uid}'
        if state != 'active' or not self.paths.at(runtime + '/bus').exists():
            raise Abort(f'{account.name} 계정의 사용자 systemd가 실행 중이지만 연결할 수 없습니다. 잠시 뒤 다시 실행하세요.')
        self.ask(self.as_account(account, ['systemctl', '--user', 'show', '--property=Version'], runtime=runtime))
        return runtime

    # 기록 읽기 ------------------------------------------------------------------

    def read_json(self, path, label):
        try:
            value = self.files.read(path)
            if value is None:
                return None
            value = json.loads(value.data)
            if not isinstance(value, dict):
                raise ValueError('JSON object가 아님')
            return value
        except (Refused, OSError, ValueError) as exc:
            raise Abort(f'{label} 기록을 확인하지 못했습니다: {path} ({exc})') from None

    def archives(self):
        """이전 원복의 계획. 저장 전에 멈춘 폴더에는 계획이 없고, 그때는 바뀐 것도 없다."""
        result = []
        for name in self.files.names(ARCHIVE) or []:
            if RUN.fullmatch(name):
                value = self.read_json(f'{ARCHIVE}/{name}/plan.json', '이전 원복')
                if value is not None:
                    if not isinstance(value.get('accounts'), list) or not isinstance(value.get('items'), list):
                        raise Abort(f'이전 원복 기록을 확인하지 못했습니다: {ARCHIVE}/{name}/plan.json')
                    result.append(value)
        return result

    def records(self):
        names = self.files.names(ARCHIVE + '/records') or []
        return [self.read_json(f'{ARCHIVE}/records/{name}', 'record') for name in names
                if name.endswith('.json') and RUN.fullmatch(name[:-5])]

    def check_versions(self):
        from ala import __version__
        from ala.update import installed_version
        try:
            version = installed_version(self.paths)
        except ERRORS as exc:
            raise Abort(f'설치된 ala 버전을 확인하지 못했습니다: {exc}') from None
        if version not in SUPPORTED_VERSIONS or __version__ != version:
            raise Abort(f'이 도구가 검증한 ala 버전이 아닙니다: {version}. 지원: {", ".join(SUPPORTED_VERSIONS)}')
        return version

    def check_operations(self):
        """진행 중이거나 미완료인 작업이 있으면 중단한다. 대신 복구하지 않는다."""
        from ala import (auto_update, display_onboarding, display_reset, monitor_change, monitor_profiles,
                         screen_coverage, screen_swap)
        from ala.config import Config
        from ala.jobs import JobStore
        from ala.runtime import RuntimeStore
        from ala.update import ACTIVE, UpdateStore, status as update_status
        paths, host = self.paths, self.host

        def read(label, action):
            try:
                return action()
            except Stop:
                raise
            except (Refused, *ERRORS) as exc:
                raise Abort(f'{label} 기록을 확인하지 못해 중단합니다: {exc}') from None

        def layout():
            store = monitor_change.Store(paths, host)
            value = store.load()
            if value and value['state'] not in monitor_change.TERMINAL:
                raise Abort('S-508 모니터 배치 확인 또는 복구가 남아 있습니다.\n'
                            '`ala display trial-status`로 작업 ID를 확인하고 '
                            '`ala display recover --operation-id <ID>`를 실행하세요. '
                            '이 상태에서는 `ala chrome stop`도 거부됩니다(D-08).\n'
                            '복구가 계속 실패하면 D-01입니다. GNOME 설정에서 시험 직전 배치로 맞춘 뒤 다시 복구하세요.')
            if value:
                store.decision(value['operation_id'])
            profiles = monitor_profiles.Profiles(paths, host)
            profiles.read()
            profiles.attempt()

        def resets():
            store = display_reset.Store(paths, host)
            fence = display_reset.read_fence(paths)
            if store.pending() or (fence and fence['pending']):
                raise Abort('S-506·S-405 DID 전체 초기화 또는 복구가 끝나지 않았습니다.\n'
                            'ala의 화면 관리에서 **초기화 작업 복구**를 먼저 끝내세요(멈춰 있으면 D-06).')

        def swaps():
            if screen_swap.Store(paths, host).pending():
                raise Abort('S-505 화면 교환 또는 복구가 끝나지 않았습니다. ala의 화면 관리에서 먼저 끝내세요.')

        def targets():
            store = RuntimeStore(paths, host)
            if any(state and store.active(state) for state in store.selections(include_retired=True)):
                raise Abort('S-402 화면 적용·갱신 작업이 진행 중입니다. 완료 뒤 다시 실행하세요.')

        def jobs():
            if any(row.get('state') in {'queued', 'running'} for row in JobStore(paths, host).list()):
                raise Abort('S-501 설치 작업이 진행 중이거나 상태를 알 수 없습니다. 완료 뒤 다시 실행하세요.')

        def updates():
            value = UpdateStore(paths, host).latest()
            if value and value['state'] in ACTIVE and update_status(paths, host)['state'] in ACTIVE | {'unknown'}:
                raise Abort('S-503 ala 갱신이 진행 중이거나 상태를 알 수 없습니다. 완료 뒤 다시 실행하세요.')

        read('S-507·S-508 모니터 배치', layout)
        read('S-506·S-405 DID 초기화', resets)
        read('S-505 화면 교환', swaps)
        read('S-402·S-403 화면 선택', targets)
        read('S-501 실행', jobs)
        read('S-503 갱신', updates)
        # 빈 구성을 넘기면 형식만 검사하고 현재 구성과 비교하지 않는다.
        read('S-504 초기 준비', lambda: display_onboarding._load(paths, host))
        read('S-404 로그인 보호', lambda: display_onboarding.pending_for_user(Config(), paths))
        read('S-406 대기 안내', lambda: screen_coverage.enabled(Config(), paths))
        read('S-509 자동 운영', lambda: auto_update._load(paths))
        if self.files.lstat(CONFIG) is not None:
            read('S-401 구성', lambda: (self.files.read(CONFIG), Config.load(paths.config)))
        known = {f'{name}.service' for name, _, _ in self.system_units.values()}
        running = [name for name, state in self.unit_list().items()
                   if name.startswith('ala-') and name not in known and state not in STOPPED]
        if running:
            raise Abort('S-802 일회성 작업이 실행 중입니다. 완료 뒤 다시 실행하세요: ' + ', '.join(sorted(running)))

    def originals(self, script, label):
        """설치된 모든 버전의 원문. 실행하지 않고 데이터로만 읽는다."""
        result = []
        for name in self.files.names(RELEASES) or []:
            if VERSION.fullmatch(name):
                source = self.files.read(f'{RELEASES}/{name}/scripts/rocky-linux/{script}')
                text = source and heredoc(source.data, label)
                if text and text not in result:
                    result.append(text)
        return result

    def extension_originals(self, name):
        from ala.monitors import UUID
        found = [self.files.read(f'{RELEASES}/{v}/assets/gnome-extension/{UUID}/{name}')
                 for v in self.files.names(RELEASES) or [] if VERSION.fullmatch(v)]
        return [value.data for value in found if value]

    # 항목별 판별 -----------------------------------------------------------------

    def look_system_units(self):
        items = []
        for number, (base, marker, boot) in self.system_units.items():
            for suffix in ('.timer', '.service'):
                name = base + suffix
                path = f'{SYSTEM_UNITS}/{name}'
                value = self.strict_read(path, number)
                if value:
                    self.need_marker(value, marker, path, number)
                    items.append(Item(number, path, '등록 해제 후 삭제', digest=value.digest))
                elif self.stale(self.unit(name), path):
                    items.append(Item(number, path, 'systemd 다시 읽기'))
                elif self.wants(name):
                    items.append(Item(number, self.wants(name), 'unit 파일 없이 등록 링크만 남음', 'left'))
        return items

    @staticmethod
    def stale(value, path):
        return value['LoadState'] == 'loaded' and value.get('FragmentPath') == path

    def wants(self, name):
        parent = 'timers' if name.endswith('.timer') else 'graphical'
        path = f'{SYSTEM_UNITS}/{parent}.target.wants/{name}'
        try:
            return path if self.files.link(path) is not None else None
        except Refused as exc:
            raise Abort(f'등록 링크를 확인하지 못했습니다: {exc}') from None

    def strict_read(self, path, number, files=None):
        """판별에 실패하면 전체를 중단하는 항목."""
        try:
            return (files or self.files).read(path)
        except (Refused, OSError) as exc:
            raise Abort(f'{number} 파일을 확인하지 못해 중단합니다: {exc}') from None

    @staticmethod
    def need_marker(value, marker, path, number):
        if marker.encode() not in value.data.split(b'\n'):
            raise Abort(f'{number} ala 표식이 없는 동명 파일이 있어 중단합니다: {path}')

    def user_unit_files(self):
        """번호별 {이름: 파일}."""
        result = {number: {} for number in self.user_units}
        for name in self.files.names(USER_UNITS) or []:
            for number, (pattern, marker, _) in self.user_units.items():
                if pattern.fullmatch(name):
                    path = f'{USER_UNITS}/{name}'
                    value = self.strict_read(path, number)
                    self.need_marker(value, marker, path, number)
                    result[number][name] = value
        return result

    def leftovers(self, account, runtime, files):
        """파일은 없는데 사용자 systemd에 남은 화면 서비스."""
        result = []
        for name, active in self.unit_list(account, runtime).items():
            for number, (pattern, _, _) in self.user_units.items():
                if pattern.fullmatch(name) and name not in files[number]:
                    value = self.unit(name, account, runtime)
                    if active != 'inactive' or self.stale(value, f'{USER_UNITS}/{name}'):
                        result.append((number, name))
        return result

    def look_user_units(self, accounts, sessions):
        files = self.user_unit_files()
        items = [Item(number, f'{USER_UNITS}/{name}', '중지 후 삭제', digest=value.digest)
                 for number, values in files.items() for name, value in values.items()]
        for account in accounts:
            if sessions.get(account.name):
                items += [Item(number, f'{account.name} {name}', '남은 실행 상태 정리')
                          for number, name in self.leftovers(account, sessions[account.name], files)]
        return items

    def look_autostart(self, account):
        value = self.strict_read(DESKTOP, 'S-201', self.home(account))
        if value is None:
            return []
        self.need_marker(value, self.desktop_marker, f'{account.name} {DESKTOP}', 'S-201')
        reason = self.home(account).obstacle(DESKTOP)
        if reason:
            raise Abort(f'S-201 파일을 지울 수 없어 중단합니다: {account.name} ~/{DESKTOP} ({reason})')
        return [Item('S-201', f'{account.name} ~/{DESKTOP}', '삭제', digest=value.digest)]

    def home(self, account):
        return Home(self.paths.root, account)

    def extensions(self, account, runtime):
        text = self.ask(self.as_account(account, ['gsettings', 'get', 'org.gnome.shell', 'enabled-extensions'],
                                        runtime=runtime)).strip()
        try:
            values = ast.literal_eval(text.removeprefix('@as '))
            if not isinstance(values, list) or any(not isinstance(v, str) for v in values):
                raise ValueError()
        except (ValueError, SyntaxError):
            raise Abort(f'S-203 GNOME 확장 목록을 읽지 못했습니다: {account.name}') from None
        return values

    def look_desktop(self, account, runtime):
        from ala.display import WORKSPACE_SETTINGS
        from ala.monitors import UUID
        items = []
        if UUID in self.extensions(account, runtime):
            items.append(Item('S-203', f'{account.name} enabled-extensions', '목록에서 ala 확장만 제거'))
        for schema, key, expected in WORKSPACE_SETTINGS:
            # gsettings get은 기본값도 돌려준다. mutter의 기본값이 ala 값과 같은 환경이 있어
            # 사용자가 저장한 값인지 dconf로 확인한다. -d는 사용자 값을 뺀 값이다.
            path = '/' + schema.replace('.', '/') + '/' + key
            stored, default = (self.ask(self.as_account(account, argv, runtime=runtime)).strip()
                               for argv in (['dconf', 'read', path], ['dconf', 'read', '-d', path]))
            if stored == expected and default != expected:
                items.append(Item('S-202', f'{account.name} {schema} {key}', '키만 초기화'))
        if runtime:
            for item in items:
                schema, key = ('org.gnome.shell', 'enabled-extensions') if item.id == 'S-203' else item.target.split(' ')[1:]
                if self.ask(self.as_account(account, ['gsettings', 'writable', schema, key], runtime=runtime)).strip() != 'true':
                    raise Abort(f'{item.id} 외부 정책이 잠가서 바꿀 수 없습니다: {item.target}')
        return items

    def look_whole(self, number, path, script, label):
        try:
            value = self.files.read(path)
            if value is None:
                return None
            if value.data in self.originals(script, label):
                return Item(number, path, '삭제', digest=value.digest)
            return Item(number, path, '설치된 어떤 버전의 원문과도 다름', 'left', value.digest)
        except (Refused, OSError) as exc:
            return Item(number, path, str(exc), 'left')

    def policies(self):
        """숨김 파일을 뺀 정책 파일의 경로."""
        result = []
        def walk(directory):
            for name in self.files.names(directory) or []:
                path = f'{directory}/{name}'
                if name.startswith('.'):
                    continue
                if stat.S_ISDIR(self.files.lstat(path).st_mode):
                    walk(path)
                else:
                    result.append(path)
        walk(POLICY)
        return result

    def policy_stale(self):
        database = self.files.lstat(POLICY_DB)
        sources = [info for info in map(self.files.lstat, (POLICY, POLICY + '/locks')) if info]
        return database is None or any(info.st_mtime_ns > database.st_mtime_ns for info in sources)

    def database_modes(self):
        """ala의 것이 아닌 dconf DB의 권한."""
        directory = POLICY_DB.rsplit('/', 1)[0]
        found = {f'{directory}/{name}': self.files.lstat(f'{directory}/{name}') for name in self.files.names(directory) or []}
        return {path: stat.S_IMODE(info.st_mode) for path, info in found.items()
                if info and stat.S_ISREG(info.st_mode) and path != POLICY_DB}

    def look_policy(self):
        items = [item for row in WHOLE_FILES if (item := self.look_whole(*row))]
        removing = {item.target for item in items if item.state == 'change' and item.target.startswith(POLICY)}
        try:
            profile, database = self.files.read(PROFILE), self.files.lstat(POLICY_DB)
            lines = profile.data.split(b'\n') if profile else []
            exact = PROFILE_LINE in lines
            similar = any(line.strip() == PROFILE_LINE and line != PROFILE_LINE for line in lines)
            remaining = [path for path in self.policies() if path not in removing]
            if remaining:
                reason = '다른 정책이 남아 있어 유지: ' + ', '.join(remaining)
                if exact or similar:
                    items.append(Item('S-101', PROFILE, reason, 'left'))
                if database or exact:
                    items.append(Item('S-106', POLICY_DB, reason, 'left'))
                    if removing or self.policy_stale():
                        items.append(Item('S-106', POLICY_DB, '남은 정책으로 다시 컴파일'))
            else:
                if exact:
                    items.append(Item('S-101', PROFILE, 'system-db:rocky_setup 줄만 제거', digest=profile.digest))
                if similar:
                    items.append(Item('S-101', PROFILE, '비슷하지만 정확히 같지 않은 줄', 'left'))
                if database:
                    self.files.read(POLICY_DB)
                    items.append(Item('S-106', POLICY_DB, '삭제'))
        except (Refused, OSError) as exc:
            # 정책 파일만 지우면 컴파일된 DB에는 그 정책이 남는다. 묶음을 통째로 남긴다.
            reason = f'정책 경로를 확인하지 못해 유지: {exc}'
            items = [replace(item, action=reason, state='left')
                     if item.state == 'change' and item.target.startswith(POLICY + '/') else item
                     for item in items if item.id not in ('S-101', 'S-106')]
            items += [Item('S-101', PROFILE, reason, 'left'), Item('S-106', POLICY_DB, reason, 'left')]
        return items

    def look_masks(self):
        items = []
        for name in SLEEP_TARGETS:
            path = f'{SYSTEM_UNITS}/{name}'
            try:
                target = self.files.link(path)
            except (Refused, OSError) as exc:
                items.append(Item('S-109', path, str(exc), 'left'))
                continue
            if target == '/dev/null':
                items.append(Item('S-109', path, '차단 해제'))
            elif target is not None:
                items.append(Item('S-109', path, '/dev/null이 아닌 링크', 'left'))
        return items

    def look_chrome_policy(self):
        try:
            value = self.files.read(CHROME_POLICY)
            if value is None:
                return []
            data = json.loads(value.data)
            ours = isinstance(data, dict) and set(data) <= CHROME_KEYS and all(v is False for v in data.values())
            if ours:
                return [Item('S-111', CHROME_POLICY, '삭제', digest=value.digest)]
            return [Item('S-111', CHROME_POLICY, 'ala의 세 키 외의 내용이 있음', 'left', value.digest)]
        except (Refused, OSError, ValueError) as exc:
            return [Item('S-111', CHROME_POLICY, str(exc), 'left')]

    def look_gdm(self):
        try:
            value = self.files.read(GDM)
            if value is None:
                return []
            _, marked, enabled = strip_gdm(value.data.decode('utf-8', 'surrogateescape'), self.gdm_marker)
        except (Refused, OSError) as exc:
            return [Item('S-113', GDM, str(exc), 'left')]
        if marked:
            return [Item('S-113', GDM, '표식과 자동 로그인 키만 제거', digest=value.digest)]
        return [Item('S-113', GDM, 'ala 표식이 없는 자동 로그인', 'left', value.digest)] if enabled else []

    def look_extension_files(self):
        from ala.monitors import UUID
        directory = '/usr/share/gnome-shell/extensions/' + UUID
        try:
            names = self.files.names(directory)
            if names is None:
                return []
            values = {name: self.files.read(f'{directory}/{name}') for name in names}
            unknown = [name for name, value in values.items()
                       if name not in ('metadata.json', 'extension.js') or value.data not in self.extension_originals(name)]
            if unknown:
                return [Item('S-119', directory, '설치된 버전의 원문과 다른 파일: ' + ', '.join(unknown), 'left')]
            digest = ' '.join(value.digest for value in values.values())
            return [Item('S-119', directory, '삭제', digest=digest)]
        except (Refused, OSError) as exc:
            return [Item('S-119', directory, str(exc), 'left')]

    def bash_originals(self):
        labels = (('HOOK', 'setup-bash.sh'), ('BLE_LOAD', 'setup-bash-assist.sh'), ('BLE_ATTACH', 'setup-bash-assist.sh'))
        return {label: [text.strip(b'\n') for text in self.originals(script, label)] for label, script in labels}

    def look_shell(self, account):
        items, home, target = [], self.home(account), f'{account.name} ~/.bashrc'
        try:
            value = home.read('.bashrc')
            if value:
                _, found = strip_bashrc(value.data, self.bash_originals())
                reason = home.obstacle('.bashrc', value.gid) if found else None
                items += [Item(number, target, reason or '구문만 제거', 'left' if reason else 'change', value.digest)
                          for number in found]
        except (Refused, OSError) as exc:
            items += [Item(number, target, str(exc), 'left') for number in getattr(exc, 'found', ('S-206', 'S-207'))]
        for number, name, line in USER_LINES:
            try:
                value = home.read(name)
                if value and value.data == line:
                    reason = home.obstacle(name)
                    items.append(Item(number, f'{account.name} ~/{name}', reason or '삭제',
                                      'left' if reason else 'change', value.digest))
                elif value and line.rstrip(b'\n') in value.data.split(b'\n'):
                    items.append(Item(number, f'{account.name} ~/{name}', 'ala의 한 줄 외에 다른 내용이 있음', 'left', value.digest))
            except (Refused, OSError) as exc:
                items.append(Item(number, f'{account.name} ~/{name}', str(exc), 'left'))
        return items

    def look_records(self):
        """형식과 완료 여부는 check_operations에서 ala의 검증으로 확인했다."""
        items = []
        try:
            for number, (path, pattern) in RECORDS.items():
                info = self.files.lstat(path)
                if info is None:
                    continue
                if pattern is None:
                    self.files.read(path)
                else:
                    for name in self.files.names(path):
                        child = f'{path}/{name}'
                        if number == 'S-402' and re.fullmatch(pattern, name):
                            entries = [(f'{child}/{n}', n == 'state.json') for n in self.files.names(child)]
                        else:
                            entries = [(child, bool(re.fullmatch(pattern, name)) and number != 'S-402')]
                        for entry, known in entries:
                            if not known and not re.fullmatch(TEMPORARY, entry.rsplit('/', 1)[1]):
                                raise Refused(f'알 수 없는 항목: {entry}')
                            self.files.read(entry)
                if number == 'S-508' and self.files.lstat(path + '/profile.json'):
                    items.append(Item('S-507', path + '/profile.json', 'S-508과 함께 보관 이동'))
                items.append(Item(number, path, '보관 이동'))
            automatic = self.read_json(AUTOMATIC, 'S-509')
            if automatic and automatic['enabled']:
                items.append(Item('S-509', AUTOMATIC, 'enabled만 false로'))
            config = self.files.read(CONFIG)
            if config:
                items.append(Item('S-401', CONFIG, '보관 이동(마지막)', digest=config.digest))
        except (Refused, OSError) as exc:
            raise Abort(f'ala 상태 기록을 확인하지 못해 중단합니다: {exc}') from None
        return items

    # 조사 ----------------------------------------------------------------------

    def survey(self):
        try:
            self.version = self.check_versions()
            self.check_records_first()
            self.check_operations()
            notes = []
            accounts = self.find_accounts(notes)
            people = [a for a in accounts if a.uid]
            sessions = {a.name: self.session(a) for a in people}
            items = self.look_system_units() + self.look_user_units(people, sessions)
            for account in people:
                items += self.look_autostart(account) + self.look_desktop(account, sessions[account.name])
            items += self.look_extension_files() + self.look_policy() + self.look_masks()
            items += self.look_chrome_policy() + self.look_gdm()
            for account in accounts:
                items += self.look_shell(account)
            items += self.look_records()
            if not people and any(i.id in SCREEN_ITEMS for i in items):
                raise Abort('화면 관련 항목이 남아 있지만 화면 계정을 찾지 못했습니다. '
                            '추측하지 않습니다. `--user <화면 계정>`을 지정해 다시 실행하세요.')
            notes += self.copies() + self.residue(people)
            return Survey(accounts, sessions, sorted(items, key=lambda i: (i.id, i.target, i.action)), notes)
        except Stop:
            raise
        except (Refused, *ERRORS) as exc:
            raise Abort(f'상태를 확인하지 못했습니다: {type(exc).__name__}: {exc}') from None

    def check_records_first(self):
        """D-07 폴더는 ala의 목록 조회보다 먼저 확인해야 원인을 알려 줄 수 있다."""
        self.find_accounts([])

    def copies(self):
        """덮어쓰기 전 내용이 남은 사본의 위치. 자동으로 되살리지 않는다."""
        notes, self.foreign = [], set()

        def names(directory):
            try:
                return self.files.names(directory) or []
            except (Refused, OSError) as exc:
                notes.append(f'이전 내용의 사본이 있는지 확인하지 못함: {exc}')
                return []
        for number, path, script, label in WHOLE_FILES:
            directory, name = path.rsplit('/', 1)
            originals = self.originals(script, label)
            for copy in names(directory):
                if copy.startswith(f'.{name}.backup.') and self.different(f'{directory}/{copy}', originals):
                    self.foreign.add(number)
                    notes.append(f'{number} 이전 내용의 사본: {directory}/{copy}')
        latest = None
        for copy in names('/var/lib/ala/backups'):
            path = '/var/lib/ala/backups/' + copy
            found = re.fullmatch(r'(metadata\.json|extension\.js|custom\.conf)\.([0-9]+)\.backup', copy)
            if found and found[1] != 'custom.conf':
                if self.different(path, self.extension_originals(found[1])):
                    self.foreign.add('S-119')
                    notes.append(f'S-119 이전 내용의 사본: {path}')
            elif found:
                try:
                    text = self.files.read(path).data.decode('utf-8', 'surrogateescape')
                except (Refused, OSError) as exc:
                    notes.append(f'S-113 사본의 내용을 확인하지 못함: {exc}')
                    continue
                if self.gdm_marker not in text and re.search(r'(?m)^\s*AutomaticLogin(?:Enable)?\s*=', text):
                    latest = max(latest or (0, ''), (int(found[2]), path))
        if latest:
            notes.append(f'S-113 ala 이전의 자동 로그인 값이 있는 사본: {latest[1]}')
        return list(dict.fromkeys(notes))

    def different(self, path, originals):
        try:
            return self.files.read(path).data not in originals
        except (Refused, OSError):
            return True

    def residue(self, people):
        """중단된 작업의 임시 파일(S-807). 사용자 파일과 이름이 겹칠 수 있어 보고만 한다."""
        ours = r'\.ala-dev-reset-[0-9a-f]{32}'
        places = [(directory, f'{TEMPORARY}|{ours}') for directory in (
                      SYSTEM_UNITS, USER_UNITS, '/etc/ala', '/etc/gdm', '/var/lib/ala', '/var/lib/ala-runtime')]
        places += [(directory, r'\.rocky-config\.\w{6}') for directory in (
                       POLICY, POLICY + '/locks', '/etc/systemd/logind.conf.d')]
        places += [('/etc/dconf/profile', rf'\.user\.\w{{6}}|{ours}'), ('/etc/opt/chrome/policies', r'\.did-display\.\w{8}')]
        found, failed = [], []
        for directory, pattern in places:
            try:
                found += [f'{directory}/{name}' for name in self.files.names(directory) or [] if re.fullmatch(pattern, name)]
            except (Refused, OSError) as exc:
                failed.append(f'남은 임시 파일을 확인하지 못함: {exc}')
        for account in people:
            home = self.home(account)
            names = home._run(lambda: home.files.names(account.home)) or []
            found += [f'{account.name} ~/{name}' for name in names if re.fullmatch(rf'\.bashrc\.ala\.\w{{6}}|{ours}', name)]
        return [f'남은 임시 파일(건드리지 않음): {path}' for path in found] + failed

    def require_sessions(self, survey):
        if survey.waiting:
            raise Abort('S-202·S-203을 되돌리려면 해당 계정이 로그인해 있어야 합니다. '
                        '일부만 원복하지 않도록 시작하지 않습니다. 로그인한 뒤 다시 실행하세요: ' + ', '.join(survey.waiting))

    # 유지 항목 비교 ---------------------------------------------------------------

    def kept(self):
        def optional(argv, clean=lambda text: text):
            result = self.host.run(argv, timeout=60)
            if result.returncode in (124, 126):
                raise Abort(f'유지 항목을 조회하지 못했습니다: {argv[0]}')
            return clean(result.stdout) if not result.returncode else f'exit {result.returncode}'

        def firewall(text):
            # 컨테이너를 켜고 끄면 바뀌는 인터페이스 연결은 규칙이 아니다.
            lines = [re.sub(r' \([^)]*active[^)]*\)$', '', line) for line in text.splitlines()
                     if not line.strip().startswith('interfaces:')]
            return hashlib.sha256('\n'.join(lines).encode()).hexdigest()

        try:
            docker = self.files.read('/etc/docker/daemon.json')
            docker = docker and docker.digest
        except (Refused, OSError) as exc:
            docker = f'내용을 확인하지 못함: {exc}'
        packages = self.ask(['rpm', '-qa', '--qf', '%{NAME}-%{EPOCHNUM}:%{VERSION}-%{RELEASE}.%{ARCH}\n'], timeout=60)
        return {
            '패키지': sorted(packages.split()),
            '실행 커널': self.ask(['uname', '-r']).strip(),
            'ala 버전': self.version,
            'ala 버전 폴더': [name for name in self.files.names(RELEASES) or [] if VERSION.fullmatch(name)],
            'Docker 설정': docker,
            'SSH 포트': optional(['sshd', '-T'], lambda text: sorted(
                line for line in text.splitlines() if line.startswith('port '))),
            '방화벽(저장)': optional(['firewall-cmd', '--permanent', '--list-all-zones'], firewall),
            '방화벽(실행)': optional(['firewall-cmd', '--list-all-zones'], firewall),
        }

    @staticmethod
    def differences(before, after):
        result = []
        for key in sorted(set(before) | set(after)):
            old, new = before.get(key), after.get(key)
            if old != new and isinstance(old, list) and isinstance(new, list):
                result.append(f'{key}: 사라짐 {sorted(set(old) - set(new))}, 생김 {sorted(set(new) - set(old))}')
            elif old != new:
                result.append(f'{key}: 달라짐')
        return result

    # 보관 ----------------------------------------------------------------------

    @staticmethod
    def new_id():
        return datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ-') + uuid.uuid4().hex[:8]

    @staticmethod
    def encode(value):
        return (json.dumps(value, ensure_ascii=False, indent=2) + '\n').encode()

    def archive_path(self, path):
        self.counter += 1
        return f'{self.run_dir}/{self.counter:03d}-{path.strip("/").replace("/", "__")}'

    def copy(self, path, value):
        """바꾸기 직전 사본."""
        self.files.create(self.archive_path(path), value.data)

    def remove(self, path, value):
        self.copy(path, value)
        self.done += 1
        self.files.remove(path, value)

    def replace(self, path, data, value):
        self.copy(path, value)
        self.done += 1
        self.files.replace(path, data, value)

    def move(self, number):
        path = RECORDS[number][0]
        if self.files.lstat(path) is not None:
            self.done += 1
            self.files.move(path, self.archive_path(path))

    # 단계. 시작할 때 현재 상태를 다시 읽고 끝난 항목은 건너뛴다 ------------------------------

    def step_a(self, survey):
        if self.run_dir is not None:
            return  # service와 겹쳐 잠금을 다시 잡은 경우
        self.before = self.kept()
        run = self.new_id()
        self.files.mkdir(ARCHIVE, exist_ok=True)
        self.files.mkdir(f'{ARCHIVE}/{run}')
        self.files.create(f'{ARCHIVE}/{run}/plan.json', self.encode({
            'schema_version': 1, 'created_ns': time.time_ns(), 'plan_id': survey.plan_id(self.version),
            'version': self.version, 'accounts': [a.name for a in survey.accounts if a.uid],
            'items': [item.__dict__ for item in survey.items], 'kept': self.before}))
        self.run_dir = f'{ARCHIVE}/{run}'
        self.out(f'보관 위치: {self.run_dir}')

    def step_b(self, survey):
        for number, (base, marker, boot) in self.system_units.items():
            for name in (base + '.timer', *([base + '.service'] if boot else [])):
                value = self.strict_read(f'{SYSTEM_UNITS}/{name}', number)
                if value is None:
                    continue
                self.need_marker(value, marker, name, number)
                timer = name.endswith('.timer')
                if self.wants(name) or (timer and self.unit(name)['ActiveState'] not in STOPPED):
                    # service에는 --now를 쓰지 않는다. 잠금을 쥔 채 종료를 기다리면 서로 멈춘다.
                    self.change(['systemctl', 'disable', *(['--now'] if timer else []), name])
                    self.timers_off = True
                    if self.wants(name) or (timer and self.unit(name)['ActiveState'] not in STOPPED):
                        raise Failed(f'등록 해제를 확인하지 못했습니다: {name}')
        busy = self.busy_services()
        if busy:
            raise Busy(busy, timers_off=True)

    def busy_services(self):
        return [f'{base}.service' for base, _, _ in self.system_units.values()
                if self.unit(f'{base}.service')['ActiveState'] not in STOPPED]

    def step_c(self, survey):
        from ala import auto_update
        value = self.files.read(AUTOMATIC)
        state = auto_update._load(self.paths)
        if value and state['enabled']:
            self.copy(AUTOMATIC, value)
            state['enabled'] = False
            self.done += 1
            auto_update._save(self.paths, state)

    def step_d(self, survey):
        for account in self.people(survey):
            if self.look_autostart(account):
                self.change_home(account, DESKTOP, None)

    @staticmethod
    def people(survey):
        return [a for a in survey.accounts if a.uid]

    def change_home(self, account, name, edit):
        """edit이 None이면 삭제한다."""
        home = self.home(account)
        value = home.read(name)
        self.copy(home.path(name), value)
        self.done += 1
        if edit is None:
            home.remove(name, value)
        else:
            home.replace(name, edit(value.data), value)

    def step_e(self, survey):
        files = self.user_unit_files()
        for account in self.people(survey):
            runtime = self.session(account)
            if runtime is None:
                continue  # 사용자 systemd가 없으면 멈출 서비스도, 지울 실패 상태도 없다.
            loaded = self.unit_list(account, runtime)
            for number, (pattern, _, timeout) in self.user_units.items():
                for name in sorted(set(files[number]) | {n for n in loaded if pattern.fullmatch(n)}):
                    self.stop_unit(account, runtime, name, timeout)

    def stop_unit(self, account, runtime, name, timeout):
        def call(*argv, limit=30):
            self.change(self.as_account(account, ['systemctl', '--user', *argv], runtime=runtime), timeout=limit)
        value = self.unit(name, account, runtime)
        if value['ActiveState'] not in STOPPED:
            call('stop', name, limit=timeout)
            value = self.unit(name, account, runtime)
            if value['ActiveState'] not in STOPPED:
                raise Failed(f'제한 시간 안에 종료를 확인하지 못했습니다: {name}')
        if value['ActiveState'] == 'failed' or value.get('Result', 'success') not in ('', 'success'):
            call('reset-failed', name)
            if self.unit(name, account, runtime)['ActiveState'] != 'inactive':
                raise Failed(f'실패 상태를 초기화하지 못했습니다: {name}')

    def step_f(self, survey):
        from ala.monitors import UUID
        for account in self.people(survey):
            runtime = None
            try:
                runtime = self.session(account)
                for item in self.look_desktop(account, runtime):
                    if runtime is None:
                        raise Held(account.name)
                    if item.id == 'S-203':
                        values = [v for v in self.extensions(account, runtime) if v != UUID]
                        argv = ['gsettings', 'set', 'org.gnome.shell', 'enabled-extensions', repr(values)]
                    else:
                        argv = ['gsettings', 'reset', *item.target.split(' ')[1:]]
                    self.change(self.as_account(account, argv, runtime=runtime))
                if self.look_desktop(account, runtime):
                    raise Failed(f'S-202·S-203 변경을 확인하지 못했습니다: {account.name}')
            except (Abort, Failed):
                try:
                    connected = self.session(account) is not None
                except Abort:
                    connected = False
                if connected:
                    raise
                raise Held(account.name) from None

    def step_g(self, survey):
        files = self.user_unit_files()
        people = [(a, runtime) for a in self.people(survey) if (runtime := self.session(a))]
        reload_user = {a.name for a, runtime in people if self.leftovers(a, runtime, files)}
        for number, values in files.items():
            for name, value in values.items():
                self.remove(f'{USER_UNITS}/{name}', value)
                reload_user |= {a.name for a, _ in people}
        for account, runtime in people:
            if account.name in reload_user:
                self.change(self.as_account(account, ['systemctl', '--user', 'daemon-reload'], runtime=runtime))
        reload_system = False
        for number, (base, marker, _) in self.system_units.items():
            for suffix in ('.timer', '.service'):
                path = f'{SYSTEM_UNITS}/{base}{suffix}'
                value = self.strict_read(path, number)
                if value:
                    self.need_marker(value, marker, path, number)
                    self.remove(path, value)
                    reload_system = True
                elif self.stale(self.unit(base + suffix), path):
                    reload_system = True
        if reload_system:
            self.change(['systemctl', 'daemon-reload'])
        for item in self.look_extension_files():
            if item.state == 'change':
                for name in self.files.names(item.target):
                    path = f'{item.target}/{name}'
                    self.remove(path, self.files.read(path))
                if self.files.rmdir_if_empty(item.target):
                    self.done += 1

    def step_h(self, survey):
        for item in self.look_policy():
            if item.state == 'change' and item.target.startswith(POLICY + '/'):
                self.remove(item.target, self.files.read(item.target))
        for item in self.look_policy():
            if item.state != 'change':
                continue
            if item.id == 'S-101':
                value = self.files.read(PROFILE)
                lines = [line for line in value.data.split(b'\n') if line != PROFILE_LINE]
                self.replace(PROFILE, b'\n'.join(lines), value)
            elif item.id == 'S-106' and item.action == '삭제':
                self.remove(POLICY_DB, self.files.read(POLICY_DB))
            elif item.id == 'S-106':
                # 이 명령은 다른 DB도 모두 새 파일로 다시 만든다. run()이 umask를 022로 맞춘다.
                before = self.database_modes()
                self.change(['dconf', 'update'])
                self.files.chmod(POLICY_DB, 0o644)
                after = self.database_modes()
                for path in sorted(before):
                    if after.get(path) != before[path]:
                        self.out(f'주의: dconf update 뒤 권한이 달라짐: {path} {before[path]:04o} → '
                                 + (f'{after[path]:04o}' if path in after else '없음'))
        self.remove_whole(WHOLE_FILES[4])
        for item in self.look_masks():
            if item.state == 'change':
                self.change(['systemctl', 'unmask', item.target.rsplit('/', 1)[1]])
                if self.files.lstat(item.target) is not None:
                    raise Failed(f'차단 해제를 확인하지 못했습니다: {item.target}')
        if any(item.state == 'change' for item in self.look_chrome_policy()):
            self.remove(CHROME_POLICY, self.files.read(CHROME_POLICY))
        if any(item.state == 'change' for item in self.look_gdm()):
            value = self.files.read(GDM)
            text = strip_gdm(value.data.decode('utf-8', 'surrogateescape'), self.gdm_marker)[0]
            self.replace(GDM, text.encode('utf-8', 'surrogateescape'), value)

    def remove_whole(self, row):
        item = self.look_whole(*row)
        if item and item.state == 'change':
            self.remove(item.target, self.files.read(item.target))

    def step_i(self, survey):
        originals = self.bash_originals()
        for account in survey.accounts:
            items = [item for item in self.look_shell(account) if item.state == 'change']
            if any(item.id in ('S-206', 'S-207') for item in items):
                # S-207이 S-206을 감싸므로 안에서 S-207 → S-206 순서로 빼고 한 번에 쓴다.
                self.change_home(account, '.bashrc', lambda data: strip_bashrc(data, originals)[0])
            for number, name, _ in USER_LINES:
                if any(item.id == number for item in items):
                    self.change_home(account, name, None)

    def step_j(self, survey):
        for number in ('S-505', 'S-506', 'S-402', 'S-403', 'S-405'):
            self.move(number)

    def step_k(self, survey):
        for number in ('S-504', 'S-404', 'S-406', 'S-508', 'S-510'):
            self.move(number)

    def step_l(self, survey):
        # /etc와 /var가 다른 볼륨일 수 있어 복사를 디스크에 기록한 뒤 원본을 지운다.
        value = self.files.read(CONFIG)
        if value:
            self.remove(CONFIG, value)

    STEPS = (
        ('a', step_a, '보관 위치와 계획 저장'), ('b', step_b, '백그라운드 작업 해제'),
        ('c', step_c, '자동 운영 끄기'), ('d', step_d, '로그인 자동 시작 삭제'),
        ('e', step_e, '화면 서비스 중지'), ('f', step_f, '확장 등록·작업공간 값 되돌리기'),
        ('g', step_g, 'unit과 확장 파일 삭제'), ('h', step_h, '시스템 정책 되돌리기'),
        ('i', step_i, '셸 구문 제거'), ('j', step_j, '화면 기록 보관'),
        ('k', step_k, '초기 준비·배치 기록 보관'), ('l', step_l, '구성 파일 보관'),
    )

    def execute(self, survey):
        for letter, step, title in self.STEPS:
            try:
                step(self, survey)
            except (Busy, Held):
                raise
            except (Stop, Refused, *ERRORS) as exc:
                raise Failed(f'{letter} 단계({title}) 실패: {exc}') from None
            if title not in self.finished:
                self.finished.append(title)
            self.out(f'[{letter}] {title}: 완료')

    # 명령 ----------------------------------------------------------------------

    def print_items(self, title, items):
        self.out(f'\n{title}: {len(items)}건' if items else f'\n{title}: 없음')
        for item in items:
            self.out(f'  {item.id}  {item.target}  - {item.action}')

    def print_notes(self, survey):
        self.out('\n복구 근거 없음(원래대로 되돌렸다고 보지 않음)')
        self.out('  ala 값만 없앰: S-109 절전 차단, S-202 작업공간 수, S-113의 예전 자동 로그인 값')
        self.out('  유지함: ' + ', '.join(KEPT_WITHOUT_EVIDENCE))
        for note in survey.notes:
            self.out('  ' + note)

    def plan(self):
        survey = self.survey()
        self.require_sessions(survey)
        self.out(f'계획 (ala {self.version}). 아무것도 바꾸지 않았습니다.')
        self.print_items('바꿀 항목', survey.changes)
        self.print_items('남을 항목(직접 확인 필요)', survey.left)
        self.print_notes(survey)
        if not survey.changes:
            self.out('\n바꿀 항목이 없습니다. 이미 원복됨.' if not survey.left else '\n바꿀 항목이 없습니다. 남은 항목만 있습니다.')
            return 0
        busy = self.busy_services()
        if busy:
            self.out('\n지금 실행 중인 백그라운드 작업(적용할 때 다시 확인): ' + ', '.join(busy))
        self.out('\n적용하면 화면의 Chrome과 대기 창이 꺼집니다. 재부팅·로그아웃은 하지 않습니다.')
        self.out(f'계획 ID: {survey.plan_id(self.version)}')
        return 0

    def checked(self, confirm):
        survey = self.survey()
        self.require_sessions(survey)
        if survey.changes and survey.plan_id(self.version) != confirm:
            raise Abort('계획 ID가 현재 상태와 다릅니다. `plan`을 다시 실행해 바뀐 내용을 확인하세요.')
        return survey

    def apply(self, confirm):
        from ala.jobs import change_lock
        if not self.checked(confirm).changes:
            self.out('바꿀 항목이 없습니다.')
            return self.report(self.survey(), None)
        attempt, reported = 0, False
        while True:
            attempt += 1
            locked = False
            try:
                with change_lock(self.paths):
                    locked = True
                    survey = self.checked(confirm)
                    busy = self.busy_services()
                    if busy:
                        raise Busy(busy, timers_off=self.timers_off)
                    self.execute(survey)
                    return self.report(self.survey(), self.before)
            except Busy as exc:
                if exc.timers_off and not reported:
                    attempt, reported = 1, True
                if attempt >= 3:
                    raise Abort(f'백그라운드 작업이 계속 실행 중입니다: {exc}. 끝난 뒤 `plan`부터 다시 실행하세요.') from None
            except Held as exc:
                self.out(f'\n보류: {exc} 계정에 연결할 수 없어 S-202·S-203을 되돌리지 못했습니다.')
                self.out('S-401과 나머지 항목을 남겼습니다. 그 계정으로 로그인한 뒤 이어서 실행하세요.')
                self.progress()
                return 2
            except ERRORS as exc:
                if locked:
                    raise Failed(f'적용 중 오류로 멈췄습니다: {exc}') from None
                raise Abort(f'ala 변경 잠금을 잡지 못했습니다: {exc}') from None
            self.sleep(5)  # 잠금을 놓은 상태에서만 기다린다.

    def report(self, survey, reference):
        """항목별 결과를 보여 주고 종료 코드를 돌려준다."""
        history = {item.get('id') for value in self.archives() for item in value['items'] if item.get('state') == 'change'}
        unknown = {number for number in UNKNOWN_ORIGINAL if number in history} | self.foreign
        self.states = {}
        for number in ALLOWED:
            items = [item for item in survey.items if item.id == number]
            if any(item.state == 'change' for item in items):
                self.states[number] = '보류' if number in ('S-202', 'S-203') and survey.waiting else '되돌릴 항목 있음'
            elif items:
                self.states[number] = '남음'
            else:
                self.states[number] = 'ala 값 없음, 원래 값 모름' if number in unknown else '원복 확인'
        self.out('\n결과')
        for state in ('원복 확인', 'ala 값 없음, 원래 값 모름', '남음', '되돌릴 항목 있음', '보류'):
            numbers = [number for number, value in self.states.items() if value == state]
            if numbers:
                self.out(f'  {state} {len(numbers)}건: {", ".join(numbers)}')
        for title, items in (('되돌릴 항목', survey.changes), ('남은 항목', survey.left)):
            if items:
                self.print_items(title, items)
        changed = []
        if reference is not None:
            changed = self.differences(reference, self.kept())
            self.out('\n유지 항목: ' + ('원복 전과 같음' if not changed else '달라짐'))
            for line in changed:
                self.out('  ' + line)
        self.print_notes(survey)
        if changed:
            return 1
        if survey.waiting:
            return 2
        if survey.changes:
            return 1
        return 3 if survey.left else 0

    def verify(self):
        survey = self.survey()
        saved = [value for value in (*self.records(), *self.archives()) if isinstance(value.get('kept'), dict)]
        code = self.report(survey, max(saved, key=lambda v: v['created_ns'])['kept'] if saved else None)
        if not saved:
            self.out('\n유지 항목: 확인 불가. 비교할 기록이 없습니다. `record`를 먼저 실행하세요.')
            return 1
        return code

    def record(self):
        survey = self.survey()
        previous = self.records()
        kept = self.kept()
        out, self.out = self.out, lambda *_: None
        try:
            code = self.report(survey, None)
        finally:
            self.out = out
        value = {'schema_version': 1, 'created_ns': time.time_ns(), 'complete': code in (0, 3),
                 'kept': kept, 'states': self.states}
        changed = []
        if previous:
            changed += self.differences(max(previous, key=lambda v: v['created_ns'])['kept'], kept)
        baseline = [old for old in previous if old['complete']]
        if value['complete'] and baseline:
            changed += self.differences(max(baseline, key=lambda v: v['created_ns'])['states'], self.states)
        path = f'{ARCHIVE}/records/{self.new_id()}.json'
        self.files.mkdir(ARCHIVE, exist_ok=True)
        self.files.mkdir(ARCHIVE + '/records', exist_ok=True)
        self.files.create(path, self.encode(value))
        self.out(f'기록을 저장했습니다: {path}')
        self.out('원복이 끝난 상태의 기록입니다.' if value['complete'] else '원복 전이거나 되돌릴 항목이 남은 상태의 기록입니다.')
        if not previous:
            self.out('비교할 이전 기록이 없습니다.')
        else:
            self.out('이전 기록과 같습니다.' if not changed else '이전 기록과 다릅니다.')
        for line in changed:
            self.out('  ' + line)
        return 3 if changed else 0

    def progress(self):
        """끝내지 못했을 때 이미 바꾼 것과 다음 행동."""
        if not self.done:
            self.out('장비 설정은 바꾸지 않았습니다.')
            return
        self.out(f'바꾼 것이 있습니다(시도 {self.done}건). 간편 설정을 먼저 실행하지 말고 `plan`부터 다시 실행하세요.')
        if self.finished:
            self.out('끝난 단계: ' + ', '.join(self.finished))
        if self.timers_off:
            self.out('백그라운드 작업(timer)은 꺼진 상태입니다.')
        if self.run_dir:
            self.out(f'바꾸기 전 사본: {self.run_dir}')

    def run(self, command, confirm=None):
        # 도구의 파일은 권한을 직접 지정한다. umask는 ala가 만드는 잠금 디렉터리와 외부 명령에 영향을 주므로
        # 호출한 셸과 무관하게 ala의 평소 실행과 같은 022로 맞춘다.
        previous = os.umask(0o022)
        try:
            return self.dispatch(command, confirm)
        finally:
            os.umask(previous)

    def dispatch(self, command, confirm):
        try:
            if command == 'apply':
                if not confirm:
                    raise Abort('`apply --confirm <계획 ID>`가 필요합니다. 계획 ID는 `plan`이 보여 줍니다.')
                return self.apply(confirm)
            return {'plan': self.plan, 'verify': self.verify, 'record': self.record}[command]()
        except (Stop, Refused, *ERRORS, KeyboardInterrupt) as exc:
            reason = '사용자가 중단했습니다.' if isinstance(exc, KeyboardInterrupt) else str(exc)
            self.out(f'\n중단: {reason}')
            self.progress()
            return 1


# --- 실행 ----------------------------------------------------------------------

class Parser(argparse.ArgumentParser):
    def error(self, message):
        # argparse의 기본 종료 코드 2는 이 도구에서 '보류'를 뜻한다.
        self.print_usage(sys.stderr)
        self.exit(1, f'{message}\n')


def parse(argv):
    parser = Parser(prog='ala_dev_reset.py', description='ala 설정 원복 도구(개발·테스트 장비 전용)', allow_abbrev=False)
    commands = parser.add_subparsers(dest='command', required=True)
    for name, text in (('record', '현재 상태를 보관 위치에 기록'), ('plan', '바꿀 항목 보기(기본값, 읽기 전용)'),
                       ('apply', '계획대로 원복'), ('verify', '원복 상태 확인(읽기 전용)')):
        command = commands.add_parser(name, help=text, allow_abbrev=False)
        command.add_argument('--user', help='구성과 기록에서 찾을 수 없는 화면 계정')
        if name == 'apply':
            command.add_argument('--confirm', metavar='<계획 ID>')
    return parser.parse_args(argv or ['plan'])


def trusted(path, *, directory):
    """root로 불러올 코드의 경로 전체가 root 소유이고 다른 사용자가 쓸 수 없는지 확인한다."""
    for item in (path, *path.parents):
        info = item.lstat()
        wanted = stat.S_ISDIR if directory or item != path else stat.S_ISREG
        if not wanted(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
            raise Abort(f'신뢰할 수 없는 실행 경로입니다: {item}')


def main(argv=None):
    args = parse(sys.argv[1:] if argv is None else argv)
    try:
        if os.geteuid() != 0:
            raise Abort('관리자 권한(sudo)으로 실행하세요.')
        if not sys.flags.isolated:
            raise Abort('README의 명령대로 `python -I -B`로 실행하세요.')
        sys.dont_write_bytecode = True
        trusted(Path(os.path.abspath(__file__)), directory=False)
        release = Path('/opt/ala/current').resolve(strict=True)
        if str(release.parent) != RELEASES or release.name not in SUPPORTED_VERSIONS:
            raise Abort(f'이 도구가 검증한 ala 버전이 아닙니다: {release.name}. 지원: {", ".join(SUPPORTED_VERSIONS)}')
        trusted(release / 'ala', directory=True)
        sys.path.insert(0, str(release))
        from ala.system import Host, Paths, platform_error
        problem = platform_error()
        if problem:
            raise Abort(problem)
        tool = Reset(Paths(), Host(), user=args.user)
    except (Stop, OSError, ImportError) as exc:
        print(f'중단: {exc}\n장비 설정은 바꾸지 않았습니다.')
        return 1
    return tool.run(args.command, getattr(args, 'confirm', None))


if __name__ == '__main__':
    sys.exit(main())
