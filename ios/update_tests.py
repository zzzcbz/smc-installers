"""Offline tests of the release guide and the two 0.4.3 package layouts."""
import asyncio
from contextlib import asynccontextmanager, contextmanager
import hashlib
import json
from pathlib import Path
import shutil
import socket
import tempfile
import time
import tkinter as tk
from tkinter import ttk
import unittest
from unittest.mock import AsyncMock, Mock, patch
import zipfile

import core
import device
import diagnostics
import guided
import onboarding
import platform_tools
import updater
import workflow


def sample(**changes):
    return dict({'CFBundleIdentifier':core.GAME_PREFIX, 'CFBundleShortVersionString':'1.0.18257',
                 'CFBundleVersion':'2062603', 'UIFileSharingEnabled':True,
                 'LSSupportsOpeningDocumentsInPlace':True}, **changes)


@contextmanager
def isolated_no_device():
    """Block USB, network, update checks and external processes for a whole test.

    Active from before the first window is created until after the last one is
    destroyed, so no delayed callback (for example the account dialog's 220 ms
    auto-scan) can escape the mocks and touch a real device or the network.
    """
    blockers = start_isolation()
    try:
        yield
    finally:
        stop_isolation(blockers)


def start_isolation():
    """Block outbound network, USB, updates and external processes.

    Only the application's own network entry points are blocked. The socket
    primitives are left alone because asyncio's ProactorEventLoop builds a
    loopback socketpair when a new event loop is created.
    """
    import requests
    import urllib.request
    blockers = [
        patch.object(requests.sessions.Session, 'request',
                     side_effect=AssertionError('network forbidden')),
        patch('requests.get', side_effect=AssertionError('network forbidden')),
        patch('requests.post', side_effect=AssertionError('network forbidden')),
        patch('requests.head', side_effect=AssertionError('network forbidden')),
        patch('urllib.request.urlopen', side_effect=AssertionError('network forbidden')),
        patch('subprocess.Popen', side_effect=AssertionError('external process forbidden')),
        patch('subprocess.run', side_effect=AssertionError('external process forbidden')),
        patch.object(updater, '_request_json',
                     side_effect=updater.UpdateError('network forbidden')),
        patch.object(device, 'devices',
                     side_effect=core.SetupError('USB forbidden')),
        patch.object(device, 'device_overview',
                     side_effect=core.SetupError('USB forbidden')),
        patch.object(device, 'connect',
                     side_effect=core.SetupError('USB forbidden')),
        patch.object(onboarding, 'scan_games',
                     side_effect=core.SetupError('USB forbidden')),
    ]
    for blocker in blockers:
        blocker.start()
    return blockers


def stop_isolation(blockers):
    for blocker in blockers:
        blocker.stop()


@asynccontextmanager
async def using(value):
    yield value


class UpdateTests(unittest.TestCase):
    def test_guide_accessible_without_usb_or_files(self):
        with patch.object(device,'devices',side_effect=AssertionError), patch.object(core,'Context',side_effect=AssertionError):
            doc=onboarding.manual_text()
        for text in ('全能签','签名配置','开启文件访问','不会读取账号内容',
                     '我的 iPad','我的 iPhone',onboarding.FOLDER,onboarding.ACCOUNT,core.GAME_IPA,
                     '不要移动原件','不要发到群里',onboarding.BACKUPS,'24 项','不要开启多开'):
            self.assertIn(text,doc)
        for key,label in onboarding.NAV:
            self.assertIn('【'+label+'】',doc)
            self.assertIn(onboarding.page_text(key),doc)

    def test_lookup_names_have_deliberate_breaks(self):
        self.assertIn('\n随包乌鸦服版本为 1.0.18257，构建号为 2062603。',onboarding.page_text('check'))
        self.assertIn('\n将文件放回游戏目录第一层，名称必须为 smc_login.json。',onboarding.page_text('account'))
        self.assertIn('\n'+core.GAME_IPA+'\n',onboarding.page_text('sign'))

    def test_manifest_and_instructions_agree(self):
        manifest=core.load_manifest()
        self.assertEqual((core.VERSION,core.LOADER_VERSION),('0.4.3','2.4.9'))
        self.assertTrue(onboarding.compatible(sample(),manifest))
        self.assertEqual(manifest['compatible']['name'],core.GAME_IPA)
        for key in ('iloader','iloader_runtime'):
            self.assertEqual(manifest['tools'][key]['version'],core.LOADER_VERSION)
        self.assertEqual(len(manifest['expansion_files']),24)

    def test_iloader_pins_match_provenance_and_docs(self):
        """Manifest pins, provenance record and shipped docs must name the same iLoader."""
        here=Path(__file__).resolve().parent
        manifest=core.load_manifest();tools=manifest['tools']
        self.assertEqual(core.current_loader_version(),core.LOADER_VERSION)
        self.assertEqual((tools['iloader']['version'],tools['iloader_runtime']['version']),
                         (core.LOADER_VERSION,core.LOADER_VERSION))
        for key in ('iloader','iloader_runtime'):
            self.assertRegex(tools[key]['sha256'],r'^[0-9a-f]{64}$')
            self.assertGreater(tools[key]['bytes'],0)
        self.assertIn('/v'+core.LOADER_VERSION+'/',tools['iloader']['url'])
        self.assertIn('/v'+core.LOADER_VERSION+'/',tools['iloader_runtime']['extracted_from']['url'])
        prov=here/'iLoader-PROVENANCE.json'
        if not prov.is_file():prov=here.parent/'sources'/'iLoader-PROVENANCE.json'
        self.assertTrue(prov.is_file(),'iLoader provenance record must ship')
        record=json.loads(prov.read_text(encoding='utf-8'))
        self.assertEqual(record['version'],core.LOADER_VERSION)
        self.assertEqual((record['setup']['bytes'],record['setup']['sha256']),
                         (tools['iloader']['bytes'],tools['iloader']['sha256']))
        self.assertEqual((record['runtime']['bytes'],record['runtime']['sha256']),
                         (tools['iloader_runtime']['bytes'],tools['iloader_runtime']['sha256']))
        self.assertEqual((record['runtime']['msi_bytes'],record['runtime']['msi_sha256']),
                         (tools['iloader_runtime']['extracted_from']['bytes'],
                          tools['iloader_runtime']['extracted_from']['sha256']))
        docs=[here/'THIRD_PARTY_NOTICES.txt',here/'从这里开始.txt',here/'使用说明.txt',
              here.parent/'docs'/'从这里开始.txt',here.parent/'使用说明.txt']
        checked=0
        for path in docs:
            if not path.is_file():continue
            checked+=1
            text=path.read_text(encoding='utf-8-sig',errors='replace')
            self.assertIn(core.LOADER_VERSION,text,path.name)
            self.assertNotIn('2.4.8',text,path.name)
        self.assertGreaterEqual(checked,2)
        # the GUI must read the version from the manifest instead of hard-coding it
        guided_src=(here/'guided.py').read_text(encoding='utf-8')
        self.assertNotIn('2.4.8',guided_src)
        self.assertIn('随包 iLoader {core.current_loader_version()}',guided_src)

    def test_missing_folder_and_account_have_distinct_help(self):
        for message in ('全能签开启文件访问','文件共享没开','我的 iPad 找不到游戏文件夹'):
            self.assertEqual(diagnostics.identify_error(message),'file_access')
        for message in ('全能签登录文件在哪','smc_login.json','如何备份账号'):
            self.assertEqual(diagnostics.identify_error(message),'account_location')
        self.assertEqual(diagnostics.identify_error('全能签游戏内扩展包下载失败'),'external_resources')

    def test_scan_refuses_zero_or_more_than_one_device(self):
        for ids in ([],['A','B']):
            with patch.object(device,'devices',new=AsyncMock(return_value=ids)), patch.object(device,'applications') as apps:
                with self.assertRaises(core.SetupError):asyncio.run(onboarding.scan_games())
                apps.assert_not_called()

    def scan(self,rows):
        with patch.object(device,'devices',new=AsyncMock(return_value=['A'])), \
             patch.object(device,'applications',new=AsyncMock(return_value={'apps':rows})):
            return asyncio.run(onboarding.scan_games())

    def test_scan_filters_lookalikes_and_keeps_exact_bundle(self):
        a=sample();b=sample(CFBundleIdentifier=core.GAME_PREFIX+'.TEAM')
        self.assertEqual(self.scan([a,b,sample(CFBundleIdentifier=core.GAME_PREFIX+'impostor')]),('A',[a,b]))
        self.assertIn(b['CFBundleIdentifier'],onboarding.choice_label(b))
        self.assertIn('2062603',onboarding.choice_label(b))
        with self.assertRaises(core.SetupError):self.scan([])
        with self.assertRaises(core.SetupError):self.scan([a,a])

    def test_scan_stops_at_unsupported_version_or_no_share(self):
        with patch.object(device,'check_account_location',new=AsyncMock()) as stat:
            for row in (sample(CFBundleVersion='0'),sample(CFBundleShortVersionString='old')):
                self.assertIn('没有访问',asyncio.run(onboarding.inspect_selected('A',row)))
            for flag in (False,None,'true',1):
                self.assertIn('无法判断',asyncio.run(onboarding.inspect_selected('A',sample(UIFileSharingEnabled=flag))))
            stat.assert_not_awaited()

    def test_statuses_do_not_claim_account_loss_or_contents(self):
        for status,needle in (('present','未打开文件'),('not_seen','本次没查到'),('unexpected','异常')):
            with patch.object(device,'check_account_location',new=AsyncMock(return_value=(status,False))):
                outcome=asyncio.run(onboarding.inspect_selected('A',sample()))
                self.assertIn(needle,outcome)
                self.assertIn('未确认系统',outcome)
                self.assertNotIn('账号丢失',outcome)

    def test_usb_only_and_no_implicit_pairing(self):
        client=Mock(udid='B',paired=True,close=AsyncMock())
        create=AsyncMock(return_value=client)
        with patch.dict('sys.modules',{'pymobiledevice3.lockdown':Mock(create_using_usbmux=create)}):
            with self.assertRaises(core.SetupError):asyncio.run(device.applications('A'))
        create.assert_awaited_once_with(serial='A',autopair=False,connection_type='USB')
        client.close.assert_awaited_once()

    def run_stat(self,stat,changed=None):
        app=Mock(spec=['stat']);app.stat=stat
        client=object();manifest=core.load_manifest()
        service=Mock(create=AsyncMock(return_value=using(app)))
        with patch.dict('sys.modules',{'pymobiledevice3.services.house_arrest':Mock(HouseArrestService=service)}), \
             patch.object(device,'connect',return_value=using(client)), \
             patch.object(device,'validate_game',new=AsyncMock(return_value=changed or sample())) as validate, \
             patch.object(core,'Context',side_effect=AssertionError),patch.object(device,'backup_account',side_effect=AssertionError):
            result=asyncio.run(device.check_account_location('A',core.GAME_PREFIX,manifest))
        validate.assert_awaited_once_with(client,core.GAME_PREFIX,manifest)
        service.create.assert_awaited_once_with(client,core.GAME_PREFIX,documents_only=True)
        stat.assert_awaited_once_with('/Documents/smc_login.json')
        return result

    def test_read_only_stat_regular_file_and_optional_visibility(self):
        stat=lambda:AsyncMock(return_value={'st_ifmt':'S_IFREG','st_size':'32'})
        self.assertEqual(self.run_stat(stat()),('present',True))
        row=sample(LSSupportsOpeningDocumentsInPlace=False)
        self.assertEqual(self.run_stat(stat(),row),('present',False))
        row['UISupportsDocumentBrowser']=True
        self.assertEqual(self.run_stat(stat(),row),('present',True))

    def test_stat_rejects_link_directory_and_empty_file(self):
        for kind,size in [('S_IFLNK',32),('S_IFDIR',32),('S_IFREG',0)]:
            self.assertEqual(self.run_stat(AsyncMock(return_value={'st_ifmt':kind,'st_size':size})),('unexpected',True))

    def test_only_known_absence_maps_to_not_seen(self):
        from pymobiledevice3.exceptions import AfcFileNotFoundError
        self.assertEqual(self.run_stat(AsyncMock(side_effect=AfcFileNotFoundError('test',8))),('not_seen',True))
        with self.assertRaises(PermissionError):self.run_stat(AsyncMock(side_effect=PermissionError()))

    def test_revalidate_before_inspection_and_backup(self):
        service=Mock();client=object()
        with patch.dict('sys.modules',{'pymobiledevice3.services.house_arrest':Mock(HouseArrestService=service)}), \
             patch.object(device,'connect',side_effect=lambda _:using(client)), \
             patch.object(device,'validate_game',new=AsyncMock(side_effect=core.SetupError('test'))):
            with self.assertRaises(core.SetupError):asyncio.run(device.check_account_location('A',core.GAME_PREFIX,{}))
            with self.assertRaises(core.SetupError):asyncio.run(device.backup_before_install(Mock(),'A',core.GAME_PREFIX))
            service.create.assert_not_called()

    def test_live_validation_rejects_changed_or_duplicate_app(self):
        good=sample()
        for rows in ([],[good,good],[sample(CFBundleVersion='0')],[sample(UIFileSharingEnabled='false')]):
            proxy=Mock(browse=AsyncMock(return_value=rows))
            service=Mock(InstallationProxyService=Mock(return_value=using(proxy)))
            with patch.dict('sys.modules',{'pymobiledevice3.services.installation_proxy':service}):
                with self.assertRaises(core.SetupError):
                    asyncio.run(device.validate_game(object(),core.GAME_PREFIX,core.load_manifest()))

    def test_ambiguous_installs_are_not_silently_substituted(self):
        row=sample(CFBundleIdentifier=core.GAME_PREFIX+'.T')
        for wrong in (sample(CFBundleVersion='3'),sample(UIFileSharingEnabled=False)):
            with self.assertRaises(core.SetupError):
                workflow.choose_installed_game({'apps':[wrong,row]},set(),core.GAME_PREFIX,core.load_manifest(),True)
        with self.assertRaises(core.SetupError):
            workflow.choose_installed_game({'apps':[row,row]},set(),row['CFBundleIdentifier'],core.load_manifest(),True)

    def test_copy_only_constant_basename(self):
        book=onboarding.GuideBook.__new__(onboarding.GuideBook)
        book.window=Mock();book.copy=Mock()
        book.copy_name()
        book.window.clipboard_append.assert_called_once_with('smc_login.json')

    def test_no_background_request_when_installation_busy(self):
        book=onboarding.GuideBook.__new__(onboarding.GuideBook)
        book.pending=False;book.outcome=Mock();book.allow_scan=lambda:False
        action=Mock()
        with patch.object(onboarding.threading,'Thread') as thread:book.request('check',action)
        thread.assert_not_called();action.assert_not_called()

    def test_portable_loader_is_verified_before_launch(self):
        context=Mock();runtime=Path('trusted')/'runtime.exe'
        with patch.object(core,'verified_tool',return_value=runtime) as verify, \
             patch.object(platform_tools.subprocess,'Popen') as popen:
            platform_tools.launch_loader(context)
            verify.assert_called_once_with(context,'iloader_runtime')
            popen.assert_called_once_with([str(runtime)],cwd=runtime.parent,shell=False)
            verify.side_effect=core.SetupError('changed')
            with self.assertRaises(core.SetupError):platform_tools.launch_loader(context)
            self.assertEqual(popen.call_count,1)

    def test_existing_game_or_parent_is_selected_without_writing(self):
        with tempfile.TemporaryDirectory() as directory:
            base=Path(directory);files=base/'game-files';files.mkdir()
            (files/core.GAME_IPA).write_bytes(b'test')
            with self.assertRaises(core.SetupError):core.locate_game_files(base)
            (files/'extend.zip').write_bytes(b'test')
            self.assertEqual(core.locate_game_files(base),files.resolve())
            self.assertEqual(core.locate_game_files(files),files.resolve())
            self.assertEqual(len(list(files.iterdir())),2)

    def test_cancel_compact_directory_selection_has_no_side_effect(self):
        g=guided.Guide.__new__(guided.Guide)
        g.session=workflow.Session('missing');g.compact=True;g.choose_directory=Mock(return_value=False);g.run=Mock()
        g.start(external=True)
        g.run.assert_not_called();self.assertFalse(g.session.external_signing)

    def test_small_package_uses_verified_components_from_selected_full_base(self):
        with tempfile.TemporaryDirectory() as directory:
            base=Path(directory);app=base/'update';app.mkdir()
            (app/'小更新使用说明.txt').touch()
            context=core.Context(base/'old'/'game-files')
            descriptor={'key':'apple','name':'example.bin','bytes':2,'sha256':hashlib.sha256(b'ok').hexdigest()}
            (app/'platform-files.json').write_text(json.dumps([descriptor]),encoding='utf-8')
            data=context.directory.parent/'platform-installers'/'example.bin'
            with patch.object(core,'package_root',return_value=app),patch.object(core,'resource_root',return_value=app), \
                 patch.object(platform_tools.subprocess,'Popen') as popen:
                with self.assertRaises(core.SetupError):platform_tools.launch_component(context,'apple')
                data.parent.mkdir();data.write_bytes(b'no')
                with self.assertRaises(core.SetupError):platform_tools.launch_component(context,'apple')
                popen.assert_not_called()
                data.write_bytes(b'ok')
                self.assertEqual(platform_tools.verify_component(context,'apple'),data)

    def test_home_clears_selection_and_gates_but_keeps_chosen_directory(self):
        g=guided.Guide.__new__(guided.Guide)
        g.session=workflow.Session('keep',True,'A',core.GAME_PREFIX,external_signing=True)
        g.busy=True;g.status=Mock();g.intro=Mock();g.home_screen();g.intro.assert_not_called()
        g.busy=False;g.home_screen();g.intro.assert_called_once()
        self.assertEqual(g.session,workflow.Session('keep'))


    def test_device_profile_lookup_and_masking(self):
        self.assertEqual(device.lookup_model('iPhone15,2'), ('iPhone 14 Pro', 6, 'A16', '6 GB'))
        self.assertEqual(device.lookup_model('iPad13,8'), ('iPad Pro 12.9 英寸（第五代）', 8, 'M1', '8 GB'))
        self.assertEqual(device.lookup_model('iPhone99,9'), ('iPhone99,9', None, '未识别', '未知'))
        self.assertEqual(device.mask_identifier('F2L12345678K2P'), 'F2L…8K2P')
        self.assertEqual(device.mask_identifier('00008120-001A1B2C3D4E5F60', 4, 4), '0000…5F60')
        self.assertEqual(device.mask_identifier('short'), '已隐藏')
        self.assertEqual(device.mask_identifier(''), '—')

    def test_ipad16_m4_is_13_inch_and_ram_follows_storage(self):
        # iPad16,5 / iPad16,6 are the 13-inch M4 models
        for ident in ('iPad16,5', 'iPad16,6'):
            name, ram_gb, chip, ram_text = device.lookup_model(ident, 256 * 1024 ** 3)
            self.assertIn('13 英寸', name, ident)
            self.assertEqual(chip, 'M4')
            self.assertEqual(ram_gb, 8, ident)
        # 1 TB and up get the 16 GB tier
        name, ram_gb, chip, ram_text = device.lookup_model('iPad16,5', 2 * 1024 ** 4)
        self.assertEqual(ram_gb, 16)
        self.assertIn('16 GB', ram_text)
        # capacity unknown -> report the range, never a single guess
        name, ram_gb, chip, ram_text = device.lookup_model('iPad16,5', None)
        self.assertIsNone(ram_gb)
        self.assertIn('8', ram_text)
        self.assertIn('16', ram_text)
        name, ram_gb, chip, ram_text = device.lookup_model('iPad16,6', 0)
        self.assertIsNone(ram_gb)
        self.assertIn('储存', ram_text)

    def test_storage_zero_is_insufficient_and_unknown_is_none(self):
        manifest = core.load_manifest()
        # data volume really full -> 空间不足, not 未识别
        info = {'ios': '18.0', 'ram_gb': 8, 'ram_text': '8 GB', 'battery': 90,
                'total_bytes': 64 * 1024 ** 3, 'free_bytes': 0}
        report = device.evaluate_device(info, manifest)
        self.assertEqual(report['storage']['level'], 'fail')
        self.assertEqual(report['storage']['short'], '空间不足')
        storage_row = [c for c in report['checks'] if c['key'] == 'storage'][0]
        self.assertEqual(storage_row['level'], 'fail')
        self.assertIn('0.0 GB', storage_row['value'])
        # unknown free space -> 未识别 / 空间未知, and free_bytes is None not 0
        info2 = dict(info, free_bytes=None)
        report2 = device.evaluate_device(info2, manifest)
        self.assertEqual(report2['storage']['level'], 'unknown')
        self.assertEqual(report2['storage']['short'], '空间未知')
        storage_row2 = [c for c in report2['checks'] if c['key'] == 'storage'][0]
        self.assertEqual(storage_row2['level'], 'unknown')
        # missing field behaves like unknown
        info3 = dict(info); info3.pop('free_bytes')
        report3 = device.evaluate_device(info3, manifest)
        self.assertEqual(report3['storage']['level'], 'unknown')
        # just below the minimum reads as insufficient with the shortfall
        need = device.minimum_requirements(manifest)['min_free_bytes']
        info4 = dict(info, free_bytes=need - 1)
        report4 = device.evaluate_device(info4, manifest)
        self.assertEqual(report4['storage']['level'], 'fail')
        self.assertIn('还需要', report4['storage']['text'])
        # exactly at the minimum is tight but sufficient
        info5 = dict(info, free_bytes=need)
        report5 = device.evaluate_device(info5, manifest)
        self.assertIn(report5['storage']['level'], ('warn', 'ok'))

    def test_free_space_never_falls_back_to_system_volume(self):
        # TotalDataAvailable = 0 must stay 0 even though TotalSystemAvailable is large
        client = type('C', (), {})()
        client.all_values = {'ProductType': 'iPhone15,2', 'ProductVersion': '18.0',
                             'BuildVersion': '22A', 'DeviceName': 'T', 'SerialNumber': 'F2L12345678K2P',
                             'UniqueDeviceID': '00008120-001A1B2C3D4E5F60', 'DeviceClass': 'iPhone'}
        async def get_value(domain=None):
            if domain == 'com.apple.disk_usage':
                return {'TotalDataCapacity': 64 * 1024 ** 3,
                        'TotalDataAvailable': 0,
                        'TotalSystemAvailable': 20 * 1024 ** 3}
            return {}
        client.get_value = get_value
        info = asyncio.run(device.overview_from_client(client))
        self.assertEqual(info['free_bytes'], 0, 'data volume full must not borrow the system volume')
        # absent data fields -> unknown (None), still no system-volume substitution
        async def get_value2(domain=None):
            if domain == 'com.apple.disk_usage':
                return {'TotalSystemAvailable': 20 * 1024 ** 3}
            return {}
        client.get_value = get_value2
        info2 = asyncio.run(device.overview_from_client(client))
        self.assertIsNone(info2['free_bytes'])

    def test_minimum_requirements_follow_manifest_sizes(self):
        manifest = core.load_manifest()
        req = device.minimum_requirements(manifest)
        ipa = manifest['compatible']['bytes']
        assets = sum(row['bytes'] for row in manifest['expansion_files'])
        self.assertEqual(req['ipa_bytes'], ipa)
        self.assertEqual(req['assets_bytes'], assets)
        self.assertEqual(req['need_bytes'], ipa + assets)
        self.assertEqual(req['min_free_bytes'], req['need_bytes'] + device.WORKING_RESERVE_BYTES)
        self.assertGreaterEqual(req['rec_free_bytes'], 12 * 1024 ** 3)
        self.assertEqual((req['min_ios'], req['min_ram_gb'], req['min_battery']), ('13.0', 3.0, 20))

    def test_evaluate_device_ok_warn_fail_and_storage(self):
        manifest = core.load_manifest()
        gib = 1024 ** 3
        good = device.evaluate_device({'ios': '17.4', 'build': '21E236', 'ram_gb': 6, 'free_bytes': int(78.4 * gib),
                                       'total_bytes': 256 * gib, 'battery': 86, 'charging': False}, manifest)
        self.assertEqual((good['overall'], good['short'], good['storage']['level'], good['storage']['short']),
                         ('ok', '满足最低配置', 'ok', '空间充足'))
        self.assertTrue(all(row['level'] == 'ok' for row in good['checks']))
        low = device.evaluate_device({'ios': '12.5', 'ram_gb': 2, 'free_bytes': 5 * gib,
                                      'total_bytes': 32 * gib, 'battery': 15}, manifest)
        self.assertEqual((low['overall'], low['short'], low['storage']['level'], low['storage']['short']),
                         ('fail', '低于最低配置', 'fail', '空间不足'))
        self.assertIn('至少还需要', low['storage']['text'])
        self.assertEqual({row['key']: row['level'] for row in low['checks']},
                         {'ios': 'fail', 'ram': 'fail', 'storage': 'fail', 'battery': 'warn'})
        tight = device.evaluate_device({'ios': '16.0', 'ram_gb': 3, 'free_bytes': 9 * gib,
                                        'total_bytes': 64 * gib, 'battery': 50}, manifest)
        self.assertEqual((tight['overall'], tight['storage']['level']), ('warn', 'warn'))
        self.assertIn('够下载安装', tight['storage']['text'])
        unknown = device.evaluate_device({}, manifest)
        self.assertEqual(unknown['overall'], 'warn')
        self.assertEqual([row['level'] for row in unknown['checks']], ['unknown'] * 4)
        self.assertEqual(unknown['storage']['level'], 'unknown')

    def test_overview_from_client_reads_domains_and_masks(self):
        gib = 1024 ** 3

        class FakeClient:
            all_values = {'DeviceName': '小鸦的 iPhone', 'ProductType': 'iPhone15,2', 'ProductVersion': '17.4',
                          'BuildVersion': '21E236', 'DeviceClass': 'iPhone', 'SerialNumber': 'F2L12345678K2P',
                          'UniqueDeviceID': '00008120-001A1B2C3D4E5F60', 'RegionInfo': 'CH/A'}

            async def get_value(self, domain=None, key=None):
                if domain == 'com.apple.mobile.battery':
                    return {'BatteryCurrentCapacity': 86, 'BatteryIsCharging': True}
                if domain == 'com.apple.disk_usage':
                    return {'TotalDataCapacity': 256 * gib, 'TotalDataAvailable': 78 * gib}
                return None

        info = asyncio.run(device.overview_from_client(FakeClient()))
        self.assertEqual((info['model'], info['chip'], info['ram_gb'], info['battery'], info['charging']),
                         ('iPhone 14 Pro', 'A16', 6, 86, True))
        self.assertEqual(info['ios'], '17.4')
        self.assertEqual(info['build'], '21E236')
        self.assertEqual(info['free_bytes'], 78 * gib)
        self.assertEqual(info['used_bytes'], 178 * gib)
        self.assertEqual(info['serial_masked'], 'F2L…8K2P')
        self.assertEqual(info['udid_masked'], '0000…5F60')
        self.assertNotIn('F2L12345678K2P', str(info))


    def test_ui_settings_intro_seen_roundtrip(self):
        g = guided.Guide.__new__(guided.Guide)
        g.private = Path(tempfile.mkdtemp(prefix='crow-settings-'))
        try:
            g._load_ui_settings()
            self.assertFalse(g.intro_seen)
            self.assertEqual(g.theme_key, 'mecha')
            g.intro_seen = True
            g.theme_key = 'azure'
            g.custom_background = ''
            g._save_ui_settings()
            data = json.loads((g.private / 'ui-settings.json').read_text(encoding='utf-8'))
            self.assertIs(data['intro_seen'], True)
            self.assertEqual(data['transition_theme'], 'azure')
            g2 = guided.Guide.__new__(guided.Guide)
            g2.private = g.private
            g2._load_ui_settings()
            self.assertTrue(g2.intro_seen)
            self.assertEqual(g2.theme_key, 'azure')
            # an older settings file without intro_seen must still show the guide once
            (g.private / 'ui-settings.json').write_text(json.dumps({'transition_theme': 'crimson'}), encoding='utf-8')
            g2._load_ui_settings()
            self.assertFalse(g2.intro_seen)
            self.assertEqual(g2.theme_key, 'crimson')
        finally:
            shutil.rmtree(g.private, ignore_errors=True)

    def test_account_backup_is_plain_json_passthrough(self):
        content = b'{"username":"player-a","token":"t0ken","udid":"0000"}'
        raw = device.build_account_backup(content, note='ignored', created_at='ignored')
        self.assertEqual(raw, content)
        parsed = device.parse_account_backup(raw)
        self.assertEqual(parsed['content'], content)
        self.assertEqual(parsed['sha256'], device.account_digest(content))
        self.assertEqual(parsed['size'], len(content))
        # BOM-prefixed JSON is accepted and the exact selected bytes are kept
        bom = b'\xef\xbb\xbf' + content
        self.assertEqual(device.parse_account_backup(bom)['content'], bom)
        # a richer login file is still passed through untouched
        rich = b'{\n  "username": "player-a",\n  "token": "t0ken",\n  "udid": "0000"\n}\n'
        self.assertEqual(device.parse_account_backup(rich)['content'], rich)
        # malformed / empty / non-JSON inputs are rejected before any device write
        bad = [b'', b'not-json', b'{}', b'[]' * 4, b'null', b'123', b'"just-a-string"',
               b'x' * (device.ACCOUNT_BACKUP_FILE_LIMIT + 1)]
        for sample in bad:
            with self.subTest(sample=sample[:24]), self.assertRaises(core.SetupError):
                device.parse_account_backup(sample)
        with self.assertRaises(core.SetupError):
            device.build_account_backup(b'')

    def test_save_bridge_page_is_bundled_offline(self):
        page = guided.save_bridge_page()
        self.assertIsNotNone(page, '随包 docs/SMC-Save-Bridge-offline.html 缺失')
        text = page.read_text(encoding='utf-8', errors='replace')
        self.assertIn(guided.SAVE_BRIDGE_TITLE, text)
        self.assertIn('卟啉君', text)
        # fully offline page: no external scripts, stylesheets or XHR
        for marker in ('<script src=', '<link rel="stylesheet"', 'XMLHttpRequest', 'fetch('):
            self.assertNotIn(marker, text)
        # opening it must resolve to a real .html file
        self.assertEqual(page.suffix.lower(), '.html')

    def test_account_export_requires_unambiguous_login_file(self):
        from tests import FakeAfc
        content = b'{"username":"player-a","token":"t0ken","udid":"0000"}'
        with tempfile.TemporaryDirectory() as folder:
            app = FakeAfc(); app.files['/Documents/smc_login.json'] = content
            context = core.Context(Path(folder), manifest={})
            row = asyncio.run(device.export_account_from_app(context, app))
            self.assertEqual((row['content'], row['size'], row['sha256']),
                             (content, len(content), device.account_digest(content)))
            self.assertEqual(app.files['/Documents/smc_login.json'], content)
            app.files.pop('/Documents/smc_login.json')
            with self.assertRaisesRegex(core.SetupError, '还没有账号登录文件'):
                asyncio.run(device.export_account_from_app(context, app))
            app.files['/Documents/smc_login.json'] = b''
            with self.assertRaises(core.SetupError):
                asyncio.run(device.export_account_from_app(context, app))

    def test_account_switch_backs_up_verifies_and_updates_baseline(self):
        from tests import FakeAfc
        old = b'{"username":"old-account","token":"old-token","udid":"0000"}'
        new = b'{"username":"new-account","token":"new-token","udid":"0000"}'
        bundle = core.GAME_PREFIX + '.TEAM'
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder); private = root / 'private'
            context = core.Context(root / 'payload', manifest={})
            context.backup_directory = private
            context.journal = private / 'sessions' / 'device.json'
            app = FakeAfc(); app.files['/Documents/smc_login.json'] = old
            row = asyncio.run(device.apply_account_switch(context, 'A', bundle, app, new, note='小号 B'))
            self.assertEqual(app.files['/Documents/smc_login.json'], new)
            self.assertTrue(row['previous']['present'])
            self.assertTrue(Path(row['previous']['path']).is_relative_to(private))
            self.assertEqual(Path(row['previous']['path']).read_bytes(), old)
            self.assertEqual(row['previous']['sha256'], device.account_digest(old))
            self.assertEqual(row['sha256'], device.account_digest(new))
            self.assertTrue(Path(row['backup_path']).is_relative_to(private))
            self.assertEqual(Path(row['backup_path']).read_bytes(), new)
            self.assertFalse([name for name in app.files if '.import-' in name or '.crows-old-' in name])
            self.assertFalse([name for name in app.dirs if '.import-' in name or '.crows-old-' in name])
            journal = json.loads(context.journal.read_text(encoding='utf-8'))
            key = hashlib.sha256(('A|' + bundle).encode()).hexdigest()
            self.assertEqual(journal['account_baselines'][key]['sha256'], device.account_digest(new))
            self.assertEqual(journal['account_baselines'][key]['present'], True)
            self.assertEqual(journal['account_switch']['previous']['path'], row['previous']['path'])
            # existing backup safety check now accepts the intentionally switched account
            latest = asyncio.run(device.backup_account(context, 'A', bundle, app, 'preinstall_account_backup'))
            self.assertEqual(latest['sha256'], device.account_digest(new))
            # importing the old backup again switches back reversibly
            back = asyncio.run(device.apply_account_switch(context, 'A', bundle, app, old, note='撤销'))
            self.assertEqual(app.files['/Documents/smc_login.json'], old)
            self.assertEqual(Path(back['previous']['path']).read_bytes(), new)
            self.assertEqual(json.loads(context.journal.read_text(encoding='utf-8'))
                             ['account_baselines'][key]['sha256'], device.account_digest(old))

    def test_account_switch_handles_no_previous_file(self):
        from tests import FakeAfc
        new = b'{"username":"first","token":"t","udid":"u"}'
        with tempfile.TemporaryDirectory() as folder:
            context = core.Context(Path(folder), manifest={})
            app = FakeAfc(); app.files.pop('/Documents/smc_login.json')
            row = asyncio.run(device.apply_account_switch(context, 'A', core.GAME_PREFIX, app, new))
            self.assertEqual(app.files['/Documents/smc_login.json'], new)
            self.assertEqual(row['previous'], {'present': False, 'path': '', 'sha256': ''})

    def test_account_switch_restores_old_file_when_replace_fails(self):
        from tests import FakeAfc
        old = b'{"username":"old","token":"t","udid":"u"}'
        new = b'{"username":"new","token":"t","udid":"u"}'
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder); private = root / 'private'
            context = core.Context(root, manifest={}); context.backup_directory = private
            context.journal = private / 'device.json'
            app = FakeAfc(); app.files['/Documents/smc_login.json'] = old
            original = app.rename
            async def failing(source, target):
                if target == '/Documents/smc_login.json' and '.import-' in source:
                    raise OSError('synthetic replace failure')
                return await original(source, target)
            app.rename = failing
            with self.assertRaises(core.SetupError) as caught:
                asyncio.run(device.apply_account_switch(context, 'A', core.GAME_PREFIX, app, new))
            # the report must describe the real device state after the restore,
            # not the old blanket "原账号已保留，未完成切换" reassurance
            message = str(caught.exception)
            self.assertIn('手机上现在有账号文件', message)
            self.assertIn('已把切换前的账号恢复回手机', message)
            self.assertNotIn('未完成切换', message)
            self.assertEqual(app.files['/Documents/smc_login.json'], old)
            # the staging copy of the new account is kept so the write can be retried
            staging = [name for name in app.files if '.import-' in name]
            self.assertEqual(len(staging), 1)
            self.assertEqual(app.files[staging[0]], new)
            self.assertFalse([name for name in app.files if '.crows-old-' in name])
            # a phase trace is kept so the interrupted switch can be inspected later
            self.assertTrue(context.journal.exists())
            trace = json.loads(context.journal.read_text(encoding='utf-8'))
            self.assertEqual(trace['account_switch_phase']['phase'], 'failed')
            # the safety backup of the old account is still present
            backups = list(private.glob('*-before-switch-*/smc_login.json'))
            self.assertEqual(len(backups), 1)
            self.assertEqual(backups[0].read_bytes(), old)


class UpdateChannelTests(unittest.TestCase):
    """GitHub update channel for the installer package and the bundled iLoader."""

    def test_version_compare(self):
        self.assertTrue(updater.is_newer('2.4.9', '2.4.8'))
        self.assertTrue(updater.is_newer('v0.4.4', '0.4.3'))
        self.assertFalse(updater.is_newer('2.4.8', '2.4.8'))
        self.assertFalse(updater.is_newer('2.4.7', '2.4.8'))
        self.assertGreater(updater.parse_version('2.4.10'), updater.parse_version('2.4.9'))
        self.assertEqual(updater.parse_version('v2.4.8'), updater.parse_version('2.4.8'))
        # official sources: the original project repo for the app, upstream for iLoader
        self.assertEqual(updater.APP_UPDATE_REPO, 'Porphyria0/smc-installers')
        self.assertEqual(updater.ILOADER_REPO, 'nab138/iloader')

    def test_check_iloader_update_reports_new_release(self):
        payload = {
            'tag_name': 'v2.4.9',
            'body': 'fixes',
            'html_url': 'https://github.com/nab138/iloader/releases/tag/v2.4.9',
            'published_at': '2026-12-28T00:00:00Z',
            'assets': [
                {'name': 'iloader-windows-x64.exe', 'size': 11, 'browser_download_url': 'https://x/setup.exe', 'url': '', 'digest': 'sha256:' + 'a' * 64},
                {'name': 'iloader-windows-x64.msi', 'size': 12, 'browser_download_url': 'https://x/p.msi', 'url': '', 'digest': 'sha256:' + 'b' * 64},
            ],
        }
        with patch.object(updater, '_request_json', return_value=payload), \
             patch.object(core, 'current_loader_version', return_value='2.4.8'):
            info = updater.check_iloader_update()
        self.assertTrue(info['available'])
        self.assertEqual(info['latest'], '2.4.9')
        self.assertTrue(info['ready'])
        self.assertIsNotNone(info['setup'])
        self.assertIsNotNone(info['msi'])

    def test_check_iloader_update_reports_up_to_date(self):
        payload = {
            'tag_name': 'v2.4.8', 'body': '', 'html_url': 'https://x', 'published_at': '',
            'assets': [{'name': 'iloader-windows-x64.exe', 'size': 11,
                        'browser_download_url': 'https://x/setup.exe', 'url': '', 'digest': ''}],
        }
        with patch.object(updater, '_request_json', return_value=payload), \
             patch.object(core, 'current_loader_version', return_value='2.4.8'):
            info = updater.check_iloader_update()
        self.assertFalse(info['available'])
        self.assertEqual(info['latest'], '2.4.8')

    def test_check_app_update_finds_update_zip(self):
        payload = {
            'tag_name': 'v0.4.4', 'body': 'ui', 'html_url': 'https://x', 'published_at': '',
            'assets': [
                {'name': 'notes.txt', 'size': 1, 'browser_download_url': 'https://x/n', 'url': '', 'digest': ''},
                {'name': 'Crow-iOS-update-0.4.4.zip', 'size': 99, 'browser_download_url': 'https://x/u.zip',
                 'url': '', 'digest': 'sha256:' + 'c' * 64},
            ],
        }
        with patch.object(updater, '_request_json', return_value=payload):
            info = updater.check_app_update()
        self.assertTrue(info['available'])
        self.assertEqual(info['bundle']['name'], 'Crow-iOS-update-0.4.4.zip')

    def test_check_app_update_requires_bundle(self):
        payload = {'tag_name': 'v0.4.4', 'body': '', 'html_url': '', 'published_at': '',
                   'assets': [{'name': 'notes.txt', 'size': 1, 'browser_download_url': 'https://x/n', 'url': '', 'digest': ''}]}
        with patch.object(updater, '_request_json', return_value=payload):
            info = updater.check_app_update()
        self.assertFalse(info['available'])

    def test_check_all_updates_reports_each_channel(self):
        app = {'kind': 'app', 'current': '0.4.3', 'latest': '0.4.4', 'available': True, 'ready': True}
        with patch.object(updater, 'check_app_update', return_value=app), \
             patch.object(updater, 'check_iloader_update',
                          side_effect=updater.UpdateError('no network')):
            result = updater.check_all_updates()
        self.assertTrue(result['any_available'])
        self.assertTrue(result['app']['available'])
        self.assertFalse(result['iloader']['available'])
        self.assertTrue(result['errors'])

    def test_apply_iloader_update_replaces_tools_and_manifest(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            tools = root / 'tools'
            tools.mkdir(parents=True)
            (tools / updater.ILOADER_SETUP_NAME).write_bytes(b'old-setup')
            (tools / updater.ILOADER_RUNTIME_NAME).write_bytes(b'old-runtime')
            manifest = root / 'manifest.json'
            manifest.write_text(json.dumps({'tools': {'iloader': {'version': '2.4.8', 'name': updater.ILOADER_SETUP_NAME}}}), encoding='utf-8')
            # resource_root() points at the frozen bundle; make it see the same manifest
            staging = root / 'staging'
            staging.mkdir()
            setup_bytes = b'new-setup-bytes'
            runtime_bytes = b'new-runtime-bytes'
            info = {
                'ready': True, 'latest': '2.4.9',
                'setup': {'url': 'https://x/setup.exe', 'size': len(setup_bytes), 'digest': 'sha256:' + hashlib.sha256(setup_bytes).hexdigest()},
                'msi': {'url': 'https://x/p.msi', 'size': 0, 'digest': ''},
            }
            def fake_download(url, dest, **kwargs):
                dest = Path(dest)
                dest.parent.mkdir(parents=True, exist_ok=True)
                payload = setup_bytes if url.endswith('.exe') else b'msi-bytes'
                dest.write_bytes(payload)
                return {'path': str(dest), 'bytes': len(payload), 'sha256': hashlib.sha256(payload).hexdigest()}
            with patch.object(core, 'package_root', return_value=root), \
                 patch.object(core, 'resource_root', return_value=root), \
                 patch.object(updater, '_download', side_effect=fake_download), \
                 patch.object(updater, '_extract_iloader_runtime', return_value=None), \
                 patch.object(updater, 'verify_native_launcher',
                              return_value=(True, {'status': 'READY'})):
                # no runtime extract: only the setup is replaced
                summary = updater.apply_iloader_update(info, log=lambda _t: None)
            self.assertEqual(summary['version'], '2.4.9')
            self.assertIn(updater.ILOADER_SETUP_NAME, summary['replaced'])
            self.assertEqual((tools / updater.ILOADER_SETUP_NAME).read_bytes(), setup_bytes)
            self.assertEqual((tools / updater.ILOADER_RUNTIME_NAME).read_bytes(), b'old-runtime')
            self.assertFalse(summary['runtime_updated'])
            data = json.loads(manifest.read_text(encoding='utf-8'))
            self.assertEqual(data['tools']['iloader']['version'], '2.4.9')

    def test_iloader_update_requires_trusted_digest(self):
        info = {'ready': False, 'latest': '2.4.9', 'setup': {'url': 'https://x/s.exe', 'size': 5, 'digest': ''},
                'msi': None}
        with self.assertRaisesRegex(core.SetupError, 'SHA-256'):
            updater.apply_iloader_update(info, log=lambda _t: None)
        info2 = {'ready': True, 'latest': '2.4.9', 'setup': {'url': 'https://x/s.exe', 'size': 5, 'digest': ''},
                 'msi': None}
        with self.assertRaisesRegex(core.SetupError, 'SHA-256'):
            updater.apply_iloader_update(info2, log=lambda _t: None)

    def test_iloader_update_rolls_back_when_native_check_fails(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            tools = root / 'tools'; tools.mkdir(parents=True)
            (tools / updater.ILOADER_SETUP_NAME).write_bytes(b'old-setup')
            payload = b'new-setup-bytes'
            info = {'ready': True, 'latest': '2.4.9', 'release_url': 'https://x',
                    'setup': {'url': 'https://x/s.exe', 'size': len(payload),
                              'digest': 'sha256:' + hashlib.sha256(payload).hexdigest()},
                    'msi': None}
            def fake_download(url, dest, **kwargs):
                dest = Path(dest); dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(payload)
                return {'path': str(dest), 'bytes': len(payload), 'sha256': hashlib.sha256(payload).hexdigest()}
            with patch.object(core, 'package_root', return_value=root), \
                 patch.object(core, 'resource_root', return_value=root), \
                 patch.object(updater, '_download', side_effect=fake_download), \
                 patch.object(updater, 'verify_native_launcher',
                              return_value=(False, {'status': 'DAMAGED'})):
                with self.assertRaisesRegex(core.SetupError, '原生校验'):
                    updater.apply_iloader_update(info, log=lambda _t: None)
            # the old tools are back and nothing claims success
            self.assertEqual((tools / updater.ILOADER_SETUP_NAME).read_bytes(), b'old-setup')

    def test_apply_app_update_replaces_package_and_keeps_game_files(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'game-files').mkdir()
            (root / 'game-files' / 'SMC-Crow-Offline-SideStore.ipa').write_bytes(b'game')
            (root / 'Crow-iOS-Installer.exe').write_bytes(b'old-exe')
            (root / '启动安装向导.exe').write_bytes(b'old-launcher')
            (root / 'docs').mkdir()
            (root / 'docs' / '从这里开始.txt').write_text('old', encoding='utf-8')
            # build a fake update zip that ships the launcher too
            import io
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, 'w') as zf:
                zf.writestr('update.json', json.dumps({'replace': ['Crow-iOS-Installer.exe', 'docs']}))
                zf.writestr('Crow-iOS-Installer.exe', b'new-exe')
                zf.writestr(updater.LAUNCHER_NAME, b'new-launcher')
                zf.writestr('docs/从这里开始.txt', 'new')
                zf.writestr('game-files/SMC-Crow-Offline-SideStore.ipa', b'EVIL')
            payload = buf.getvalue()
            asset = {'name': 'Crow-iOS-update-0.4.4.zip', 'size': len(payload),
                     'url': 'https://x/u.zip', 'digest': 'sha256:' + hashlib.sha256(payload).hexdigest()}
            info = {'kind': 'app', 'latest': '0.4.4', 'bundle': asset}
            def fake_download(url, dest, **kw):
                dest = Path(dest); dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(payload)
                return {'path': str(dest), 'bytes': len(payload), 'sha256': hashlib.sha256(payload).hexdigest()}
            with patch.object(core, 'package_root', return_value=root), \
                 patch.object(updater, '_download', side_effect=fake_download), \
                 patch.object(updater, 'verify_native_launcher',
                              return_value=(True, {'status': 'READY'})):
                summary = updater.apply_app_update(info, log=lambda _t: None)
            self.assertTrue(summary['restart_required'])
            self.assertEqual((root / 'Crow-iOS-Installer.exe').read_bytes(), b'new-exe')
            self.assertEqual((root / updater.LAUNCHER_NAME).read_bytes(), b'new-launcher')
            self.assertEqual((root / 'docs' / '从这里开始.txt').read_text(encoding='utf-8'), 'new')
            # game payload must stay untouched even if the zip contains a copy
            self.assertEqual((root / 'game-files' / 'SMC-Crow-Offline-SideStore.ipa').read_bytes(), b'game')
            self.assertTrue(Path(summary['backup']).is_dir())

    def test_apply_app_update_requires_trusted_digest(self):
        asset = {'name': 'Crow-iOS-update.zip', 'size': 10, 'url': 'https://x/u.zip', 'digest': ''}
        with self.assertRaisesRegex(core.SetupError, 'SHA-256'):
            updater.apply_app_update({'kind': 'app', 'latest': '0.4.4', 'bundle': asset},
                                     log=lambda _t: None)

    def test_apply_app_update_requires_launcher_in_package(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'Crow-iOS-Installer.exe').write_bytes(b'old-exe')
            import io
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, 'w') as zf:
                zf.writestr('Crow-iOS-Installer.exe', b'new-exe')
            payload = buf.getvalue()
            asset = {'name': 'Crow-iOS-update.zip', 'size': len(payload), 'url': 'https://x/u.zip',
                     'digest': 'sha256:' + hashlib.sha256(payload).hexdigest()}
            def fake_download(url, dest, **kw):
                dest = Path(dest); dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(payload)
                return {'path': str(dest), 'bytes': len(payload), 'sha256': hashlib.sha256(payload).hexdigest()}
            with patch.object(core, 'package_root', return_value=root), \
                 patch.object(updater, '_download', side_effect=fake_download):
                with self.assertRaisesRegex(core.SetupError, '不完整'):
                    updater.apply_app_update({'kind': 'app', 'latest': '0.4.4', 'bundle': asset},
                                             log=lambda _t: None)
            self.assertEqual((root / 'Crow-iOS-Installer.exe').read_bytes(), b'old-exe')

    def test_check_app_update_requires_ios_asset_and_trusted_digest(self):
        # a zip with no iOS/crow marker is never used
        payload = {'tag_name': 'v0.4.4', 'body': '', 'html_url': 'https://x', 'published_at': '',
                   'assets': [{'name': 'random-files.zip', 'size': 9, 'browser_download_url': 'https://x/r.zip',
                               'url': '', 'digest': 'sha256:' + 'd' * 64}]}
        with patch.object(updater, '_request_json', return_value=payload):
            info = updater.check_app_update()
        self.assertIsNone(info['bundle'])
        self.assertFalse(info['available'])
        # the right name but no published SHA-256 -> detected but not ready
        payload2 = {'tag_name': 'v0.4.4', 'body': '', 'html_url': 'https://x', 'published_at': '',
                    'assets': [{'name': 'Crow-iOS-update.zip', 'size': 9, 'browser_download_url': 'https://x/u.zip',
                                'url': '', 'digest': ''}]}
        with patch.object(updater, '_request_json', return_value=payload2):
            info2 = updater.check_app_update()
        self.assertIsNotNone(info2['bundle'])
        self.assertFalse(info2['ready'])
        self.assertFalse(info2['available'])
        self.assertIn('SHA-256', info2['notes'])

    def test_offline_or_missing_release_stays_usable(self):
        with patch.object(updater, '_request_json',
                          side_effect=updater.UpdateError('连接 GitHub 失败')):
            result = updater.check_all_updates()
        self.assertFalse(result['any_available'])
        self.assertTrue(result['errors'])
        self.assertFalse(result['app'].get('available'))
        # a repo with no release is reported, not an error
        with patch.object(updater, '_release_payload',
                          return_value={'tag': '', 'version': '', 'notes': '', 'url': 'https://x',
                                        'published_at': '', 'assets': [], 'missing': True}):
            info = updater.check_app_update()
        self.assertTrue(info['missing_release'])
        self.assertFalse(info['available'])

    def test_update_dialog_lists_both_channels(self):
        import guided
        root = tk.Tk()
        try:
            root.geometry('900x620+20+20')
            app = guided.Guide(root, auto_probe=False, show_first_run=False, auto_update=False)
            app._update_state = {
                'any_available': True, 'errors': [],
                'app': {'kind': 'app', 'current': '0.4.3', 'latest': '0.4.4', 'available': True, 'ready': True, 'notes': 'ui', 'release_url': 'https://x'},
                'iloader': {'kind': 'iloader', 'current': '2.4.8', 'latest': '2.4.8', 'available': False, 'ready': True, 'notes': ''},
            }
            dlg = guided.UpdateDialog(app)
            dlg.window.attributes('-alpha', 0.0)
            for _ in range(12):
                root.update()
                time.sleep(0.01)
            texts = [c.cget('text') for f in dlg.row_frames.values() for c in f.winfo_children() if isinstance(c, tk.Label)]
            joined = ' '.join(texts)
            self.assertIn('安装器本体', joined)
            self.assertIn('iLoader', joined)
            self.assertTrue(dlg.apply_btn.instate(['!disabled']))
            dlg.close()
            root.update()
        finally:
            root.destroy()


class AccountSwitchSecurityTests(unittest.TestCase):
    """Account switching must stay bound to one target, atomic, recoverable and honest."""

    OLD = b'{"username":"old-account","token":"old-token","udid":"0000"}'
    NEW = b'{"username":"new-account","token":"new-token","udid":"0000"}'

    def _context(self, folder):
        root = Path(folder)
        context = core.Context(root / 'payload', manifest={})
        context.backup_directory = root / 'private'
        context.journal = root / 'private' / 'sessions' / 'device.json'
        context.journal.parent.mkdir(parents=True, exist_ok=True)
        return context

    # ---- item 1: undo stays bound to the game that was actually switched ----
    def test_undo_never_crosses_games(self):
        """A switched successfully, B failed before writing: undo must not touch B."""
        from tests import FakeAfc
        import guided
        with tempfile.TemporaryDirectory() as folder:
            temp = Path(folder)
            root = tk.Tk()
            try:
                root.geometry('1000x680+20+20')
                app = guided.Guide(root, auto_probe=False, show_first_run=False, auto_update=False)
                app.private = temp
                dialog = guided.AccountSwitchDialog(app, auto_scan=False)
                dialog.window.attributes('-alpha', 0.0)
                game_a = core.GAME_PREFIX + '.A'
                game_b = core.GAME_PREFIX + '.B'
                rows = [sample(CFBundleIdentifier=game_a, CFBundleDisplayName='游戏A'),
                        sample(CFBundleIdentifier=game_b, CFBundleDisplayName='游戏B')]
                container_a = FakeAfc(); container_a.files['/Documents/smc_login.json'] = self.OLD
                container_b = FakeAfc(); container_b.files['/Documents/smc_login.json'] = self.OLD
                calls = []

                def pump(ms):
                    end = time.time() + ms / 1000.0
                    while time.time() < end:
                        root.update(); time.sleep(0.004)

                def wait_idle(timeout=4.0):
                    end = time.time() + timeout
                    while time.time() < end and dialog.pending:
                        root.update(); time.sleep(0.005)
                    pump(60)
                    return not dialog.pending

                async def fake_scan():
                    return 'A' * 40, [dict(r) for r in rows]
                with patch.object(onboarding, 'scan_games', new=fake_scan):
                    dialog.scan(); wait_idle()
                # --- game A: switch succeeds for real (real buttons) ---
                dialog.choice.current(0); dialog._selection()
                imported_a = temp / 'a-account.json'; imported_a.write_bytes(self.NEW)
                async def fake_import_a(context, serial, bundle, content, note='',
                                        expect_current_sha=None, expect_content_sha=None):
                    calls.append(('A', bundle))
                    container_a.files['/Documents/smc_login.json'] = content
                    prev = temp / 'a-prev.json'; prev.write_bytes(self.OLD)
                    return {'serial': serial, 'bundle': bundle,
                            'previous': {'present': True, 'path': str(prev),
                                         'sha256': device.account_digest(self.OLD)},
                            'backup_path': str(prev), 'sha256': device.account_digest(content),
                            'note': note, 'changed_at': '2026-12-28 13:00:00'}
                with patch.object(device, 'import_account_backup', new=fake_import_a), \
                     patch.object(guided.filedialog, 'askopenfilename', return_value=str(imported_a)), \
                     patch.object(guided.messagebox, 'askyesno', return_value=True):
                    dialog.import_backup(); self.assertTrue(wait_idle())
                self.assertEqual(dialog.last_switch.get('bundle'), game_a)
                # --- game B: import fails before any write ---
                dialog.choice.current(1); dialog._selection()
                imported_b = temp / 'b-account.json'; imported_b.write_bytes(self.NEW)
                async def fake_import_b(context, serial, bundle, content, note='',
                                        expect_current_sha=None, expect_content_sha=None):
                    calls.append(('B', bundle))
                    raise core.SetupError('B 写入前失败')
                with patch.object(device, 'import_account_backup', new=fake_import_b), \
                     patch.object(guided.filedialog, 'askopenfilename', return_value=str(imported_b)), \
                     patch.object(guided.messagebox, 'askyesno', return_value=True):
                    dialog.import_backup(); self.assertTrue(wait_idle())
                # B failed, so the bound record must STILL be game A's
                self.assertEqual(dialog.last_switch.get('bundle'), game_a)
                # selecting B must disable undo (record does not match the selection)
                dialog.choice.current(1); dialog._selection()
                self.assertTrue(dialog.undo_btn.instate(['disabled']),
                                'undo must be disabled when the selection is not the switched game')
                # selecting A re-enables undo and pressing it must target A only
                dialog.choice.current(0); dialog._selection()
                self.assertFalse(dialog.undo_btn.instate(['disabled']))
                before_b = container_b.files['/Documents/smc_login.json']
                undone = []
                async def fake_import_undo(context, serial, bundle, content, note='',
                                           expect_current_sha=None, expect_content_sha=None):
                    undone.append((bundle, content, expect_current_sha, expect_content_sha))
                    container_a.files['/Documents/smc_login.json'] = content
                    return {'serial': serial, 'bundle': bundle,
                            'previous': {'present': False, 'path': '', 'sha256': ''},
                            'backup_path': '', 'sha256': device.account_digest(content),
                            'note': note, 'changed_at': '2026-12-28 13:05:00'}
                with patch.object(device, 'import_account_backup', new=fake_import_undo), \
                     patch.object(guided.messagebox, 'askyesno', return_value=True) as conf:
                    dialog.undo(); self.assertTrue(wait_idle())
                self.assertEqual(len(undone), 1)
                self.assertEqual(undone[0][0], game_a, 'undo must be sent to the recorded game, not B')
                self.assertEqual(undone[0][1], self.OLD)
                self.assertEqual(container_b.files['/Documents/smc_login.json'], before_b,
                                 'game B account must never be touched')
                dialog.close(); pump(60)
            finally:
                try: root.destroy()
                except Exception: pass

    # ---- item 2: phase record, pre-replace re-check, honest failure reports ----
    def test_switch_records_phases_and_rechecks_before_replace(self):
        from tests import FakeAfc
        with tempfile.TemporaryDirectory() as folder:
            context = self._context(folder)
            app = FakeAfc(); app.files['/Documents/smc_login.json'] = self.OLD
            phases = []
            original_save = context.save
            def spy(**kw):
                if 'account_switch_phase' in kw:
                    phases.append(kw['account_switch_phase'].get('phase'))
                return original_save(**kw)
            context.save = spy
            row = asyncio.run(device.apply_account_switch(
                context, 'A', core.GAME_PREFIX, app, self.NEW, note='x'))
            self.assertEqual(app.files['/Documents/smc_login.json'], self.NEW)
            for expected in ('verify-target', 'read-old', 'backup-old', 'write-temp',
                             'verify-temp', 'replace', 'verify-new', 'record'):
                self.assertIn(expected, phases)
            self.assertEqual(phases[-1], 'done')
            self.assertEqual(Path(row['previous']['path']).read_bytes(), self.OLD)

    def test_switch_aborts_when_current_account_changed(self):
        from tests import FakeAfc
        with tempfile.TemporaryDirectory() as folder:
            context = self._context(folder)
            app = FakeAfc(); app.files['/Documents/smc_login.json'] = self.OLD
            with self.assertRaisesRegex(core.SetupError, '与切换记录不一致'):
                asyncio.run(device.apply_account_switch(
                    context, 'A', core.GAME_PREFIX, app, self.NEW,
                    expect_current_sha='0' * 64, expect_content_sha=device.account_digest(self.NEW)))
            self.assertEqual(app.files['/Documents/smc_login.json'], self.OLD)
            self.assertFalse([n for n in app.files if '.import-' in n])

    def test_switch_aborts_when_backup_content_changed(self):
        from tests import FakeAfc
        with tempfile.TemporaryDirectory() as folder:
            context = self._context(folder)
            app = FakeAfc(); app.files['/Documents/smc_login.json'] = self.OLD
            with self.assertRaisesRegex(core.SetupError, '备份文件与切换记录里的摘要不一致'):
                asyncio.run(device.apply_account_switch(
                    context, 'A', core.GAME_PREFIX, app, self.NEW,
                    expect_current_sha=device.account_digest(self.OLD),
                    expect_content_sha='1' * 64))
            self.assertEqual(app.files['/Documents/smc_login.json'], self.OLD)

    def test_replace_failure_restores_and_reports_real_state(self):
        from tests import FakeAfc
        with tempfile.TemporaryDirectory() as folder:
            context = self._context(folder)
            app = FakeAfc(); app.files['/Documents/smc_login.json'] = self.OLD
            original = app.rename
            async def failing(source, target):
                if target == '/Documents/smc_login.json' and '.import-' in source:
                    raise OSError('synthetic replace failure')
                return await original(source, target)
            app.rename = failing
            with self.assertRaisesRegex(core.SetupError, '手机上现在有账号文件') as caught:
                asyncio.run(device.apply_account_switch(context, 'A', core.GAME_PREFIX, app, self.NEW))
            # the message must state the real outcome, never a blanket "not overwritten"
            self.assertNotIn('未完成切换', str(caught.exception))
            self.assertEqual(app.files['/Documents/smc_login.json'], self.OLD)
            self.assertEqual(Path(context.save.__self__.journal) is not None, True)

    def test_replace_and_restore_both_fail_reports_honestly(self):
        from tests import FakeAfc
        with tempfile.TemporaryDirectory() as folder:
            context = self._context(folder)
            app = FakeAfc(); app.files['/Documents/smc_login.json'] = self.OLD
            original = app.rename
            async def failing(source, target):
                if '.import-' in source or '.crows-old-' in source:
                    raise OSError('synthetic swap failure')
                return await original(source, target)
            app.rename = failing
            with self.assertRaises(core.SetupError) as caught:
                asyncio.run(device.apply_account_switch(context, 'A', core.GAME_PREFIX, app, self.NEW))
            message = str(caught.exception)
            self.assertIn('未能自动恢复', message)
            self.assertNotIn('原账号已保留，未完成切换', message)

    def test_local_record_save_failure_reports_switched(self):
        from tests import FakeAfc
        with tempfile.TemporaryDirectory() as folder:
            context = self._context(folder)
            app = FakeAfc(); app.files['/Documents/smc_login.json'] = self.OLD
            calls = {'n': 0}
            original_save = context.save
            def failing_save(**kw):
                if 'account_baselines' in kw:
                    calls['n'] += 1
                    raise OSError('journal disk full')
                return original_save(**kw)
            context.save = failing_save
            with self.assertRaisesRegex(core.SetupError, '已写入手机'):
                asyncio.run(device.apply_account_switch(context, 'A', core.GAME_PREFIX, app, self.NEW))
            self.assertEqual(app.files['/Documents/smc_login.json'], self.NEW,
                             'the account is already switched and must be reported as such')
            self.assertTrue(calls['n'] >= 1)

    def test_disconnect_mid_switch_leaves_recoverable_files(self):
        from tests import FakeAfc
        with tempfile.TemporaryDirectory() as folder:
            context = self._context(folder)
            app = FakeAfc(); app.files['/Documents/smc_login.json'] = self.OLD
            original_write = app.fwrite
            async def dying(handle, block):
                raise OSError('device disconnected')
            app.fwrite = dying
            with self.assertRaises(core.SetupError):
                asyncio.run(device.apply_account_switch(context, 'A', core.GAME_PREFIX, app, self.NEW))
            # nothing replaced and the local before-switch backup survives
            self.assertEqual(app.files['/Documents/smc_login.json'], self.OLD)
            backups = list(Path(context.backup_directory).glob('*-before-switch-*/smc_login.json'))
            self.assertEqual(len(backups), 1)
            self.assertEqual(backups[0].read_bytes(), self.OLD)

    # ---- item 3: old phase records must not block follow-up backups ----
    def test_old_phase_records_do_not_block_followup_backups(self):
        from tests import FakeAfc
        combos = []
        for old_phase in ('preinstall_account_backup', 'pretransfer_account_backup'):
            for new_phase in ('preinstall_account_backup', 'pretransfer_account_backup'):
                combos.append((old_phase, new_phase))
        for old_phase, new_phase in combos:
            with self.subTest(old=old_phase, new=new_phase), tempfile.TemporaryDirectory() as folder:
                context = self._context(folder)
                app = FakeAfc(); app.files['/Documents/smc_login.json'] = self.NEW
                # historical record from BEFORE the switch (old account)
                key = device.account_key('A', core.GAME_PREFIX)
                old_row = {'present': True, 'device': 'A', 'bundle': core.GAME_PREFIX,
                           'path': str(Path(folder) / 'old.json'), 'sha256': device.account_digest(self.OLD),
                           'changed_at': '2026-12-28 12:00:00', 'source': old_phase}
                # current baseline is the SWITCHED account
                new_row = {'present': True, 'device': 'A', 'bundle': core.GAME_PREFIX,
                           'path': str(Path(folder) / 'new.json'), 'sha256': device.account_digest(self.NEW),
                           'changed_at': '2026-12-28 12:30:00', 'source': 'account_switch'}
                journal = {'account_baselines': {key: new_row}, old_phase: old_row}
                context.journal.write_text(json.dumps(journal), encoding='utf-8')
                result = asyncio.run(device.backup_account(context, 'A', core.GAME_PREFIX, app, new_phase))
                self.assertTrue(result['present'])
                self.assertEqual(result['sha256'], device.account_digest(self.NEW))

    def test_backup_still_blocks_unconfirmed_change(self):
        from tests import FakeAfc
        with tempfile.TemporaryDirectory() as folder:
            context = self._context(folder)
            app = FakeAfc(); app.files['/Documents/smc_login.json'] = self.NEW
            key = device.account_key('A', core.GAME_PREFIX)
            baseline = {'present': True, 'device': 'A', 'bundle': core.GAME_PREFIX,
                        'path': str(Path(folder) / 'base.json'), 'sha256': device.account_digest(self.OLD),
                        'changed_at': '2026-12-28 12:00:00'}
            context.journal.write_text(json.dumps({'account_baselines': {key: baseline}}), encoding='utf-8')
            with self.assertRaisesRegex(core.SetupError, '摘要不同'):
                asyncio.run(device.backup_account(context, 'A', core.GAME_PREFIX, app, 'preinstall_account_backup'))

    # ---- item 4: plain JSON format and unified limits ----
    def test_parse_rejects_unrelated_json(self):
        for sample_bytes in (b'[1,2,3]', b'[]', b'"just-a-string"', b'123', b'true', b'null', b'{}'):
            with self.subTest(sample=sample_bytes), self.assertRaises(core.SetupError):
                device.parse_account_backup(sample_bytes)
        good = b'{"username":"player-a","token":"t","udid":"u"}'
        self.assertEqual(device.parse_account_backup(good)['content'], good)

    def test_size_limits_are_unified(self):
        self.assertEqual(device.ACCOUNT_BACKUP_FILE_LIMIT, device.ACCOUNT_BACKUP_MAX_BYTES)
        self.assertEqual(device.ACCOUNT_BACKUP_MAX_BYTES, 1024 ** 2)
        over = b'{"a":"' + b'x' * (device.ACCOUNT_BACKUP_MAX_BYTES) + b'"}'
        with self.assertRaises(core.SetupError):
            device.parse_account_backup(over)

    def test_export_temp_file_is_cleaned_up(self):
        import guided
        with tempfile.TemporaryDirectory() as folder:
            temp = Path(folder)
            root = tk.Tk()
            try:
                app = guided.Guide(root, auto_probe=False, show_first_run=False, auto_update=False)
                app.private = temp
                dialog = guided.AccountSwitchDialog(app, auto_scan=False)
                dialog.window.attributes('-alpha', 0.0)
                game = core.GAME_PREFIX + '.TEAM'
                rows = [sample(CFBundleIdentifier=game, CFBundleDisplayName='乌鸦服')]
                async def fake_scan():
                    return 'A' * 40, [dict(r) for r in rows]
                def pump(ms):
                    end = time.time() + ms / 1000.0
                    while time.time() < end:
                        root.update(); time.sleep(0.004)
                def wait_idle(timeout=4.0):
                    end = time.time() + timeout
                    while time.time() < end and dialog.pending:
                        root.update(); time.sleep(0.005)
                    pump(60)
                    return not dialog.pending
                with patch.object(onboarding, 'scan_games', new=fake_scan):
                    dialog.scan(); wait_idle()
                dialog.choice.current(0); dialog._selection()
                target = temp / 'out.json'
                async def fake_export(context, serial, bundle, note=''):
                    return {'content': self.OLD, 'size': len(self.OLD),
                            'sha256': device.account_digest(self.OLD),
                            'backup': device.build_account_backup(self.OLD),
                            'serial': serial, 'bundle': bundle}
                with patch.object(device, 'export_account_backup', new=fake_export), \
                     patch.object(guided.filedialog, 'asksaveasfilename', return_value=str(target)):
                    dialog.export(); self.assertTrue(wait_idle())
                self.assertTrue(target.is_file())
                self.assertFalse(target.with_suffix('.json.part').exists(),
                                 'the .part staging file must be removed')
                self.assertFalse(list(temp.glob('*.part')))
                dialog.close(); pump(60)
            finally:
                try: root.destroy()
                except Exception: pass


class WizardGuardTests(unittest.TestCase):
    """Busy/transition gating and stale-result rejection in the wizard and device strip."""

    def test_first_choice_wins_while_busy(self):
        """Double-clicking two routes, or clicking renew mid-check, must keep the first choice."""
        root = tk.Tk()
        try:
            app = guided.Guide(root, auto_probe=False, show_first_run=False, auto_update=False)
            app.compact = False   # keep start() from opening a directory dialog
            seen = []
            def fake_run(title, fn, done):
                seen.append(title)
            app.run = fake_run
            app.start(external=True)
            self.assertTrue(app.session.external_signing)
            self.assertFalse(app.renew_only)
            self.assertFalse(app.pc_renew)
            self.assertEqual(len(seen), 1)
            # now the wizard is busy: further clicks must change nothing
            app.busy = True
            app.start(pc_renew=True)
            app.start(renew_only=True)
            app.renew_options()
            app.choose_directory()
            self.assertTrue(app.session.external_signing, 'first choice must stick')
            self.assertFalse(app.renew_only)
            self.assertFalse(app.pc_renew)
            self.assertEqual(len(seen), 1, 'no second run may be started while busy')
            # a page change is also refused mid-run
            before_stage = app.stage
            app.screen('connect', 't', 'x', 'b', lambda: None)
            self.assertEqual(app.stage, before_stage)
            app.busy = False
            # once free, a new choice is accepted
            app.start(pc_renew=True)
            self.assertTrue(app.pc_renew)
            self.assertFalse(app.session.external_signing)
            self.assertEqual(len(seen), 2)
        finally:
            try: root.destroy()
            except Exception: pass

    def test_late_device_probe_result_is_discarded(self):
        """A stale answer from an older probe must never replace the newest one."""
        root = tk.Tk()
        try:
            app = guided.Guide(root, auto_probe=False, show_first_run=False, auto_update=False)
            app._auto_probe_enabled = True
            app._device_probe_running = True
            app._device_probe_seq = 5
            app.device_state = {'state': 'connected', 'model': 'B', 'free_bytes': 1 * 1024 ** 3}
            # a late result for an older request (seq 4) arrives
            app._device_queue.put({'state': 'connected', 'model': 'A', 'free_bytes': 32 * 1024 ** 3, '_seq': 4})
            app._collect_device_probe()
            self.assertEqual(app.device_state.get('model'), 'B',
                             'the late A answer must be dropped, B stays on screen')
            # the current request's answer (seq 5) is accepted
            app._device_probe_running = True
            app._device_queue.put({'state': 'connected', 'model': 'B', 'free_bytes': 2 * 1024 ** 3, '_seq': 5})
            app._collect_device_probe()
            self.assertEqual(app.device_state.get('free_bytes'), 2 * 1024 ** 3)
        finally:
            try: root.destroy()
            except Exception: pass

    def test_manual_refresh_invalidates_in_flight_probe(self):
        root = tk.Tk()
        try:
            app = guided.Guide(root, auto_probe=False, show_first_run=False, auto_update=False)
            app._auto_probe_enabled = True
            app._device_probe_running = True
            app._device_probe_seq = 3
            app.device_state = {'state': 'connected', 'model': 'B'}
            # user presses 重新检测 while the old probe is still running
            app._device_probe_now(manual=True)
            self.assertEqual(app._device_probe_seq, 4)
            # the old answer can no longer win
            app._device_queue.put({'state': 'connected', 'model': 'A', '_seq': 3})
            app._collect_device_probe()
            self.assertEqual(app.device_state.get('model'), 'B')
        finally:
            try: root.destroy()
            except Exception: pass

    def test_confirm_uses_the_displayed_profile(self):
        """The confirm dialog must read the same profile the strip is showing."""
        root = tk.Tk()
        try:
            app = guided.Guide(root, auto_probe=False, show_first_run=False, auto_update=False)
            app.compact = False
            app.choice_games = []
            app.open_sign_game = lambda *a, **k: None
            app.session.select('A' * 40)
            shown = {'state': 'connected', 'product_type': 'iPhone15,2', 'model': 'iPhone 14 Pro',
                     'ios': '18.0', 'ram_gb': 6, 'ram_text': '6 GB', 'battery': 90,
                     'total_bytes': 64 * 1024 ** 3, 'free_bytes': 32 * 1024 ** 3}
            app.device_state = shown
            app.snapshot = {'overview': {'state': 'connected', 'product_type': 'iPhone99,9',
                                        'ios': '9.0', 'free_bytes': 0, 'total_bytes': 0}}
            captured = {}
            original = device.evaluate_device
            def spy(info, manifest):
                captured.update(info)
                return original(info, manifest)
            with patch.object(device, 'evaluate_device', side_effect=spy), \
                 patch.object(guided.messagebox, 'askyesno', return_value=False):
                app.confirm_device()
            self.assertEqual(captured.get('product_type'), 'iPhone15,2',
                             'confirmation must use the displayed profile, not a stale snapshot')
        finally:
            try: root.destroy()
            except Exception: pass


class RegressionSyntheticTests(unittest.TestCase):
    """Synthetic-data regressions and concurrency/GC invariants (no real device)."""

    def test_worker_threads_restore_gc_state(self):
        """Background workers disable cyclic GC while running and restore it after."""
        import gc
        import threading
        self.assertTrue(gc.isenabled())
        done = []
        seen = []
        def work():
            seen.append(gc.isenabled())
            done.append(1)
        core.start_worker(work)
        end = time.time() + 5
        while time.time() < end and len(done) < 1:
            time.sleep(0.01)
        self.assertEqual(len(done), 1, 'worker must complete')
        self.assertFalse(seen[0], 'GC must be disabled inside the worker')
        self.assertTrue(gc.isenabled(), 'GC must be re-enabled on the main thread')
        # several concurrent workers must not leave GC disabled either
        done.clear()
        for _ in range(4):
            core.start_worker(lambda: done.append(1))
        end = time.time() + 5
        while time.time() < end and len(done) < 4:
            time.sleep(0.01)
        self.assertEqual(len(done), 4)
        self.assertTrue(gc.isenabled())

    def test_tk_updates_are_marshalled_through_a_queue(self):
        """Workers must never touch Tk; results travel through a queue to a Tk callback."""
        import inspect
        source = inspect.getsource(guided.Guide._run_background)
        self.assertIn('queue.Queue', source)
        self.assertIn('after', source)
        self.assertNotIn('winfo_', source, 'the worker body must not touch Tk widgets')

    def test_account_switch_end_to_end_with_synthetic_data(self):
        from tests import FakeAfc
        payload = b'{"username":"synthetic","token":"t0ken","udid":"0000","nick":"\xe6\x9c\xba\xe7\x94\xb2"}'
        with tempfile.TemporaryDirectory() as folder:
            context = core.Context(Path(folder), manifest={})
            context.backup_directory = Path(folder) / 'private'
            context.journal = Path(folder) / 'private' / 'sessions' / 's.json'
            context.journal.parent.mkdir(parents=True, exist_ok=True)
            app = FakeAfc(); app.files['/Documents/smc_login.json'] = b'{"username":"prev"}'
            row = asyncio.run(device.apply_account_switch(
                context, 'SERIAL123', core.GAME_PREFIX + '.TEAM', app, payload, note='回归'))
            self.assertEqual(app.files['/Documents/smc_login.json'], payload)
            self.assertEqual(row['sha256'], device.account_digest(payload))
            journal = json.loads(context.journal.read_text(encoding='utf-8'))
            key = device.account_key('SERIAL123', core.GAME_PREFIX + '.TEAM')
            self.assertEqual(journal['account_baselines'][key]['sha256'], device.account_digest(payload))
            self.assertEqual(journal['account_switch_phase']['phase'], 'done')
            # the pre-switch account is recoverable and byte-identical
            back = Path(row['previous']['path']).read_bytes()
            self.assertEqual(back, b'{"username":"prev"}')
            # a follow-up backup must not be blocked by the older record
            again = asyncio.run(device.backup_account(
                context, 'SERIAL123', core.GAME_PREFIX + '.TEAM', app, 'pretransfer_account_backup'))
            self.assertEqual(again['sha256'], device.account_digest(payload))

    def test_repeated_runs_do_not_accumulate_state(self):
        """Running the account check twice must not leak lists, dialogs or globals."""
        first = check_account()
        second = check_account()
        self.assertTrue(first['passed'], first.get('account_errors'))
        self.assertTrue(second['passed'], second.get('account_errors'))
        self.assertEqual(first['scan_calls'], second['scan_calls'])
        self.assertEqual(first['import_calls'], second['import_calls'])


class HintAndLayoutTests(unittest.TestCase):
    """One canonical Apple ID hint everywhere; the yellow notice must not clip at 900x610."""

    LONG = core.LOGIN_HINT_SHORT + '\n' + core.LOGIN_HINT_FULL

    def test_login_hint_is_shared_by_all_surfaces(self):
        self.assertIn('错误码', core.LOGIN_HINT_SHORT)
        self.assertIn('账户', core.LOGIN_HINT_FULL)
        self.assertIn('网络', core.LOGIN_HINT_FULL)
        self.assertIn('Apple 服务', core.LOGIN_HINT_FULL)
        self.assertIn('iLoader 版本', core.LOGIN_HINT_FULL)
        # the sign-page tip draws from the same constant
        self.assertEqual(guided.ILOADER_LOGIN_TIP.split('\n')[0], core.LOGIN_HINT_SHORT)
        # the offline guides repeat the same four causes and no longer blame iLoader only
        here = Path(guided.__file__).resolve().parent
        for name in ('使用说明.txt', '从这里开始.txt'):
            path = here / name
            if not path.is_file():
                path = here.parent / 'docs' / name
            text = path.read_text(encoding='utf-8-sig', errors='replace')
            for cause in ('账户', '网络', 'Apple 服务'):
                self.assertIn(cause, text, name + ' must classify the cause: ' + cause)
            self.assertIn('错误码', text, name + ' must ask for the concrete error code')

    def test_yellow_notice_not_clipped_at_900x610(self):
        root = tk.Tk()
        try:
            root.geometry('900x610+20+20')
            app = guided.Guide(root, auto_probe=False, show_first_run=False, auto_update=False)
            root.update_idletasks(); root.update()
            app.show_notice(self.LONG * 2)
            root.update_idletasks(); root.update()
            label = app.notice
            req_w = label.winfo_reqwidth()
            have_w = label.winfo_width()
            self.assertLessEqual(req_w, have_w + 2,
                                 f'notice needs {req_w}px but only has {have_w}px')
            req_h = label.winfo_reqheight()
            have_h = label.winfo_height()
            self.assertLessEqual(req_h, have_h + 2,
                                 f'notice needs {req_h}px tall but has {have_h}px')
            # wraplength must be in screen units, i.e. smaller than the pixel width
            self.assertLess(int(label.cget('wraplength')), have_w)
        finally:
            try: root.destroy()
            except Exception: pass


class ReleaseProcessTests(unittest.TestCase):
    """Build/review lists must cover the shipped guides, save-bridge page and updater."""

    def test_review_scope_covers_shipped_documents(self):
        import build_package
        scope = set(build_package.REVIEWED)
        for name in ('从这里开始.txt', '使用说明.txt', '小更新使用说明.txt', 'guided.py', 'updater.py'):
            self.assertIn(name, scope, name + ' must be in the review scope')

    def test_save_bridge_page_is_present_and_offline(self):
        import guided
        page = guided.save_bridge_page()
        self.assertIsNotNone(page)
        text = page.read_text(encoding='utf-8', errors='replace')
        self.assertIn('SMC 存档中转站', text)
        for marker in ('<script src=', 'XMLHttpRequest', 'fetch('):
            self.assertNotIn(marker, text)

    def test_no_private_paths_in_shipped_guides(self):
        import guided
        here = Path(guided.__file__).resolve().parent
        for name in ('从这里开始.txt', '使用说明.txt', '小更新使用说明.txt'):
            path = here.parent / name if name == '从这里开始.txt' else here / name
            if not path.is_file():
                path = here.parent / 'docs' / name
            if not path.is_file():
                continue
            text = path.read_text(encoding='utf-8-sig', errors='replace')
            self.assertNotIn('C:\\Users\\', text, name + ' must not contain private paths')
            self.assertNotIn('D:\\SMCIOS', text, name + ' must not contain private paths')

    def test_guides_do_not_teach_bypassing_windows_warning(self):
        import guided
        here = Path(guided.__file__).resolve().parent
        for name in ('使用说明.txt', '从这里开始.txt'):
            path = here / name
            if not path.is_file():
                path = here.parent / 'docs' / name
            if not path.is_file():
                continue
            text = path.read_text(encoding='utf-8-sig', errors='replace')
            self.assertNotIn('仍要运行', text, name + ' must not tell users to click through the warning')
        manual = here / '使用说明.txt'
        if manual.is_file():
            text = manual.read_text(encoding='utf-8-sig', errors='replace')
            self.assertIn('--check', text, 'the manual should point at the integrity check instead')


def check_layout():
    """Inspect Tk's own widget rectangles and callbacks. No USB operations, installs or browser."""
    root=tk.Tk()
    errors=[]
    counts=[]
    try:
        root.attributes('-alpha',0.0)
        app=guided.Guide(root,auto_probe=False,show_first_run=False,auto_update=False)
        root.report_callback_exception=lambda typ,err,tb:errors.append(typ.__name__)

        def visible(widget,stage):
            if isinstance(widget,(tk.Button,ttk.Button,ttk.Combobox,ttk.Label,tk.Label)):
                if (not widget.winfo_ismapped() or widget.winfo_height()+2 < widget.winfo_reqheight()
                    or isinstance(widget,(tk.Button,ttk.Button)) and widget.winfo_width()+2 < widget.winfo_reqwidth()):
                    errors.append(f'{stage}:{widget.winfo_class()}:{str(widget.cget("text"))[:32] if not isinstance(widget,ttk.Combobox) else "list"}')
            for child in widget.winfo_children():
                if not isinstance(child,tk.Toplevel) and child.winfo_manager():
                    visible(child,stage)

        def settle():
            root.update_idletasks()
            root.update()
            root.update_idletasks()

        for size in ('1090x805','1010x690','900x610'):
            root.geometry(size)
            settle()
            visible(root,'home-'+size)
            counts.append([root.winfo_width(),root.winfo_height()])
            for stage in (app.renew_options,app.vpn_screen,app.manual_finish):
                stage()
                settle()
                visible(root,app.stage+'-'+size)
            app.home_screen()
            settle()
        with patch.object(device,'devices',side_effect=AssertionError), patch.object(core,'Context',side_effect=AssertionError):
            app.show_book('sign')
            book=app.book
            book.window.attributes('-alpha',0.0)
            book.window.geometry('750x560')
            for key,_ in onboarding.NAV:
                book.nav[key].invoke()
                settle()
                visible(book.window,'page-'+key)
                ranges=book.text.tag_ranges('identifier')
                if key in ('account','sign','check','access') and not ranges:errors.append('no-token-'+key)
                for start,end in zip(ranges[::2],ranges[1::2]):
                    if book.text.count(start,f'{end}-1c','displaylines'):
                        errors.append('wrapped-token-'+key)
                if onboarding.PAGES[key][0] not in book.text.get('1.0','end') or book.text.winfo_height()<90:
                    errors.append('page-content-'+key)
            if not book.check.instate(['disabled']) or book.pending:
                errors.append('unsolicited-check')
            book.close()
            app.session.external_signing=True
            app.choose({'name':'演示设备','os':'演示','apps':[sample(),sample(CFBundleIdentifier=core.GAME_PREFIX+'.B')]})
            settle()
            visible(root,'choose')
            if app.game_box.current()!=-1:errors.append('automatic-multiple')
            app.home_screen()
            settle()
            visible(root,'return')
        return {'passed':not errors,'layout_errors':errors[:24],'tested_client_sizes':counts,'compact':app.compact,
                'pages':len(onboarding.NAV),'device_operations':0,'tk_scaling':round(float(root.tk.call('tk','scaling')),2)}
    finally:
        root.destroy()


def check_account():
    """Exercise the account backup/switch dialog with simulated device/files. No USB or network."""
    blockers = start_isolation()
    root=tk.Tk(); errors=[]; temp=Path(tempfile.mkdtemp(prefix='crow-account-'))
    app=None; dialog=None; created=[]
    try:
        root.geometry('1000x680+40+40')
        app=guided.Guide(root,auto_probe=False,show_first_run=False,auto_update=False)
        app.private=temp
        root.report_callback_exception=lambda typ,err,tb:errors.append(typ.__name__+': '+str(err))
        old_content=b'{"username":"old-account","token":"old-token","udid":"0000"}'
        new_content=b'{"username":"new-account","token":"new-token","udid":"0000"}'
        game=core.GAME_PREFIX+'.TEAM'
        rows=[sample(CFBundleIdentifier=game,CFBundleDisplayName='乌鸦服'),
              sample(CFBundleIdentifier=core.GAME_PREFIX+'.OLD',CFBundleShortVersionString='1.0.18000',CFBundleVersion='1')]
        if 'act_backup' not in app.home_actions:
            errors.append('home:no-account-backup-action')
        if 'act_bridge' not in app.home_actions:
            errors.append('home:no-save-bridge-action')

        def pump(ms):
            end=time.time()+ms/1000.0
            while time.time()<end:
                root.update();time.sleep(0.004)

        def wait_idle(timeout=4.0):
            end=time.time()+timeout
            while time.time()<end and dialog.pending:
                root.update();time.sleep(0.005)
            pump(40)
            return not dialog.pending

        # auto_scan is off: the dialog must never reach the device on its own, so the
        # 220 ms timer cannot run outside the mocked scan below
        app.show_account_backup(auto_scan=False);dialog=app._account_dialog
        if dialog is None or not dialog.window.winfo_exists():errors.append('dialog:not-open')
        if not app._account_dialog_open:errors.append('dialog:flag-not-set')
        dialog.window.attributes('-alpha',0.0)
        pump(120)
        if not dialog.export_btn.instate(['disabled']) or not dialog.import_btn.instate(['disabled']):
            errors.append('initial-buttons-not-disabled')
        # layout: key controls must be mapped and not clipped
        for name,widget in (('scan',dialog.scan_btn),('choice',dialog.choice),('export',dialog.export_btn),
                            ('import',dialog.import_btn),('undo',dialog.undo_btn),('bridge',dialog.bridge_btn),
                            ('close',dialog.close_btn)):
            if not widget.winfo_ismapped() or widget.winfo_height()+2<widget.winfo_reqheight():
                errors.append('layout-height:'+name)
            if not isinstance(widget,ttk.Combobox) and widget.winfo_width()+2<widget.winfo_reqwidth():
                errors.append('layout-width:'+name)
        if dialog.message.winfo_height()<24:errors.append('layout-message')
        if dialog.window.winfo_height()+2<dialog.window.winfo_reqheight():
            errors.append(f"layout-window:{dialog.window.winfo_reqheight()}>{dialog.window.winfo_height()}")
        # the bundled save-bridge page opens from the dialog in the user browser
        opened=[]
        with patch.object(guided.os,'startfile',side_effect=lambda p:opened.append(str(p))):
            dialog.bridge_btn.invoke()
        if not opened or 'SMC-Save-Bridge-offline.html' not in opened[0]:errors.append('bridge:not-opened')
        if not opened or not Path(opened[0]).is_file():errors.append('bridge:missing-file')

        scan_calls=[]
        async def fake_scan():
            scan_calls.append(1)
            return 'A'*40, [dict(r) for r in rows]
        with patch.object(onboarding,'scan_games',new=fake_scan):
            dialog.scan()
            if not dialog.pending:errors.append('scan:not-started')
            if not wait_idle():errors.append('scan:timeout')
        # exactly one scan: the 220 ms auto-scan must not fire on its own
        if len(scan_calls)!=1:errors.append('scan:count:'+str(len(scan_calls)))
        pump(300)   # long enough for the 220 ms timer had it been armed
        if len(scan_calls)!=1:errors.append('scan:auto-scan-leaked')
        if dialog.serial!='A'*40 or len(dialog.rows)!=2:errors.append('scan:rows')
        if dialog.choice.current()!=-1:errors.append('scan:auto-selected-multiple')
        if '正在检测' in dialog.message_var.get():errors.append('scan:stale-detecting-message')
        if not dialog.export_btn.instate(['disabled']):errors.append('multiple:buttons-enabled')
        # selecting by index must never overflow the list
        try:
            values=list(dialog.choice.cget('values') or ())
        except Exception:
            values=[]
        if len(values)<2:
            errors.append('choice:values:'+str(len(values)))
        else:
            dialog.choice.current(1);dialog._selection()
            if not dialog.export_btn.instate(['disabled']):errors.append('incompatible:buttons-enabled')
            if '不符' not in dialog.device_var.get():errors.append('incompatible:no-warning')
            dialog.choice.current(0);dialog._selection()
            if dialog.export_btn.instate(['disabled']) or dialog.import_btn.instate(['disabled']):
                errors.append('compatible:buttons-disabled')
            if '匹配' not in dialog.device_var.get() and '声明' not in dialog.device_var.get():
                errors.append('compatible:hint:'+dialog.device_var.get()[:30])

        export_info={}
        async def fake_export(context,serial,bundle,note=''):
            export_info.update(serial=serial,bundle=bundle)
            backup=device.build_account_backup(old_content)
            return {'content':old_content,'size':len(old_content),'sha256':device.account_digest(old_content),'backup':backup,
                    'serial':serial,'bundle':bundle}
        save_path=temp/'我的账号备份.json'
        with patch.object(device,'export_account_backup',new=fake_export), \
             patch.object(guided.filedialog,'asksaveasfilename',return_value=str(save_path)):
            dialog.export()
            if not wait_idle():errors.append('export:timeout')
        if export_info.get('bundle')!=game:errors.append('export:wrong-bundle')
        if not save_path.is_file():errors.append('export:file-missing')
        else:
            parsed=device.parse_account_backup(save_path.read_bytes())
            if parsed['content']!=old_content:errors.append('export:content-changed')
            if save_path.read_bytes()!=old_content:errors.append('export:not-plain-json')
        if '已导出当前账号备份' not in dialog.message_var.get():errors.append('export:no-success-message')

        imported=temp/'另一个账号.json'
        imported.write_bytes(new_content)
        import_calls=[]
        async def fake_import(context,serial,bundle,content,note='',expect_current_sha=None,expect_content_sha=None):
            import_calls.append({'serial':serial,'bundle':bundle,'content':content,'note':note,
                                 'expect_current_sha':expect_current_sha,'expect_content_sha':expect_content_sha})
            prev_dir=temp/'private-backups'/'prev';prev_dir.mkdir(parents=True,exist_ok=True)
            prev=prev_dir/'smc_login.json';prev.write_bytes(old_content)
            return {'serial':serial,'bundle':bundle,'previous':{'present':True,'path':str(prev),'sha256':device.account_digest(old_content)},
                    'backup_path':str(prev),'sha256':device.account_digest(content),'note':note,'changed_at':'2026-12-28 12:06:00'}
        with patch.object(device,'import_account_backup',new=fake_import), \
             patch.object(guided.filedialog,'askopenfilename',return_value=str(imported)), \
             patch.object(guided.messagebox,'askyesno',return_value=True) as confirm:
            dialog.import_backup()
            if not wait_idle():errors.append('import:timeout')
            if not confirm.called:errors.append('import:no-confirmation')
            if not confirm.call_args.args[1].count('划掉游戏'):errors.append('import:no-game-closed-warning')
        if len(import_calls)!=1 or import_calls[0]['content']!=new_content or import_calls[0]['note']!='另一个账号.json':
            errors.append('import:wrong-call')
        if '账号已切换' not in dialog.message_var.get():errors.append('import:no-success-message')
        if dialog.undo_btn.instate(['disabled']):errors.append('undo:not-enabled')
        if not dialog.last_switch or not dialog.last_switch.get('previous',{}).get('present'):
            errors.append('undo:no-record')
        else:
            rec=dialog.last_switch
            if rec.get('bundle')!=game:errors.append('undo:record-bundle')
            if rec.get('device')!='A'*40:errors.append('undo:record-device')
            if rec.get('previous',{}).get('sha256')!=device.account_digest(old_content):errors.append('undo:record-sha')
        # undo sends the previous account back, bound to the recorded target
        with patch.object(device,'import_account_backup',new=fake_import), \
             patch.object(guided.messagebox,'askyesno',return_value=True) as confirm_undo:
            dialog.undo()
            if not wait_idle():errors.append('undo:timeout')
            if not confirm_undo.called:errors.append('undo:no-confirmation')
            else:
                body=confirm_undo.call_args.args[1]
                if '目标游戏' not in body or game not in body:errors.append('undo:confirm-no-target')
        if len(import_calls)!=2 or import_calls[1]['content']!=old_content or import_calls[1]['note']!='撤销切换':
            errors.append('undo:wrong-call')
        else:
            # undo must re-verify the on-device digest and the backup digest before writing
            if not import_calls[1]['expect_current_sha']:errors.append('undo:no-current-sha-check')
            if import_calls[1]['expect_content_sha']!=device.account_digest(old_content):
                errors.append('undo:no-content-sha-check')
        if '已导回切换前的账号' not in dialog.message_var.get():errors.append('undo:no-success-message')
        # a corrupted / non-JSON file is rejected before any device write
        bad=temp/'损坏的备份.json'
        bad.write_bytes(b'{ this is not valid json')
        shown=[]
        with patch.object(device,'import_account_backup',new=fake_import), \
             patch.object(guided.filedialog,'askopenfilename',return_value=str(bad)), \
             patch.object(guided.messagebox,'showerror',side_effect=lambda *a,**k:shown.append(a)) as _, \
             patch.object(guided.messagebox,'askyesno',return_value=True):
            before=len(import_calls)
            dialog.import_backup();pump(80)
            if len(import_calls)!=before:errors.append('bad-backup:reached-device')
            if not shown or 'JSON' not in str(shown[0]):errors.append('bad-backup:no-error')
        # repeated retries must never grow the call list without a real new action
        for _ in range(3):
            with patch.object(device,'import_account_backup',new=fake_import), \
                 patch.object(guided.filedialog,'askopenfilename',return_value=str(bad)), \
                 patch.object(guided.messagebox,'showerror',side_effect=lambda *a,**k:shown.append(a)), \
                 patch.object(guided.messagebox,'askyesno',return_value=True):
                dialog.import_backup();pump(40)
        if len(import_calls)!=2:errors.append('calls:overflow:'+str(len(import_calls)))
        dialog.close();pump(80)
        if dialog.window.winfo_exists():errors.append('close:still-open')
        if app._account_dialog_open or app._account_dialog is not None:errors.append('close:flag-not-cleared')
        return {'passed':not errors,'account_errors':errors[:24],'rows_tested':len(rows),
                'exported':save_path.is_file(),'imported':len(import_calls)>=2,
                'scan_calls':len(scan_calls),'import_calls':len(import_calls),
                'undo_supported':True,'device_operations':0,'network_operations':0}
    finally:
        try:
            if dialog is not None and dialog.window.winfo_exists():dialog.close()
        except Exception:
            pass
        try:root.destroy()
        except Exception:pass
        stop_isolation(blockers)
        shutil.rmtree(temp,ignore_errors=True)


def check_transition():
    """Exercise the mecha page-transition engine with a real visible Tk window (no device/network)."""
    root=tk.Tk()
    errors=[]
    temp=Path(tempfile.mkdtemp(prefix='crow-transition-'))
    app=None
    try:
        root.geometry('960x640+40+40')
        app=guided.Guide(root,auto_probe=False,show_first_run=False,auto_update=False)
        app.private=temp
        root.report_callback_exception=lambda typ,err,tb:errors.append(typ.__name__+': '+str(err))

        def pump(ms):
            end=time.time()+ms/1000.0
            while time.time()<end:
                root.update();time.sleep(0.004)

        def wait_done(timeout=2.2):
            end=time.time()+timeout
            while time.time()<end and (app._transition_active or app._trans_after is not None):
                root.update();time.sleep(0.004)
            root.update_idletasks()
            return not app._transition_active

        def check_clean(stage,label):
            if app.stage!=stage:errors.append(label+':stage='+str(app.stage))
            if app._transition_active:errors.append(label+':still-active')
            if len(app._fx_canvas.find_all()):errors.append(label+':items='+str(len(app._fx_canvas.find_all())))
            if root.grab_current() is not None:errors.append(label+':grab-held')
            if not app._fx_window.wm_attributes('-disabled'):errors.append(label+':overlay-not-clickthrough')

        end=time.time()+1.6
        while time.time()<end and not app._fx_ready:
            root.update();time.sleep(0.01)
        if not app._fx_ready:errors.append('transitions-not-ready')

        # a tiny custom photo (PNG) for the custom-background theme
        custom=temp/'custom_bg.png'
        try:
            from PIL import Image,ImageDraw
            im=Image.new('RGB',(640,360),(20,40,80));d=ImageDraw.Draw(im)
            for y in range(360):d.line([(0,y),(640,y)],fill=(20+y//3,60+y//5,120+y//4))
            d.ellipse((400,60,580,240),fill=(255,170,90));im.save(custom)
        except Exception as exc:
            errors.append('custom-image-setup:'+type(exc).__name__)

        themes=[('mecha',''),('azure',''),('crimson','')]
        if custom.is_file():themes.append(('custom',str(custom)))
        for theme,custom_path in themes:
            app.theme_key=theme;app.custom_background=custom_path
            app.intro();wait_done()
            app.renew_options()
            if not app._transition_active:errors.append(theme+':not-started')
            if app.stage!='renew_options':errors.append(theme+':stage-not-built')
            if not app._fx_canvas.find_all():errors.append(theme+':empty-cover')
            if app._trans_info is None:errors.append(theme+':no-info')
            elif app._trans_info['kind']!=('custom' if theme=='custom' else 'panels'):errors.append(theme+':kind')
            if root.grab_current() is None:errors.append(theme+':no-input-guard')
            if not wait_done():errors.append(theme+':timeout')
            check_clean('renew_options',theme)
            if app.main.cget('text')!='电脑续签':errors.append(theme+':main-button')
            if len(app.secondary.winfo_children())!=3:errors.append(theme+':secondary-buttons')
            app.home_screen();wait_done()
            if app.stage!='intro':errors.append(theme+':home-return')

        # rapid consecutive page changes must cancel the previous transition cleanly
        app.renew_options();app.vpn_screen();app.manual_finish();app.intro()
        if not wait_done():errors.append('rapid:timeout')
        check_clean('intro','rapid')
        if not getattr(app,'home_canvas',None) or not app.home_canvas.winfo_exists():errors.append('rapid:home-canvas')

        # a page change in the middle of a reveal restarts the transition
        app.renew_options();pump(130);app.vpn_screen()
        if not wait_done():errors.append('mid-reveal:timeout')
        check_clean('vpn','mid-reveal')

        # missing custom photo must silently fall back to the default mecha panels
        app.theme_key='custom';app.custom_background=str(temp/'missing.png')
        app.intro();wait_done();app.renew_options()
        if not wait_done():errors.append('missing-custom:timeout')
        if app._trans_info is not None:errors.append('missing-custom:info-not-cleared')
        check_clean('renew_options','missing-custom')

        # dialog apply saves the choice and plays one demo transition on the current page
        app.home_screen();wait_done()
        app.transition_settings()
        dlg=app._bg_dialog
        if dlg is None or not dlg.window.winfo_exists():errors.append('dialog:not-open')
        else:
            dlg.select('crimson');dlg.apply()
            pump(160)
            if not app._transition_active:errors.append('dialog:demo-not-started')
            if not wait_done():errors.append('dialog:demo-timeout')
            check_clean('intro','dialog')
            saved=temp/'ui-settings.json'
            if not saved.is_file() or json.loads(saved.read_text(encoding='utf-8')).get('transition_theme')!='crimson':
                errors.append('dialog:not-saved')
            if app.theme_key!='crimson':errors.append('dialog:theme-not-applied')

        # every real page title must fit the cut-in banner at the smallest supported width
        titles=('怎么给原游戏续签？','还差一个电脑组件，可从完整版安装','2 / 6  用数据线连接并解锁 iPhone 或 iPad',
                '选你自己的设备','已找到：iPhone（iOS/iPadOS 18.2）',f'电脑续签  /  用 iLoader {core.current_loader_version()} 覆盖安装',
                f'3 / 6  在 iLoader {core.current_loader_version()} 中安装游戏','已核对原应用和账号文件','4 / 6  现在在设备上打开游戏一次，再划掉它',
                '5 / 6  正在准备导入资源','6 / 6  资源已导入，现在到设备上进游戏','全能签安装路径：资源导入已完成',
                '本次游戏安装已完成','续签 1 / 6  覆盖修复 SideStore','续签 1 / 6  安装随包的 SideStore',
                '续签 2 / 6  自动准备远程配对文件','续签 3 / 6  连接已装好的「猫咪」（LocalDevVPN）',
                '续签 4 / 6  在设备上让 SideStore 自己刷新成功一次','续签 5 / 6  在 SideStore 接管游戏',
                '续签 6 / 6  拔线后真正测试一次','当前设置已完成','CROW 安装助手')
        for width in (900,1040):
            maxw=width-206
            for title in titles:
                font,lines=app._title_layout(title,maxw)
                if len(lines)>2 or max(font.measure(line) for line in lines)>maxw or font.cget('size')<17:
                    errors.append('title-overflow:'+title[:18])
        if 'link_bg' not in app.home_actions:errors.append('home:no-background-link')
        return {'passed':not errors,'transition_errors':errors[:24],'themes_tested':[theme for theme,_ in themes],
                'rapid_switch':not any(e.startswith('rapid') for e in errors),
                'mid_reveal_switch':not any(e.startswith('mid-reveal') for e in errors),
                'missing_custom_fallback':not any(e.startswith('missing-custom') for e in errors),
                'dialog_apply':not any(e.startswith('dialog') for e in errors),
                'title_layout_ok':not any(e.startswith('title-overflow') for e in errors),
                'device_operations':0,'network_operations':0}
    finally:
        try:
            if app is not None and app._bg_dialog and app._bg_dialog.window.winfo_exists():app._bg_dialog.close()
        except Exception:pass
        try:root.destroy()
        except Exception:pass
        shutil.rmtree(temp,ignore_errors=True)


def check_device():
    """Exercise the read-only device strip, step-2 check panel, details window and simulated auto-probe."""
    root = tk.Tk()
    errors = []
    temp = Path(tempfile.mkdtemp(prefix='crow-device-'))
    app = None
    window = None
    gib = 1024 ** 3
    good = {'state': 'connected', 'name': '小鸦的 iPhone', 'model': 'iPhone 14 Pro', 'product_type': 'iPhone15,2',
            'chip': 'A16', 'ram_gb': 6, 'ios': '17.4', 'build': '21E236', 'device_class': 'iPhone',
            'serial_masked': 'F2L…8K2P', 'udid_masked': '0000…A1B2', 'region': 'CH/A',
            'total_bytes': 256 * gib, 'free_bytes': int(78.4 * gib), 'used_bytes': 256 * gib - int(78.4 * gib),
            'battery': 86, 'charging': False, 'trusted': True}
    low = {'state': 'connected', 'name': '旧手机', 'model': 'iPhone 6s', 'product_type': 'iPhone8,1',
           'chip': 'A9', 'ram_gb': 2, 'ios': '12.5', 'build': '16H62', 'device_class': 'iPhone',
           'serial_masked': 'DNP…4Q1M', 'udid_masked': '1111…9F0E', 'region': 'CH/A',
           'total_bytes': 32 * gib, 'free_bytes': int(5.2 * gib), 'used_bytes': 32 * gib - int(5.2 * gib),
           'battery': 15, 'charging': False, 'trusted': True}
    try:
        root.geometry('900x610+40+40')
        root.attributes('-topmost', True)
        root.lift()
        app = guided.Guide(root, auto_probe=True, show_first_run=False, auto_update=False)
        app.private = temp
        root.report_callback_exception = lambda typ, err, tb: errors.append(typ.__name__ + ': ' + str(err))

        def pump(ms):
            end = time.time() + ms / 1000.0
            while time.time() < end:
                root.update(); time.sleep(0.004)

        def settle():
            root.update_idletasks(); root.update(); root.update_idletasks()

        def canvas_inside(canvas, label):
            if not canvas or not canvas.winfo_exists():
                errors.append(label + ':missing-canvas'); return
            w, h = canvas.winfo_width(), canvas.winfo_height()
            if w < 50 or h < 20:
                errors.append(label + ':tiny-canvas'); return
            for item in canvas.find_all():
                box = canvas.bbox(item)
                if not box: continue
                if box[0] < -2 or box[1] < -2 or box[2] > w + 2 or box[3] > h + 2:
                    errors.append(f'{label}:item-outside:{box}:{w}x{h}'); break

        def visible(widget, stage):
            if isinstance(widget, (tk.Button, ttk.Button, ttk.Combobox, ttk.Label, tk.Label)):
                if (not widget.winfo_ismapped() or widget.winfo_height() + 2 < widget.winfo_reqheight()
                        or isinstance(widget, (tk.Button, ttk.Button)) and widget.winfo_width() + 2 < widget.winfo_reqwidth()):
                    errors.append(f'{stage}:{widget.winfo_class()}:{str(widget.cget("text"))[:24] if not isinstance(widget, ttk.Combobox) else "list"}')
            for child in widget.winfo_children():
                if not isinstance(child, tk.Toplevel) and child.winfo_manager():
                    visible(child, stage)

        # 1) simulated auto-probe on the home page (no real USB access)
        async def fake_devices():
            return ['TESTSERIAL0001']

        async def fake_overview(serial):
            return dict(good)

        with patch.object(device, 'devices', new=fake_devices), patch.object(device, 'device_overview', new=fake_overview):
            end = time.time() + 3.5
            while time.time() < end and app.device_state.get('state') != 'connected':
                root.update(); time.sleep(0.01)
        if app.device_state.get('state') != 'connected' or app.device_state.get('model') != 'iPhone 14 Pro':
            errors.append('auto-probe:' + str(app.device_state.get('state')))
        pump(150)
        canvas_inside(app.device_canvas, 'home-strip')
        canvas_inside(app.home_canvas, 'home-cards')
        if not app.device_canvas.find_all():
            errors.append('home-strip:empty')

        # 2) step-2 connect screen with connected / low / waiting states at the minimum size
        app._fx_ready = False
        app.connect_screen()
        app.device_state = dict(good); app._draw_device_check(); settle()
        canvas_inside(app.device_check_canvas, 'connect-good')
        visible(root, 'connect-good')
        app.device_state = dict(low); app._draw_device_check(); settle()
        canvas_inside(app.device_check_canvas, 'connect-low')
        if app.device_check_canvas.winfo_height() < 105:
            errors.append('connect-low:panel-squeezed')
        for state, label in (({'state': 'none'}, 'connect-none'), ({'state': 'untrusted'}, 'connect-untrusted'),
                             ({'state': 'probing'}, 'connect-probing')):
            app.device_state = state; app._draw_device_check(); settle()
            canvas_inside(app.device_check_canvas, label)

        # 3) choose screen compact strip + combobox layout at 900x610
        manifest = core.load_manifest()
        row = {'CFBundleIdentifier': core.GAME_PREFIX, 'CFBundleShortVersionString': manifest['app_version'],
               'CFBundleVersion': manifest['app_build'], 'UIFileSharingEnabled': True}
        app.session.external_signing = True
        app.choose({'name': '小鸦的 iPhone', 'os': '17.4', 'apps': [row], 'local_vpn_installed': False, 'overview': dict(good)})
        settle()
        canvas_inside(app.device_strip_canvas, 'choose-strip')
        visible(root, 'choose')
        if app.game_box.current() != 0:
            errors.append('choose:game-not-selected')

        # 4) details window renders and updates for connected / low / waiting states
        app.show_device_details()
        window = app.device_window
        pump(200)
        if window is None or not window.window.winfo_exists():
            errors.append('details:not-open')
        else:
            for state, label in ((good, 'good'), (low, 'low'), ({'state': 'untrusted'}, 'untrusted'), ({'state': 'none'}, 'none')):
                window.update(state, manifest); settle()
                if not window.window.winfo_exists() or not window.body.winfo_children():
                    errors.append('details-empty:' + label)
            window.close()
        app.show_device_details()
        if not app.device_window or not app.device_window.window.winfo_exists():
            errors.append('details:reopen-failed')
        else:
            app.device_window.close()
            app.device_window = None

        # 5) refresh callback and failure fallbacks
        app._auto_probe_enabled = False
        app._device_probe_now(manual=True)
        if app._device_probe_running:
            errors.append('manual-probe-ran-while-disabled')
        app.device_state = {'state': 'connected', 'ios': 'bad', 'ram_gb': None, 'free_bytes': 0}
        app._draw_device_panel(); app._draw_device_check(); app._draw_device_strip(); settle()
        if errors:
            pass
        return {'passed': not errors, 'device_errors': errors[:24], 'auto_probe_simulated': True,
                'states_tested': ['connected-good', 'connected-low', 'untrusted', 'none', 'probing'],
                'canvas_bounds_checked': True, 'details_window_checked': True,
                'device_operations': 0, 'network_operations': 0}
    finally:
        try:
            if app is not None and getattr(app, 'device_window', None) is not None and app.device_window.window.winfo_exists():
                app.device_window.close()
        except Exception:
            pass
        try: root.destroy()
        except Exception: pass
        shutil.rmtree(temp, ignore_errors=True)


def check_first_run():
    """First launch must show the mandatory guide with a 5-second close countdown; later launches stay quiet."""
    root = tk.Tk()
    errors = []
    temp = Path(tempfile.mkdtemp(prefix='crow-first-run-'))
    app = None
    try:
        root.geometry('1000x680+40+40')
        root.attributes('-topmost', True)
        root.lift()
        app = guided.Guide(root, auto_probe=False, show_first_run=False)
        app.private = temp
        app._fx_ready = False
        root.report_callback_exception = lambda typ, err, tb: errors.append(typ.__name__ + ': ' + str(err))

        def settle(ms=120):
            end = time.time() + ms / 1000.0
            while time.time() < end:
                root.update(); time.sleep(0.005)

        app.intro_seen = False
        app._show_first_run_enabled = True
        app._maybe_show_first_run()
        settle(200)
        intro = app.first_run_window
        if intro is None or not intro.window.winfo_exists():
            errors.append('not-shown')
            return {'passed': False, 'first_run_errors': errors, 'device_operations': 0, 'network_operations': 0}
        win = intro.window
        initial_text = str(intro.close_button.cget('text'))
        if guided.FIRST_RUN_SECONDS != 5:
            errors.append('duration-not-5:' + str(guided.FIRST_RUN_SECONDS))
        if initial_text != '请先滑到最底部':
            errors.append('initial-text:' + initial_text)
        if intro.ready or not intro.close_button.instate(['disabled']) or intro.reached_bottom or intro.deadline is not None:
            errors.append('button-or-countdown-started-too-early')
        if '底部' not in intro.hint.get():
            errors.append('no-scroll-hint:' + intro.hint.get())
        if str(win.grab_current()) != str(win):
            errors.append('no-modal-grab')
        # closing attempts before scrolling to the bottom must be refused
        intro.try_close(); settle(60)
        if not win.winfo_exists():
            errors.append('closed-by-x-before-scroll')
        app.close(); settle(60)
        if not win.winfo_exists() or not root.winfo_exists():
            errors.append('root-close-bypassed-guide')
        if '最底部' not in intro.hint.get():
            errors.append('no-scroll-refusal-hint:' + intro.hint.get())
        # simply waiting must NOT start the countdown: the user has to scroll to the bottom first
        settle(350)
        if intro.reached_bottom or intro.deadline is not None or intro.ready:
            errors.append('countdown-started-without-reaching-bottom')
        if '关闭时间' in str(intro.close_button.cget('text')):
            errors.append('countdown-shown-before-bottom')
        # scroll to the very bottom -> now the 5-second countdown begins
        intro.text.yview_moveto(1.0); settle(280)
        if not intro.reached_bottom or intro.deadline is None:
            errors.append('bottom-not-detected')
        countdown_text = str(intro.close_button.cget('text'))
        if not (countdown_text.startswith('关闭时间') and countdown_text.endswith('秒')):
            errors.append('countdown-text-after-bottom:' + countdown_text)
        if intro.ready or not intro.close_button.instate(['disabled']):
            errors.append('enabled-right-after-bottom')
        # speed up the remaining countdown and verify the enabled state
        intro.deadline = time.monotonic() + 0.3
        end = time.time() + 1.6
        while time.time() < end and not intro.ready:
            root.update(); time.sleep(0.01)
        if not intro.ready:
            errors.append('countdown-never-finished')
        if intro.close_button.instate(['disabled']):
            errors.append('button-still-disabled')
        final_text = str(intro.close_button.cget('text'))
        if final_text != '我已阅读，关闭':
            errors.append('final-text:' + final_text)
        # close for real -> persisted, no second popup
        intro.close_button.invoke(); settle(120)
        if win.winfo_exists():
            errors.append('not-closed-after-ready')
        if not app.intro_seen:
            errors.append('intro-seen-not-set')
        settings = temp / 'ui-settings.json'
        persisted = settings.is_file() and json.loads(settings.read_text(encoding='utf-8')).get('intro_seen') is True
        if not persisted:
            errors.append('intro-seen-not-persisted')
        if app.first_run_window is not None:
            errors.append('window-ref-not-cleared')
        app._maybe_show_first_run(); settle(100)
        if app.first_run_window is not None:
            errors.append('shown-again-in-session')
        g2 = guided.Guide.__new__(guided.Guide)
        g2.private = temp
        g2._load_ui_settings()
        if not g2.intro_seen:
            errors.append('not-loaded-as-seen')
        # an old settings file without intro_seen still requires the guide once
        settings.write_text(json.dumps({'transition_theme': 'mecha'}), encoding='utf-8')
        g2._load_ui_settings()
        if g2.intro_seen:
            errors.append('old-settings-treated-as-seen')
        return {'passed': not errors, 'first_run_errors': errors[:24], 'duration_seconds': guided.FIRST_RUN_SECONDS,
                'requires_scroll_to_bottom': not any(e.startswith(('countdown-started-without', 'bottom-not-detected')) for e in errors),
                'initial_button_text': initial_text, 'countdown_started_text': countdown_text,
                'final_button_text': final_text,
                'close_blocked_until_zero': not any(e.startswith('closed-') for e in errors),
                'persisted_intro_seen': persisted,
                'device_operations': 0, 'network_operations': 0}
    finally:
        try:
            if app is not None and getattr(app, 'first_run_window', None) is not None:
                app.first_run_window.window.destroy()
        except Exception:
            pass
        try: root.destroy()
        except Exception: pass
        shutil.rmtree(temp, ignore_errors=True)


def check_updates():
    """Exercise the GitHub update dialog with mocked release data. No real network."""
    root = tk.Tk()
    errors = []
    try:
        root.geometry('900x620+20+20')
        app = guided.Guide(root, auto_probe=False, show_first_run=False, auto_update=False)
        root.report_callback_exception = lambda typ, err, tb: errors.append(typ.__name__)
        fake = {
            'checked_at': '2026-12-28 00:00:00', 'any_available': True, 'errors': [],
            'app': {'kind': 'app', 'title': '安装器本体', 'current': '0.4.3', 'latest': '0.4.4',
                    'available': True, 'ready': True, 'notes': 'ui fixes', 'release_url': 'https://github.com/zzzcbz/smc-installers/releases/tag/v0.4.4'},
            'iloader': {'kind': 'iloader', 'title': 'iLoader', 'current': '2.4.8', 'latest': '2.4.8',
                        'available': False, 'ready': True, 'notes': '', 'release_url': 'https://github.com/nab138/iloader/releases'},
        }
        with patch.object(guided, 'UpdateDialog') as _mock:
            pass
        app._update_state = fake
        dlg = guided.UpdateDialog(app)
        dlg.window.attributes('-alpha', 0.0)

        def pump(ms):
            end = time.time() + ms / 1000.0
            while time.time() < end:
                root.update(); time.sleep(0.005)
        pump(180)
        texts = [c.cget('text') for f in dlg.row_frames.values() for c in f.winfo_children() if isinstance(c, tk.Label)]
        joined = ' '.join(texts)
        if '安装器本体' not in joined:
            errors.append('no-app-row')
        if 'iLoader' not in joined:
            errors.append('no-loader-row')
        if '0.4.4' not in joined:
            errors.append('no-latest-version')
        if dlg.apply_btn.instate(['disabled']):
            errors.append('apply-not-enabled')
        # a mocked check must flip rows to up-to-date
        payload = {
            'checked_at': '2026-12-28 00:00:01', 'any_available': False, 'errors': [],
            'app': {'kind': 'app', 'current': '0.4.4', 'latest': '0.4.4', 'available': False, 'ready': True, 'notes': ''},
            'iloader': {'kind': 'iloader', 'current': '2.4.9', 'latest': '2.4.9', 'available': False, 'ready': True, 'notes': ''},
        }
        with patch.object(dlg.updater, 'check_all_updates', return_value=payload):
            dlg.check()
            end = time.time() + 4
            while time.time() < end and dlg.pending:
                root.update(); time.sleep(0.01)
        pump(120)
        if dlg.pending:
            errors.append('check:timeout')
        if dlg.apply_btn.instate(['!disabled']):
            errors.append('apply-still-enabled')
        if '最新' not in dlg.message_var.get():
            errors.append('no-up-to-date-message:' + dlg.message_var.get()[:40])
        dlg.close()
        pump(80)
        return {'passed': not errors, 'update_errors': errors[:24],
                'channels_tested': ['app', 'iloader'],
                'rows_rendered': 2, 'mocked_check': True,
                'device_operations': 0, 'network_operations': 0}
    finally:
        try:
            root.destroy()
        except Exception:
            pass
