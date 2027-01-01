"""Crow iOS installation assistant. No Apple credentials or signing code here."""
from __future__ import annotations

import concurrent.futures
from contextlib import contextmanager
import gc
import hashlib
from html.parser import HTMLParser
import json
import os
from pathlib import Path, PurePosixPath
import plistlib
import shutil
import stat
import struct
import subprocess
import sys
import threading
import time
from urllib.parse import urlencode, urljoin, urlsplit
import uuid
import zipfile

from archive_paths import expansion_relative

BLOCK = 4 * 1024**2
MAX32 = 0xFFFFFFFF
GAME_PREFIX = 'com.netease.g93na'
STORE_PREFIX = 'com.SideStore.SideStore'
VERSION = '0.4.3'
LOADER_VERSION = '2.4.9'
ORIGINAL_AUTHOR = '卟啉君'
MODIFIERS = '王八、寒枭'
CREDITS = f'原创 {ORIGINAL_AUTHOR} · 修改 {MODIFIERS}'
GAME_IPA = 'SMC-Crow-Offline-SideStore.ipa'

# One canonical Apple ID login hint, reused by the first-run intro, the sign page,
# the diagnostics window and the offline guides so they can never disagree.
# It keeps the concrete error first and separates the four possible causes.
LOGIN_HINT_SHORT = ('如果 Apple ID 登录报错，先记下具体报错文字和错误码（账户、网络、'
                    'Apple 服务或 iLoader 版本原因不同），再看「安装诊断」对号入座。')
LOGIN_HINT_FULL = (
    '如果 Apple ID 登录报错，先记下具体报错文字和错误码，再按下面区分原因：\n'
    '· 账户问题（密码不符、账号被锁、验证码收不到）：改用原 Apple 账户在可信设备上重试，'
    '或按提示解锁/等待冷却；不要反复尝试。\n'
    '· 网络问题（超时、连接失败、证书验证失败）：换一个网络、核对系统日期时间后再试。\n'
    '· Apple 服务问题（HTTP 503、gsa.apple.com 无响应）：稍等片刻后重新打开 iLoader 再登录。\n'
    '· iLoader 版本问题（同一账户在网页能登录、只有 iLoader 一直失败）：'
    '到 github.com/nab138/iloader/releases 查看新版说明后再试。\n'
    '求助时把报错原文（去掉密码、验证码、邮箱）放进「安装诊断」或复制求助信息，才能判断是哪一类。'
)


class SetupError(Exception):
    pass


class Cancelled(SetupError):
    pass


def resource_root():
    return Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent))


def package_root():
    return Path(sys.executable).parent if getattr(sys, 'frozen', False) else Path(__file__).resolve().parent


def load_manifest():
    return json.loads((resource_root() / 'manifest.json').read_text(encoding='utf-8'))


def current_loader_version():
    """iLoader version currently installed in tools/ (may differ from the build pin)."""
    try:
        tools = load_manifest().get('tools', {})
        for key in ('iloader', 'iloader_runtime'):
            version = str(tools.get(key, {}).get('version') or '').strip()
            if version:
                return version
    except Exception:
        pass
    return LOADER_VERSION


def compact_package():
    return (package_root() / '小更新使用说明.txt').is_file()


def start_worker(target):
    """Run target() on a daemon worker thread with cyclic GC disabled.

    tkinter Variable.__del__ calls into Tcl; if such a finalizer happens to run
    on a worker thread while the main thread is inside the Tk event loop, both
    threads deadlock. Keeping collection off the worker threads avoids that."""
    def guarded():
        enabled=gc.isenabled()
        gc.disable()
        try:
            return target()
        finally:
            if enabled:gc.enable()
    threading.Thread(target=guarded,daemon=True).start()


def main_thread_collect():
    """Run a garbage collection on the main/Tk thread (safe for tkinter finalizers)."""
    try:gc.collect()
    except Exception:pass


def locate_game_files(folder):
    """Accept an extracted full package or its game-files subdirectory, without writing."""
    folder = Path(folder)
    for candidate in (folder / 'game-files', folder):
        if all((candidate / name).is_file() for name in (GAME_IPA, 'extend.zip')):
            return candidate.resolve()
    raise SetupError('这里缺少游戏安装包或 extend.zip。请选择已解压的完整版目录，或其中的 game-files 文件夹。')


def atomic_json(path, value):
    path = Path(path)
    temp = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with temp.open('x', encoding='utf-8', newline='\n') as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        if temp.exists():
            temp.unlink()


class Context:
    def __init__(self, directory, emit=None, manifest=None):
        self.directory = Path(directory).resolve()
        self.directory.mkdir(parents=True, exist_ok=True)
        self.manifest = manifest if manifest is not None else load_manifest()
        self.emit = emit or (lambda message, fraction=None: None)
        self.cancel = threading.Event()
        self.journal = self.directory / 'Crows-Installer-State.json'

    def check(self):
        if self.cancel.is_set():
            raise Cancelled('已停止；保留下载进度、备份和未激活的暂存文件。')

    def save(self, **changes):
        # State is a resumable checklist, never accepted as proof of file/device identity.
        data = {}
        if self.journal.exists():
            data = json.loads(self.journal.read_text(encoding='utf-8'))
        data.update(changes, program_version=VERSION, updated_at=time.strftime('%Y-%m-%dT%H:%M:%S%z'))
        atomic_json(self.journal, data)

    def hash_file(self, path, label='校验文件'):
        path = Path(path)
        digest = hashlib.sha256()
        total = path.stat().st_size
        done = 0
        last = 0
        with path.open('rb') as stream:
            while block := stream.read(BLOCK):
                self.check()
                digest.update(block)
                done += len(block)
                if time.monotonic() - last > 1:
                    self.emit(f'{label}：{path.name} {done / 1024**2:.0f}/{total / 1024**2:.0f} MB', done / max(1, total))
                    last = time.monotonic()
        return digest.hexdigest()

    def verify(self, descriptor, path=None):
        path = Path(path or self.directory / descriptor['name'])
        if not path.is_file() or path.stat().st_size != descriptor['bytes']:
            raise SetupError(f'{descriptor["name"]} 大小不符或缺失，请先准备文件。')
        if self.hash_file(path) != descriptor['sha256']:
            raise SetupError(f'{descriptor["name"]} SHA-256 不符，已保留原文件并停止。')
        return path


@contextmanager
def exclusive_directory(directory):
    """OS lock, automatically released after a crash. Do not delete a stale lock file."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    stream = (directory / '.crows-installer.lock').open('a+b')
    stream.seek(0, 2)
    if not stream.tell():
        stream.write(b'0')
        stream.flush()
    stream.seek(0)
    try:
        if os.name == 'nt':
            import msvcrt
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        stream.close()
        raise SetupError('另一安装向导正在使用此目录，请先关闭它。') from None
    try:
        yield
    finally:
        if os.name == 'nt':
            import msvcrt
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
        stream.close()


def verified_tool(context, name):
    descriptor = context.manifest['tools'][name]
    path = package_root() / 'tools' / descriptor['name']
    return context.verify(descriptor, path)


class DriveForm(HTMLParser):
    def __init__(self):
        super().__init__()
        self.action = None
        self.fields = {}
        self.inside = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == 'form' and a.get('id') == 'download-form':
            self.action = a.get('action')
            self.inside = True
        elif tag == 'input' and self.inside and a.get('name'):
            self.fields[a['name']] = a.get('value', '')

    def handle_endtag(self, tag):
        if tag == 'form':
            self.inside = False


def drive_url(file_id):
    import requests
    base = 'https://drive.usercontent.google.com/download?' + urlencode({'id': file_id, 'export': 'download', 'confirm': 't'})
    with requests.get(base, stream=True, timeout=(15, 35)) as response:
        response.raise_for_status()
        ctype = response.headers.get('Content-Type', '').lower()
        if 'text/html' not in ctype:
            return base
        data = bytearray()
        for block in response.iter_content(16384):
            data.extend(block)
            if len(data) > 262144:
                raise SetupError('Drive 确认页面过大，下载已停止。')
        parser = DriveForm()
        parser.feed(data.decode('utf-8', errors='replace'))
        if not parser.action:
            raise SetupError('Drive 未给出公开下载入口，可能已限流或撤回文件。可手动下载至所选目录，再校验。')
        action = urljoin(base, parser.action)
        parsed = urlsplit(action)
        if parsed.scheme != 'https' or parsed.hostname != 'drive.usercontent.google.com' or parsed.path != '/download':
            raise SetupError('Drive 下载确认地址不符，已停止。')
        if parser.fields.get('id') != file_id:
            raise SetupError('Drive 确认页面文件标识不符。')
        return action + '?' + urlencode(parser.fields)


def download_artifact(context, descriptor, aria):
    path = context.directory / descriptor['name']
    if path.exists():
        # Existing wrong/partial user files are never silently overwritten.
        context.verify(descriptor, path)
        context.emit('已复用并校验：' + path.name)
        return path
    partial = path.with_name(path.name + '.downloading')
    url = drive_url(descriptor['drive_id'])
    command = [str(aria), '--continue=true', '--allow-overwrite=false', '--auto-file-renaming=false',
               '--auto-save-interval=1',
               '--max-connection-per-server=8', '--split=8', '--min-split-size=16M',
               '--max-tries=3', '--retry-wait=5', '--connect-timeout=20', '--timeout=45',
               '--file-allocation=none', '--summary-interval=0', '--console-log-level=warn',
               '--dir=' + str(context.directory), '--out=' + partial.name, url]
    context.emit('开始/继续下载：' + path.name)
    # Output is intentionally not logged: a Drive confirmation URL can contain temporary tokens.
    child = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
    try:
        while child.poll() is None:
            if context.cancel.wait(0.5):
                child.terminate()
                try:
                    child.wait(10)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()
                context.check()
            size = partial.stat().st_size if partial.exists() else 0
            context.emit(f'下载 {path.name}：{size / 1024**2:.0f}/{descriptor["bytes"] / 1024**2:.0f} MB', size / descriptor['bytes'])
        if child.returncode:
            raise SetupError(f'{path.name} 下载未完成（aria2 状态 {child.returncode}），保留断点，可再次点击准备文件。')
    finally:
        if child.poll() is None:
            child.terminate()
            child.wait()
    context.verify(descriptor, partial)
    if path.exists():
        raise SetupError('目标文件在下载期间出现，未覆盖；请检查后重试。')
    partial.rename(path)
    return path


def inspect_expansions(archive, manifest):
    expected = {row['relative']: row for row in manifest['expansion_files']}
    found = {}
    for entry in archive.infolist():
        name = expansion_relative(entry.filename)
        if name in found or name not in expected or entry.is_dir() or entry.flag_bits & 1:
            raise SetupError('扩展资源文件清单不符。')
        if stat.S_ISLNK(entry.external_attr >> 16):
            raise SetupError('扩展资源含符号链接。')
        row = expected[name]
        if entry.file_size != row['bytes'] or f'{entry.CRC:08x}' != row['crc32']:
            raise SetupError('扩展资源大小或 CRC 清单不符。')
        found[name] = entry
    if set(found) != set(expected):
        raise SetupError('扩展资源文件缺失。')
    return found


def check_zip32(path):
    with zipfile.ZipFile(path) as archive, Path(path).open('rb') as raw:
        entries = archive.infolist()
        raw.seek(max(0, Path(path).stat().st_size - 65558))
        tail = raw.read()
        end = tail.rfind(b'PK\x05\x06')
        if end < 0 or struct.unpack_from('<H', tail, end + 10)[0] != len(entries):
            raise SetupError('IPA 的 ZIP32 目录不完整。')
        size, offset = struct.unpack_from('<II', tail, end + 12)
        if offset + size > Path(path).stat().st_size or MAX32 in (size, offset):
            raise SetupError('IPA 的 ZIP32 目录越界。')
        raw.seek(offset)
        for entry in entries:
            header = raw.read(46)
            if len(header) != 46 or header[:4] != b'PK\x01\x02':
                raise SetupError('IPA 的 ZIP32 目录无效。')
            compressed, expanded = struct.unpack_from('<II', header, 20)
            nl, el, cl = struct.unpack_from('<HHH', header, 28)
            position = struct.unpack_from('<I', header, 42)[0]
            if el or MAX32 in (compressed, expanded, position):
                raise SetupError('IPA 仍含不兼容的 ZIP64 扩展。')
            if (compressed, expanded, position) != (entry.compress_size, entry.file_size, entry.header_offset):
                raise SetupError('IPA 内部目录不一致。')
            raw.seek(nl + el + cl, 1)
        for entry in entries:
            raw.seek(entry.header_offset)
            if raw.read(4) != b'PK\x03\x04':
                raise SetupError('IPA 内部文件定位失败。')


def repack_ipa(context, source, target):
    stage = target.with_name(target.name + '.' + uuid.uuid4().hex + '.building')
    old_limit = zipfile.ZIP64_LIMIT
    try:
        zipfile.ZIP64_LIMIT = MAX32
        with zipfile.ZipFile(source) as original:
            entries = original.infolist()
            if len(entries) >= 65535 or len({e.filename for e in entries}) != len(entries):
                raise SetupError('IPA 清单重复或过大。')
            if sum(e.file_size for e in entries) + 2 * 1024**2 >= MAX32:
                raise SetupError('IPA 超出普通 ZIP32 范围。')
            digests = {}
            with zipfile.ZipFile(stage, 'x', compression=zipfile.ZIP_STORED, allowZip64=False) as output:
                for i, entry in enumerate(entries):
                    context.check()
                    p = PurePosixPath(entry.filename)
                    if p.is_absolute() or '..' in p.parts or '\\' in entry.filename or ':' in entry.filename or stat.S_ISLNK(entry.external_attr >> 16):
                        raise SetupError('IPA 含不支持的文件路径。')
                    info = zipfile.ZipInfo(entry.filename, date_time=entry.date_time)
                    info.compress_type = zipfile.ZIP_STORED
                    info.create_system = entry.create_system
                    info.external_attr = entry.external_attr
                    info.internal_attr = entry.internal_attr
                    info.file_size = entry.file_size
                    digest = hashlib.sha256()
                    with original.open(entry) as src, output.open(info, 'w', force_zip64=False) as dst:
                        while block := src.read(BLOCK):
                            context.check()
                            digest.update(block)
                            dst.write(block)
                    digests[entry.filename] = digest.hexdigest()
                    context.emit(f'准备兼容 IPA：{i + 1}/{len(entries)}', (i + 1) / len(entries))
            with zipfile.ZipFile(stage) as rebuilt:
                if [(e.filename, e.file_size, e.CRC) for e in rebuilt.infolist()] != [(e.filename, e.file_size, e.CRC) for e in entries]:
                    raise SetupError('重新封装改变了内部清单。')
                for entry in rebuilt.infolist():
                    digest = hashlib.sha256()
                    with rebuilt.open(entry) as stream:
                        while block := stream.read(BLOCK):
                            context.check()
                            digest.update(block)
                    if digest.hexdigest() != digests[entry.filename]:
                        raise SetupError('重新封装改变了内部文件。')
        check_zip32(stage)
        context.verify(context.manifest['compatible'], stage)
        if target.exists():
            raise SetupError('兼容 IPA 目标已存在，未覆盖。')
        stage.rename(target)
    finally:
        zipfile.ZIP64_LIMIT = old_limit
        # Failed candidates stay available for inspection, never mistaken for a finished IPA.


def prepare_local_files(context):
    """Only verify the compatible IPA and expansion archive; never download/repack."""
    compatible = context.manifest['compatible']
    expansion = next(row for row in context.manifest['artifacts'] if row['name'] == 'extend.zip')
    missing = [row['name'] for row in (compatible, expansion) if not (context.directory / row['name']).is_file()]
    if missing:
        raise SetupError('本地文件不完整：' + '、'.join(missing) +
                         '。请选择完整离线包中的 game-files 目录；本按钮不会联网补下载。')
    context.emit('仅校验本地文件；不会访问 Google Drive 或启动下载器。')
    ipa = context.verify(compatible)
    context.verify(expansion)
    check_zip32(ipa)
    with zipfile.ZipFile(context.directory / expansion['name']) as archive:
        inspect_expansions(archive, context.manifest)
    context.save(files_prepared=True, files_mode='local_only')
    context.emit('随包 IPA 和 24 项扩展资源已校验，可以继续 USB 安装。', 1)
    return ipa


def prepare_files(context):
    aria = verified_tool(context, 'aria2')
    needed = sum(x['bytes'] for x in context.manifest['artifacts'] if not (context.directory / x['name']).exists())
    compatible = context.directory / context.manifest['compatible']['name']
    if not compatible.exists():
        needed += context.manifest['compatible']['bytes']
    if shutil.disk_usage(context.directory).free < needed + 512 * 1024**2:
        raise SetupError('电脑目录剩余空间不足，请至少预留 12 GB。')
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(download_artifact, context, item, aria) for item in context.manifest['artifacts']]
        for future in futures:
            future.result()
    with zipfile.ZipFile(context.directory / 'extend.zip') as archive:
        inspect_expansions(archive, context.manifest)
    if compatible.exists():
        context.verify(context.manifest['compatible'], compatible)
        check_zip32(compatible)
    else:
        repack_ipa(context, context.directory / 'SMC-Crow-Offline.ipa', compatible)
    context.save(files_prepared=True)
    context.emit('文件已就绪：原始 IPA、24 项扩展资源和 SideStore 兼容 IPA 均已校验。', 1)
    return compatible


def signed_bundle(value, prefix):
    if type(value) is not str or not value.startswith(prefix + '.'):
        raise SetupError('请选择明确的侧载应用标识；不操作原版同名应用。')
    tail = value[len(prefix) + 1:]
    if not tail or len(value) > 255 or any(not (c.isascii() and (c.isalnum() or c in '.-')) for c in tail):
        raise SetupError('侧载应用标识无效。')
    return value


def game_bundle(value):
    """Known game identifier syntax only; device version/sharing checks still required."""
    if type(value) is str and value == GAME_PREFIX:
        return value
    return signed_bundle(value, GAME_PREFIX)


def pure_remote_pairing(raw):
    if len(raw) > 65536:
        raise SetupError('配对文件大小异常。')
    original = plistlib.loads(raw)
    fields = ('private_key', 'public_key', 'identifier')
    if type(original) is not dict or not all(k in original for k in fields):
        raise SetupError('iLoader 尚未放入有效的远程配对文件，请在 iLoader 完成配对导入。')
    if any(type(original[k]) is not bytes or not original[k] for k in fields[:2]) or type(original['identifier']) is not str or not original['identifier']:
        raise SetupError('远程配对字段类型不符。')
    return plistlib.dumps({k: original[k] for k in fields}, fmt=plistlib.FMT_XML, sort_keys=False)
