"""Build both 0.4.3 Windows packages from allowlisted, pinned offline inputs.

Release script (original: 卟啉君). iLoader pins updated to 2.4.9 by 王八、寒枭.
"""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile


ROOT = Path(__file__).resolve().parent
RELEASE_ROOT = ROOT / 'local-build'
OLD = RELEASE_ROOT / 'Crow-iOS-All-in-One-0.3.0'
VERSION = '0.4.3'
BUILD = RELEASE_ROOT / 'crow-0.4.3-player-build'
DELIVER = RELEASE_ROOT / 'iOS-0.4.3-玩家下载'
RECOVERED = RELEASE_ROOT / 'crow-0.4.3-guides-build' / 'archived-bases'
DIST = BUILD / 'dist' / 'Crow-iOS-Installer'
OUT = BUILD / f'Crow-iOS-All-in-One-{VERSION}'
ARCHIVE = DELIVER / f'Crow-iOS-Installer-{VERSION}-All-in-One-Windows-x64.zip'
PARTIAL = BUILD / (ARCHIVE.name + '.partial')
REPORTS = BUILD / 'verification'
TMP = BUILD / 'tmp'
REVIEW = ROOT / 'review' / 'ACCEPTANCE-player.json'
FROZEN_INDEX = BUILD / 'FROZEN_INDEX.json'
UPDATE = BUILD / f'Crow-iOS-Update-{VERSION}'
SMALL = DELIVER / f'Crow-iOS-Installer-{VERSION}-Small-Update.zip'
SMALL_PARTIAL = BUILD / (SMALL.name + '.partial')
SMALL_REPORTS = BUILD / 'verification-small'
BASES = (
    ('crow-0.4.0-build', '0.4.0', 'bc885c8a73a0f237e156e44c6834c22c65acd5a67d282b84f41ab62281879b84'),
    ('crow-0.4.0-revised-build', '0.4.0', '6edf696f15d39c59f6b85ecabed5ac04851adc1ec44617640cf3de4355d85171'),
    ('crow-0.4.0-creator-build', '0.4.0', '4e4bef597bbdc718863961cc487d852e7299b2c1134cb31e8565d9a0457da47b'),
    ('crow-0.4.1-diagnostics-build', '0.4.1', 'a751c1f07280b95b08e0ff5aa1f9c1a9cdcc3dd221a445a6a2d9bf1268d7bced'),
    ('crow-0.4.1-diagnostics-final-build', '0.4.1', '18bcc2366270d067b796c61c0d7aba3cb501748cbca4b95ef5d529923a67dde7'),
    ('crow-0.4.2-external-signing-build', '0.4.2', '1b92ec7b742bd3de0da756dba6e7ad84c9c599f4b67fc988eba69aadd6c17e44'),
)
OLD_INDEX_SHA = 'e64f89b643f533b39b234bb480540f117ebd4ce0404b55430b49d4d8afe37ef3'
BLOCK_SIZE = 4 * 1024**2
SOURCE = (
    'archive_paths.py', 'core.py', 'device.py', 'guided.py', 'workflow.py', 'platform_tools.py',
    'friendly_errors.py', 'diagnostics.py', 'tests.py', 'guide_tests.py', 'review_regressions.py',
    'manifest.json', 'platform-files.json', 'CrowStart.cs', 'CrowStart.manifest',
    'build_package.py', 'onboarding.py', 'update_tests.py', 'requirements.txt', 'LICENSE', 'THIRD_PARTY_NOTICES.txt',
    'updater.py',
)
REVIEWED = {
    'guided.py', 'workflow.py', 'platform_tools.py', 'manifest.json', 'core.py', 'device.py',
    'guide_tests.py', 'diagnostics.py', 'build_package.py', '从这里开始.txt', 'iLoader-PROVENANCE.json',
    'onboarding.py', 'update_tests.py', '小更新使用说明.txt', 'CrowStart.cs', 'THIRD_PARTY_NOTICES.txt',
    '使用说明.txt', 'updater.py',
}
# Documents the release must ship next to the wizard. The save-bridge page is an
# offline converter by 卟啉君 and is copied as-is (never re-authored here).
DELIVERED_DOCS = ('从这里开始.txt', '使用说明.txt', '小更新使用说明.txt')
SAVE_BRIDGE_NAME = 'SMC-Save-Bridge-offline.html'
LOADER_REPLACEMENTS = {
    'tools/iloader-windows-x64.exe': (
        ROOT / 'upstream-v2.4.9-setup.exe',
        6586331, '3ab7c601cd4c96c4155a4c06e1edaef40e1b10340a337d1b2e11874ac6b251a4',
    ),
    'tools/iloader-runtime-windows-x64.exe': (
        ROOT / 'runtime-verified' / 'iloader.exe',
        26147328, 'd23412fc4223daa61f13d1a9e20fe068a62032b8f59206b8238600ce8df58793',
    ),
    'licenses/iloader-MIT.txt': (
        ROOT / 'upstream-v2.4.9-LICENSE.txt',
        1063, 'c6e929e3490b6475e382b4f74aaddd068deb3bf27cca2109821591e692dfcb3b',
    ),
}
DEADLINE = 0.0


class BuildError(Exception):
    pass


def require(condition, code):
    if not condition:
        raise BuildError(code)


def blocks(stream):
    while True:
        require(time.monotonic() < DEADLINE, 'BUILD_TIMEOUT')
        block = stream.read(BLOCK_SIZE)
        if not block:
            return
        yield block


def hash_stream(stream):
    digest = hashlib.sha256()
    for block in blocks(stream):
        digest.update(block)
    return digest.hexdigest()


def sha(path):
    with path.open('rb') as stream:
        return hash_stream(stream)


def read_json(path, maximum=2 * 1024**2):
    with path.open('rb') as stream:
        payload = stream.read(maximum + 1)
    require(len(payload) <= maximum, 'REPORT_TOO_LARGE')
    return json.loads(payload.decode('utf-8-sig'))


def write_json(path, data):
    with path.open('x', encoding='utf-8') as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2)
        stream.write('\n')


def copy_pinned(source, target, expected, size=None):
    target.parent.mkdir(parents=True, exist_ok=True)
    require(size is None or source.stat().st_size == size, 'INPUT_SIZE')
    digest = hashlib.sha256()
    with source.open('rb') as incoming, target.open('xb') as outgoing:
        for block in blocks(incoming):
            digest.update(block)
            outgoing.write(block)
    require(digest.hexdigest() == expected, 'INPUT_HASH')


def child(command, *, code, timeout, env=None, cwd=None, max_bytes=512 * 1024, returncode=0):
    # Read each stream only to its ceiling plus one sentinel byte. Discard all raw output.
    limit = min(timeout, DEADLINE - time.monotonic())
    require(limit > 0, 'BUILD_TIMEOUT')
    overflow = threading.Event()
    capture_error = threading.Event()
    proc = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, shell=False, env=env, cwd=cwd)

    def drain(stream):
        try:
            with stream:
                remaining = max_bytes
                while remaining >= 0:
                    chunk = stream.read1(min(65536, remaining + 1))
                    if not chunk:
                        return
                    remaining -= len(chunk)
                overflow.set()
                if proc.poll() is None:
                    proc.kill()
        except OSError:
            capture_error.set()

    readers = [threading.Thread(target=drain, args=(stream,), daemon=True)
               for stream in (proc.stdout, proc.stderr)]
    for reader in readers:
        reader.start()
    try:
        proc.wait(timeout=limit)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=5)
        raise BuildError(code + '_TIMEOUT') from None
    for reader in readers:
        reader.join(timeout=2)
    require(not any(reader.is_alive() for reader in readers), code + '_CAPTURE')
    require(not overflow.is_set(), code + '_OUTPUT_LIMIT')
    require(not capture_error.is_set(), code + '_CAPTURE')
    require(proc.returncode == returncode, code + '_FAILED')


def child_env():
    env = {name: value for name, value in os.environ.items()
           if not name.upper().startswith('PYTHON') and name.upper() != 'VIRTUAL_ENV'}
    env.update(TEMP=str(TMP), TMP=str(TMP), PYINSTALLER_CONFIG_DIR=str(BUILD / 'cache'),
               PYTHONDONTWRITEBYTECODE='1')
    return env


def freeze():
    require(not DIST.exists() and not FROZEN_INDEX.exists(), 'FROZEN_TARGET_EXISTS')
    inputs = freeze_inputs()
    command = [sys.executable, '-m', 'PyInstaller', '--noconfirm', '--clean', '--onedir',
               '--windowed', '--name', 'Crow-iOS-Installer', '--distpath', str(DIST.parent),
               '--workpath', str(BUILD / 'work'), '--specpath', str(BUILD),
               '--additional-hooks-dir', str(ROOT / 'hooks'),
               '--add-data', str(ROOT / 'manifest.json') + os.pathsep + '.',
               '--add-data', str(ROOT / 'platform-files.json') + os.pathsep + '.',
               '--hidden-import', 'guide_tests', '--hidden-import', 'tests', '--hidden-import', 'update_tests',
               '--collect-data', 'pymobiledevice3', '--collect-data', 'certifi']
    for excluded in ('IPython', 'av', 'fastapi', 'uvicorn', 'matplotlib', 'pandas', 'scipy',
                     'pytest', 'notebook'):
        command.extend(('--exclude-module', excluded))
    command.append(str(ROOT / 'guided.py'))
    child(command, code='FREEZE', timeout=240, env=child_env(), cwd=BUILD)
    require(inputs == freeze_inputs(), 'FREEZE_INPUT_CHANGED')
    write_json(FROZEN_INDEX, {'inputs': inputs, 'outputs': hash_tree(DIST)})


def freeze_inputs():
    inputs = {name: sha(ROOT / name) for name in sorted(set(SOURCE) | REVIEWED)}
    for folder in ('hooks',):
        inputs.update({f'{folder}/{name}': digest for name, digest in hash_tree(ROOT / folder).items()
                       if '__pycache__/' not in name})
    return inputs


def hash_tree(root):
    return {path.relative_to(root).as_posix(): sha(path) for path in sorted(root.rglob('*')) if path.is_file()}


def public_index():
    old_index_path = OLD / 'FILE_SHA256.json'
    require(sha(old_index_path) == OLD_INDEX_SHA, 'OLD_INDEX_HASH')
    old_index = read_json(old_index_path)
    pairs = {}
    for name, digest in old_index.items():
        if name.split('/')[0] in {'tools', 'licenses', 'sources', 'docs', 'platform-installers', 'game-files'}:
            require(Path(name).as_posix() == name and '..' not in name.split('/') and ':' not in name,
                    'OLD_PATH')
            if name not in LOADER_REPLACEMENTS and name not in {'docs/从这里开始.txt','docs/LocalDevVPN-AppStore.url'}:
                pairs[name] = (OLD / name, None, digest)
    return {**pairs, **LOADER_REPLACEMENTS}


def stage_public_payload():
    require(not OUT.exists() and not ARCHIVE.exists() and not PARTIAL.exists(), 'TARGET_EXISTS')
    public = public_index()
    DELIVER.mkdir(exist_ok=True)
    OUT.mkdir()
    for name, (source, size, digest) in sorted(public.items()):
        copy_pinned(source, OUT / name, digest, size)
    assets = read_json(ROOT / 'manifest.json')
    game_assets = [assets['compatible'], next(row for row in assets['artifacts'] if row['name'] == 'extend.zip')]
    require({name.name for name in (OUT / 'game-files').iterdir()} == {row['name'] for row in game_assets},
            'GAME_ASSET_SET')
    for row in game_assets:
        name = 'game-files/' + row['name']
        require(public[name][2] == row['sha256'] and (OUT / name).stat().st_size == row['bytes'],
                'GAME_ASSET_PIN')
    write_json(BUILD / 'PAYLOAD_READY.json', {'game_assets': [row['name'] for row in game_assets]})


def program_check(args, filename, timeout=60, *, directory=OUT, reports=REPORTS):
    report = reports / filename
    env = child_env()
    env['PATH'] = str(Path(os.environ['SYSTEMROOT']) / 'System32')
    with tempfile.TemporaryDirectory(prefix='Crow-新手 中文路径-', dir=TMP) as cwd:
        child([str(directory / 'Crow-iOS-Installer.exe'), *args, '--result-file', str(report)],
              code='FROZEN_CHECK', timeout=timeout, cwd=cwd, env=env)
    result = read_json(report)
    require(result.get('version') == VERSION, 'FROZEN_VERSION')
    return result


def check_launcher(runtime_manifest, directory=OUT, reports=REPORTS):
    launcher = directory / '启动安装向导.exe'
    require(not launcher.exists(), 'LAUNCHER_EXISTS')
    compiler = Path(os.environ['WINDIR']) / 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
    child([str(compiler), '/nologo', '/target:winexe', '/platform:anycpu', '/optimize+', '/codepage:65001',
           '/reference:System.Windows.Forms.dll', '/reference:System.Web.Extensions.dll',
           '/win32manifest:' + str(ROOT / 'CrowStart.manifest'),
           '/resource:' + str(runtime_manifest) + ',Crow.BaseFiles.json',
           '/out:' + str(launcher), str(ROOT / 'CrowStart.cs')],
          code='COMPILER', timeout=30, env=child_env())
    report = reports / 'native-preflight.json'
    child([str(launcher), '--check', '--report', str(report)], code='NATIVE_CHECK', timeout=60)
    result = read_json(report)
    require(result.get('status') == 'READY' and result.get('device_or_network_operations') == 0
            and result.get('launcher_version') == VERSION and result.get('edition') == ('update' if directory == UPDATE else 'full'),
            'NATIVE_REPORT')
    return result


def verified_review():
    review = read_json(REVIEW, 65536)
    pins = review['reviewed_file_sha256']
    require(review['accepted'] is True and review['must_fix'] == [] and set(pins) == REVIEWED, 'REVIEW_SCOPE')
    for name, digest in pins.items():
        require(sha(ROOT / name) == digest, 'REVIEW_HASH')
    return review


def private_path(name):
    parts = name.casefold().split('/')
    return (parts[-1].endswith(('.mobiledevicepairing', '.p12', '.mov', '.mp4', '.log'))
            or parts[-1] in {'smc_login.json', 'pairingfile_remoterp.plist', 'pairingfile_lockdown.plist'}
            or 'private-backups' in parts)


def write_archive(path, directory, hashes, compress=False):
    with zipfile.ZipFile(path, 'x', compression=zipfile.ZIP_STORED, allowZip64=True) as archive:
        for name in sorted(hashes):
            source = directory / name
            member = zipfile.ZipInfo.from_file(source, arcname=f'{directory.name}/{name}')
            if compress:
                member.compress_type = zipfile.ZIP_DEFLATED
            with source.open('rb') as incoming, archive.open(member, 'w', force_zip64=True) as outgoing:
                for block in blocks(incoming):
                    outgoing.write(block)


def verify_archive(path, prefix, hashes):
    with zipfile.ZipFile(path) as archive:
        expected = {f'{prefix}/{name}': digest for name, digest in hashes.items()}
        require(sorted(archive.namelist()) == sorted(expected), 'ARCHIVE_MEMBERS')
        for name, digest in expected.items():
            with archive.open(name) as stream:
                require(hash_stream(stream) == digest, 'ARCHIVE_HASH')


def release():
    import onboarding
    review = verified_review()
    require((BUILD / 'PAYLOAD_READY.json').is_file() and not ARCHIVE.exists() and not PARTIAL.exists()
            and not ARCHIVE.with_suffix('.zip.sha256.txt').exists() and not (BUILD / 'DELIVERY.json').exists(),
            'RELEASE_INPUTS')
    frozen = read_json(FROZEN_INDEX)
    require(frozen['inputs'] == freeze_inputs() and frozen['outputs'] == hash_tree(DIST), 'FROZEN_INDEX_MISMATCH')
    require({name.split('/')[0] for name in frozen['outputs']} == {'_internal', 'Crow-iOS-Installer.exe'},
            'FROZEN_TOP_LEVEL')
    expected = {name: digest for name, (_, _, digest) in public_index().items()}
    require({path.relative_to(OUT).as_posix() for path in OUT.rglob('*') if path.is_file()} == set(expected),
            'PUBLIC_MEMBER_SET')
    REPORTS.mkdir()
    shutil.copytree(DIST / '_internal', OUT / '_internal')
    shutil.copy2(DIST / 'Crow-iOS-Installer.exe', OUT / 'Crow-iOS-Installer.exe')
    (OUT / 'source').mkdir()
    for name in SOURCE:
        shutil.copy2(ROOT / name, OUT / 'source' / name)
    shutil.copytree(ROOT / 'hooks', OUT / 'source' / 'hooks', ignore=shutil.ignore_patterns('__pycache__'))
    for name in ('LICENSE', 'THIRD_PARTY_NOTICES.txt'):
        shutil.copy2(ROOT / name, OUT / name)
    copy_pinned(ROOT / '从这里开始.txt', OUT / 'docs' / '从这里开始.txt',
                review['reviewed_file_sha256']['从这里开始.txt'])
    # 使用说明.txt is the click-by-click manual and must ship with every package.
    copy_pinned(ROOT / '使用说明.txt', OUT / 'docs' / '使用说明.txt',
                review['reviewed_file_sha256']['使用说明.txt'])
    shutil.copy2(ROOT / '小更新使用说明.txt', OUT / 'docs' / '小更新使用说明.txt')
    # The offline save-bridge converter (卟啉君工具箱) is shipped as-is so account
    # backups can be converted between PC / Android / iOS without any upload.
    bridge = ROOT / 'docs' / SAVE_BRIDGE_NAME
    require(bridge.is_file(), 'SAVE_BRIDGE_MISSING')
    shutil.copy2(bridge, OUT / 'docs' / SAVE_BRIDGE_NAME)
    with (OUT / 'docs' / '全能签与账号指南.txt').open('x', encoding='utf-8-sig') as manual:
        manual.write(onboarding.manual_text())
    shutil.copy2(ROOT / 'iLoader-PROVENANCE.json', OUT / 'sources' / 'iLoader-PROVENANCE.json')

    hashes = hash_tree(OUT)
    require(not any(private_path(name) for name in hashes), 'PRIVATE_MEMBER')
    require(not any('localdevvpn' in name.lower() for name in hashes), 'OUTDATED_LINK')
    for name, digest in {**expected, **frozen['outputs']}.items():
        require(hashes.get(name) == digest, 'STAGED_PIN')
    for row in read_json(ROOT / 'platform-files.json'):
        require(hashes['platform-installers/' + row['name']] == row['sha256'], 'VENDOR_PIN')
    signatures = read_json(OUT / 'sources' / 'PLATFORM_SIGNATURES.json')
    require(len(signatures) == 3 and all(row['status'] == 'Valid' for row in signatures), 'VENDOR_SIGNATURE_REPORT')
    require(hashes['_internal/manifest.json'] == hashes['source/manifest.json'], 'FROZEN_MANIFEST_PIN')
    manifest_path = BUILD / 'RUNTIME_FILES_SHA256.json'
    write_json(manifest_path, {name: digest for name, digest in hashes.items() if not name.startswith('game-files/')})
    native = check_launcher(manifest_path)
    selftest = program_check(['--self-test'], 'frozen-tests.json')
    require(selftest['passed'] >= 86 and selftest['failures'] == 0 and selftest['official_installer_executions'] == 0, 'SELFTEST_REPORT')
    tools, ui = verify_edition(OUT, REPORTS, OUT)
    components = program_check(['--inspect-components'], 'component-detection.json')
    local = program_check(['--audit-files', str(OUT / 'game-files')], 'local-guard.json', timeout=180)
    require(local.get('local_files') == 'passed' and local.get('network_and_process_guard') is True
            and local.get('device_operations') == 0, 'PUBLIC_PAYLOAD_REPORT')
    for name, digest in review['reviewed_file_sha256'].items():
        require(sha(ROOT / name) == digest, 'REVIEW_CHANGED_DURING_BUILD')
    validation = {
        'version': VERSION, 'edition': 'full', 'frozen_tests': selftest, 'native_launcher': native,
        'tool_check': tools, 'window_layout': ui,
        'full_payload_with_network_and_process_guard': local,
        'component_detection_on_build_pc': components,
        'same_vendor_binaries_as_0.3.0_with_recorded_valid_signatures': signatures,
        'independent_review': review,
        'full_device_installation': 'NOT_PERFORMED',
        'prior_iPhone_session': 'iLoader 2.4.1 and bundled SideStore tested, game installed and refreshed after USB unplug',
        'phone_refresh_guide_requires_existing_LocalDevVPN': True,
        'pc_renewal_confirms_account_and_app_not_signature_expiry': True,
        'accounts_pairing_or_backup_files_packaged': False,
    }
    write_json(OUT / 'VALIDATION.json', validation)
    for name in ('启动安装向导.exe', 'VALIDATION.json'):
        hashes[name] = sha(OUT / name)
    write_json(OUT / 'FILE_SHA256.json', hashes)
    hashes['FILE_SHA256.json'] = sha(OUT / 'FILE_SHA256.json')
    actual = {path.relative_to(OUT).as_posix() for path in OUT.rglob('*') if path.is_file()}
    require(actual == set(hashes), 'STAGE_MEMBER_SET')
    print('ZIP_WRITE', flush=True)
    write_archive(PARTIAL, OUT, hashes)
    print('ZIP_VERIFY', flush=True)
    verify_archive(PARTIAL, OUT.name, hashes)
    digest = sha(PARTIAL)
    size = PARTIAL.stat().st_size
    PARTIAL.rename(ARCHIVE)
    with ARCHIVE.with_suffix('.zip.sha256.txt').open('x', encoding='ascii') as stream:
        stream.write(f'{digest}  {ARCHIVE.name}\n')
    write_json(BUILD / 'DELIVERY.json', {'file': str(ARCHIVE), 'bytes': size, 'sha256': digest, 'index_sha256': hashes['FILE_SHA256.json'],
                                        'members': len(hashes), 'passed': selftest['passed']})


def verify_edition(directory, reports, base):
    options = {'directory': directory, 'reports': reports}
    tools = program_check(['--inspect-tools', str(base)], 'tools.json', **options)
    require(tools['loader_version'] == '2.4.9' and tools['compact'] is (directory == UPDATE)
            and tools['tools']['iloader_runtime'] == 'iloader-runtime-windows-x64.exe'
            and tools['offline_help_matches_ui'] is True and tools['device_operations'] == 0
            and len(tools['components']) == 3, 'TOOL_REPORT')
    ui = program_check(['--check-ui'], 'layout.json', **options)
    require(ui['passed'] is True and ui['pages'] == 4 and ui['compact'] is (directory == UPDATE)
            and ui['device_operations'] == 0, 'LAYOUT_REPORT')
    return tools, ui


def old_bases(expected):
    pairs = {}
    for directory, version, pin in BASES:
        base = RECOVERED / directory / ('Crow-iOS-All-in-One-' + version)
        index = base / 'FILE_SHA256.json'
        require(sha(index) == pin, 'BASE_INDEX')
        old = read_json(index)
        require(all(old.get(name) == digest and (base / name).is_file()
                    and (base / name).stat().st_size == (OUT / name).stat().st_size
                    for name, digest in expected.items()), 'BASE_COMPATIBILITY')
        pairs[directory] = base
    return pairs


def update():
    review = verified_review()
    require(not any(p.exists() for p in (UPDATE, SMALL, SMALL_PARTIAL, SMALL_REPORTS,
           SMALL.with_suffix('.zip.sha256.txt'), BUILD / 'DELIVERY-small.json')), 'UPDATE_EXISTS')
    released = read_json(BUILD / 'DELIVERY.json')
    require(ARCHIVE.stat().st_size == released['bytes'] and sha(ARCHIVE) == released['sha256']
            and sha(OUT / 'FILE_SHA256.json') == released['index_sha256'], 'FULL_INPUT')
    index = read_json(OUT / 'FILE_SHA256.json')
    require(sha(OUT / 'VALIDATION.json') == index['VALIDATION.json']
            and read_json(OUT / 'VALIDATION.json')['independent_review'] == review, 'FULL_REVIEW')
    reuse = {name: digest for name, digest in index.items()
             if name.startswith(('game-files/', 'platform-installers/'))}
    require(len(reuse) == 5, 'BASE_SIZE')
    bases = old_bases(reuse)
    last = bases[BASES[-1][0]]
    hashes = {name: digest for name, digest in index.items()
              if name not in reuse and name not in ('启动安装向导.exe', 'VALIDATION.json')}
    require(not any(private_path(n) or Path(n).is_absolute() or ':' in n or '..' in Path(n).parts
                    or Path(n).as_posix() != n for n in hashes), 'UPDATE_MEMBER')
    UPDATE.mkdir()
    SMALL_REPORTS.mkdir()
    for name, digest in hashes.items():
        copy_pinned(OUT / name, UPDATE / name, digest)
    marker = '小更新使用说明.txt'
    hashes[marker] = review['reviewed_file_sha256'][marker]
    copy_pinned(ROOT / marker, UPDATE / marker, hashes[marker])
    manifest = BUILD / 'RUNTIME_SMALL_SHA256.json'
    write_json(manifest, hashes)
    native = check_launcher(manifest, UPDATE, SMALL_REPORTS)
    options = {'directory': UPDATE, 'reports': SMALL_REPORTS}
    test = program_check(['--self-test'], 'frozen-tests.json', **options)
    require(test['passed'] == released['passed'] and test['failures'] == 0
            and test['actual_device_operations'] == 0 and test['official_installer_executions'] == 0, 'UPDATE_TESTS')
    tools, ui = verify_edition(UPDATE, SMALL_REPORTS, last)
    audit = program_check(['--audit-files', str(last / 'game-files')], 'base-audit.json', 180, **options)
    require(audit.get('local_files') == 'passed' and audit.get('network_and_process_guard') is True
            and audit.get('device_operations') == 0, 'UPDATE_AUDIT')
    require(verified_review() == review, 'UPDATE_REVIEW')
    write_json(UPDATE / 'VALIDATION.json', {
        'edition': 'update', 'version': VERSION, 'independent_review': review, 'native_launcher': native,
        'frozen_tests': test, 'tool_check': tools, 'window_layout': ui,
        'old_indexes_matching_game_files_and_component_pins': list(bases),
        'local_file_and_component_hash_audit_on_0.4.2': audit,
        'full_device_installation': 'NOT_PERFORMED', 'accounts_pairing_or_backup_files_packaged': False})
    for name in ('启动安装向导.exe', 'VALIDATION.json'):
        hashes[name] = sha(UPDATE / name)
    require(hash_tree(UPDATE) == hashes, 'UPDATE_TREE')
    write_json(UPDATE / 'FILE_SHA256.json', hashes)
    hashes['FILE_SHA256.json'] = sha(UPDATE / 'FILE_SHA256.json')
    write_archive(SMALL_PARTIAL, UPDATE, hashes, compress=True)
    verify_archive(SMALL_PARTIAL, UPDATE.name, hashes)
    digest = sha(SMALL_PARTIAL)
    SMALL_PARTIAL.rename(SMALL)
    with SMALL.with_suffix('.zip.sha256.txt').open('x', encoding='ascii') as stream:
        stream.write(f'{digest}  {SMALL.name}\n')
    write_json(BUILD / 'DELIVERY-small.json', {'file': str(SMALL), 'bytes': SMALL.stat().st_size, 'sha256': digest,
                'index_sha256': hashes['FILE_SHA256.json'], 'members': len(hashes), 'passed': test['passed']})


def smoke():
    def must_fail(code, operation):
        try:
            operation()
        except BuildError as err:
            require(str(err) == code, 'SMOKE_WRONG_ERROR')
        else:
            raise BuildError('SMOKE_EXPECTED_ERROR')

    with tempfile.TemporaryDirectory(dir=TMP) as directory:
        root = Path(directory)
        (root / '中文.txt').write_bytes(b'test')
        hashes = {'中文.txt': sha(root / '中文.txt')}
        nested = root / 'docs' / '从这里开始.txt'
        copy_pinned(root / '中文.txt', nested, hashes['中文.txt'])
        require(sha(nested) == hashes['中文.txt'], 'MANUAL_COPY')
        path = root / 'sample.zip'
        write_archive(path, root, hashes)
        verify_archive(path, root.name, hashes)
        small = root / 'test-small.zip'
        write_archive(small, root, hashes, compress=True)
        verify_archive(small, root.name, hashes)
        require(private_path('a/smc_login.json') and private_path('a/test.p12')
                and not private_path('docs/全能签与账号指南.txt'), 'PRIVATE_TEST')
        must_fail('ARCHIVE_HASH', lambda: verify_archive(path, root.name, {'中文.txt': '0' * 64}))
        must_fail('ARCHIVE_MEMBERS', lambda: verify_archive(path, root.name, {}))
        must_fail('SMOKE_OUTPUT_LIMIT', lambda: child([sys.executable, '-h'], code='SMOKE', timeout=4,
                                                     max_bytes=8))
        must_fail('SMOKE_OUTPUT_LIMIT', lambda: child([sys.executable, '--crow-unknown-option'], code='SMOKE',
                                                     timeout=4, max_bytes=8))
        must_fail('SMOKE_FAILED', lambda: child([sys.executable, '--crow-unknown-option'], code='SMOKE', timeout=4))
        must_fail('SMOKE_TIMEOUT', lambda: child([sys.executable, '-B', str(Path(__file__).resolve()),
                                                 'smoke-wait'], code='SMOKE', timeout=0.1))


def main():
    global DEADLINE
    if sys.argv[1:] == ['smoke-wait']:
        time.sleep(2)
        return 0
    actions = {'smoke': (smoke, 30), 'payload': (stage_public_payload, 360),
               'freeze': (freeze, 260), 'release': (release, 600), 'update': (update, 480)}
    if len(sys.argv) != 2 or sys.argv[1] not in actions:
        print('INVALID_ACTION', file=sys.stderr)
        return 2
    action, seconds = actions[sys.argv[1]]
    timer = threading.Timer(seconds + 3, os._exit, (124,))
    timer.daemon = True
    timer.start()
    DEADLINE = time.monotonic() + seconds
    try:
        TMP.mkdir(parents=True, exist_ok=True)
        action()
    except BuildError as err:
        print(str(err), file=sys.stderr)
        return 1
    except BaseException as err:
        print('BUILD_' + type(err).__name__[:36], file=sys.stderr)
        return 1
    print('BUILD_OK')
    return 0


if __name__ == '__main__':
    status_fd = os.dup(1)
    with open(os.devnull, 'wb') as sink:
        os.dup2(sink.fileno(), 1)
        os.dup2(sink.fileno(), 2)
    def print(value, **_):
        os.write(status_fd, (str(value)[:52] + '\n').encode('ascii', 'replace'))
    os._exit(main())
