"""Offline model/failure tests; never start installers or talk to an actual device."""
import ast
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, AsyncMock, patch
import asyncio
import hashlib
import tests as baseline
import core
import guided
import platform_tools
from diagnostics import TOPICS, DiagnosticsWindow, identify_error, topic_for_stage
from workflow import Session, game_choices, choose_installed_game
from friendly_errors import explain_error


class GuideTests(unittest.TestCase):
    def valid(self):
        return {'CFBundleIdentifier':'com.netease.g93na.TEAM','CFBundleShortVersionString':'v',
                'CFBundleVersion':'b','UIFileSharingEnabled':True}

    def test_external_mode_accepts_original_identifier_only_when_selected(self):
        base={**self.valid(),'CFBundleIdentifier':core.GAME_PREFIX}
        snapshot={'apps':[base,self.valid(),{**base,'CFBundleIdentifier':core.GAME_PREFIX+'Fake'}]}
        self.assertEqual(game_choices(snapshot),[self.valid()])
        self.assertEqual(game_choices(snapshot,True),[base,self.valid()])
        manifest={'app_version':'v','app_build':'b'}
        self.assertEqual(choose_installed_game(snapshot,set(),core.GAME_PREFIX,manifest,True),core.GAME_PREFIX)
        with self.assertRaises(core.SetupError):choose_installed_game(snapshot,set(),'',manifest,True)
        session=Session('a',True,'A')
        with self.assertRaises(core.SetupError):session.select('A',core.GAME_PREFIX)
        session.external_signing=True;session.select('A',core.GAME_PREFIX)
        with self.assertRaises(core.SetupError):session.need_resource_write()
        session.installation_verified=True
        with self.assertRaises(core.SetupError):session.need_resource_write()
        session.game_closed_confirmed=True;session.need_resource_write()
        session.select('B',core.GAME_PREFIX)
        with self.assertRaises(core.SetupError):session.need_resource_write()

    def test_external_mode_rejects_wrong_version_build_or_sharing(self):
        row={**self.valid(),'CFBundleIdentifier':core.GAME_PREFIX}
        for changes in ({'CFBundleShortVersionString':'old'},{'CFBundleVersion':'old'}, {'UIFileSharingEnabled':False}):
            with self.subTest(changes=changes),self.assertRaises(core.SetupError):
                choose_installed_game({'apps':[{**row,**changes}]},set(),core.GAME_PREFIX,
                                      {'app_version':'v','app_build':'b'},True)
        for bad in (core.GAME_PREFIX+'Fake',core.GAME_PREFIX+'.',core.GAME_PREFIX+'.x/y','unrelated.app'):
            with self.assertRaises(core.SetupError):core.game_bundle(bad)

    def test_external_start_needs_no_signing_tools_or_webview(self):
        guide=self.renewal_guide();guide.session=Session('a');guide.connect_screen=Mock();guide.small=Mock()
        guide.start(external=True)
        action,done=guide.run.call_args.args[1:]
        result={'platform_supported':True,'apple_driver_present':True,'webview_present':False}
        with patch.object(core,'prepare_local_files') as files,patch.object(core,'verified_tool') as tool, \
             patch.object(platform_tools,'inspect',return_value=result):
            done(action(Mock()))
        files.assert_called_once();tool.assert_not_called();guide.connect_screen.assert_called_once_with(True)
        guide.screen.assert_not_called()

    def test_external_selection_verifies_and_backs_up_without_loader(self):
        guide=self.renewal_guide();guide.session=Session('a',True,'A',external_signing=True)
        guide.choice_games=[{**self.valid(),'CFBundleIdentifier':core.GAME_PREFIX}]
        guide.game_box=Mock();guide.game_box.current.return_value=0;guide.before={core.GAME_PREFIX}
        guide.init_screen=Mock();guide.open_sign_game=Mock();guide.open_loader=Mock()
        with patch.object(guided.messagebox,'askyesno',return_value=True) as confirm:
            guide.confirm_device()
        self.assertIn(core.GAME_PREFIX,confirm.call_args.args[1])
        action,done=guide.run.call_args.args[1:]
        context=Mock();context.manifest={'app_version':'v','app_build':'b'}
        with patch.object(guided.device,'inspect_device',new=AsyncMock(return_value={'apps':guide.choice_games})), \
             patch.object(guided.device,'verify_install',new=AsyncMock()) as verify, \
             patch.object(guided.device,'backup_before_install',new=AsyncMock()) as backup:
            self.assertFalse(guide.session.installation_verified)
            done(action(context))
        verify.assert_awaited_once_with(context,'A',core.GAME_PREFIX)
        backup.assert_awaited_once_with(context,'A',core.GAME_PREFIX)
        guide.init_screen.assert_called_once();guide.open_sign_game.assert_not_called();guide.open_loader.assert_not_called()
        self.assertTrue(guide.session.installation_verified)

    def test_external_failed_verification_never_opens_resource_gate(self):
        guide=self.renewal_guide();guide.session=Session('a',True,'A',core.GAME_PREFIX,external_signing=True)
        guide.before=set();guide.init_screen=Mock()
        guide.verify_game();action=guide.run.call_args.args[1]
        context=Mock();context.manifest={'app_version':'v','app_build':'b'}
        with patch.object(guided.device,'inspect_device',new=AsyncMock(return_value={'apps':[
                {**self.valid(),'CFBundleIdentifier':core.GAME_PREFIX}]})), \
             patch.object(guided.device,'verify_install',new=AsyncMock(side_effect=core.SetupError('synthetic'))), \
             patch.object(guided.device,'backup_before_install',new=AsyncMock()) as backup:
            with self.assertRaises(core.SetupError):action(context)
        backup.assert_not_awaited();guide.init_screen.assert_not_called()
        with self.assertRaises(core.SetupError):guide.session.need_resource_write()

    def test_external_choice_confirmation_shows_complete_collision_ids(self):
        guide=self.renewal_guide();guide.session.external_signing=True;guide.verify_game=Mock()
        ids=[core.GAME_PREFIX+'.ABCDEFGHIJ',core.GAME_PREFIX+'.TEAM.ABCDEFGHIJ']
        self.assertEqual(ids[0][-10:],ids[1][-10:])
        guide.choice_games=[{**self.valid(),'CFBundleIdentifier':value} for value in ids]
        guide.game_box=Mock()
        for index,value in enumerate(ids):
            guide.game_box.current.return_value=index
            with patch.object(guided.messagebox,'askyesno',return_value=False) as confirm:
                guide.confirm_device()
            self.assertIn(value,confirm.call_args.args[1])
        guide.verify_game.assert_not_called()

    def test_recovery_revalidates_before_any_app_container_access(self):
        import device
        guide=self.renewal_guide();context=Mock();client=Mock()
        connection=Mock();connection.__aenter__=AsyncMock(return_value=client);connection.__aexit__=AsyncMock(return_value=None)
        service=Mock();module=Mock(HouseArrestService=service)
        with patch.dict('sys.modules',{'pymobiledevice3.services.house_arrest':module}), \
             patch.object(device,'connect',return_value=connection), \
             patch.object(device,'pending_record',return_value={'phase':'activation_prepared'}), \
             patch.object(device,'validate_game',new=AsyncMock(side_effect=core.SetupError('synthetic mismatch'))) as validate:
            with self.assertRaises(core.SetupError):asyncio.run(device.recover_activation(context,'A',core.GAME_PREFIX))
        validate.assert_awaited_once_with(client,core.GAME_PREFIX,context.manifest)
        service.create.assert_not_called()

    def test_install_account_baseline_is_bound_to_selected_device_and_app(self):
        import device
        client=Mock();connection=Mock()
        connection.__aenter__=AsyncMock(return_value=client);connection.__aexit__=AsyncMock(return_value=None)
        service=Mock();app=baseline.FakeAfc()
        app.files['/Documents/smc_login.json']=b'changed'
        container=Mock();container.__aenter__=AsyncMock(return_value=app);container.__aexit__=AsyncMock(return_value=None)
        service.create=AsyncMock(return_value=container)
        module=Mock(HouseArrestService=service)
        row={'present':True,'device':'A','bundle':core.GAME_PREFIX+'.OTHER','sha256':hashlib.sha256(b'original').hexdigest()}
        with tempfile.TemporaryDirectory() as folder:
            journal=Path(folder)/'journal.json';context=Mock();context.journal=journal
            with patch.dict('sys.modules',{'pymobiledevice3.services.house_arrest':module}), \
                 patch.object(device,'connect',return_value=connection), \
                 patch.object(device,'validate_game',new=AsyncMock()):
                journal.write_text(json.dumps({'preinstall_account_backup':row}))
                asyncio.run(device.verify_install(context,'A',core.GAME_PREFIX))
                service.create.assert_not_awaited()
                with self.assertRaisesRegex(core.SetupError,'备份记录'):
                    asyncio.run(device.verify_install(context,'A',core.GAME_PREFIX,require_backup=True))
                service.create.assert_not_awaited()
                # Same-target legacy evidence is still migrated and must detect account changes.
                journal.write_text(json.dumps({'preinstall_account_backup':{**row,'bundle':core.GAME_PREFIX}}))
                with self.assertRaisesRegex(core.SetupError,'账号文件与安装前不同'):
                    asyncio.run(device.verify_install(context,'A',core.GAME_PREFIX))
                service.create.assert_awaited_once_with(client,core.GAME_PREFIX,documents_only=True)

    def test_external_resource_completion_does_not_offer_sidestore(self):
        guide=self.renewal_guide();guide.session.external_signing=True;guide.small=Mock();guide.renew_start=Mock()
        guide.resources();done=guide.run.call_args.args[2];done(None)
        self.assertEqual(guide.screen.call_args.args[4],guide.external_finish)
        guide.external_finish()
        self.assertEqual(guide.screen.call_args.args[0],'external_finish')
        guide.renew_start.assert_not_called()

    def test_cooldown_is_explicit_and_503_remains_undetermined(self):
        self.assertEqual(identify_error('Apple 账号临时锁定，冷却期未结束'),'apple_locked')
        self.assertEqual(identify_error('Apple account temporarily locked; HTTP 503'),'apple_locked')
        self.assertEqual(identify_error('HTTP 503'),'server_503')
        self.assertEqual(identify_error('扩展资源包一直显示下载失败'),'external_resources')
        self.assertEqual(identify_error('全能签安装成功'),'external_resources')
        self.assertIn('不保证明天', ''.join(TOPICS['apple_locked'].steps))
        self.assertIn('503 本身不能证明账号被锁',''.join(TOPICS['apple_503'].steps))

    def test_changing_device_drops_all_write_gates(self):
        session=Session('a',True,'A','com.netease.g93na.TEAM','com.SideStore.SideStore.TEAM',
                        True,True,True,True,True,True,True)
        session.select('B','com.netease.g93na.TEAM')
        with self.assertRaises(core.SetupError):session.need_resource_write()
        with self.assertRaises(core.SetupError):session.need_store_write()
        self.assertFalse(session.resources_completed or session.store_ipa_completed or
                         session.takeover_verified or session.unplug_refresh_confirmed)

    def test_changing_directory_drops_cached_validation(self):
        session=Session('a',True,'A','com.netease.g93na.TEAM',installation_verified=True,game_closed_confirmed=True)
        session.change_directory('b')
        with self.assertRaises(core.SetupError):session.need_resource_write()

    def test_user_game_closed_confirmation_cannot_replace_install_verification(self):
        session=Session('a',True,'A','com.netease.g93na.TEAM',game_closed_confirmed=True)
        with self.assertRaises(core.SetupError):session.need_resource_write()

    def test_store_copy_needs_verified_game_and_self_refresh(self):
        session=Session('a',True,'A','com.netease.g93na.TEAM','com.SideStore.SideStore.TEAM')
        with self.assertRaises(core.SetupError):session.need_store_write()
        session.installation_verified=True
        with self.assertRaises(core.SetupError):session.need_store_write()
        session.store_self_refresh_confirmed=True;session.need_store_write()

    def renewal_guide(self):
        guide=guided.Guide.__new__(guided.Guide)
        guide.screen=Mock();guide.status=Mock();guide.run=Mock();guide.root=Mock()
        guide.session=Session('a',True,'A','com.netease.g93na.TEAM','com.SideStore.SideStore.TEAM',
                              installation_verified=True,store_self_refresh_confirmed=True)
        return guide

    def test_unplugged_check_requires_copy_and_verified_takeover(self):
        guide=self.renewal_guide()
        with self.assertRaisesRegex(core.SetupError,'IPA'):
            guide.verify_migration()
        with self.assertRaisesRegex(core.SetupError,'IPA'):
            guide.check_unplugged()
        guide.session.store_ipa_completed=True
        with self.assertRaisesRegex(core.SetupError,'应用标识'):
            guide.check_unplugged()
        guide.run.assert_not_called();guide.screen.assert_not_called()

    def test_only_user_confirmation_with_usb_absent_reaches_manual_finish(self):
        guide=self.renewal_guide()
        guide.session.store_ipa_completed=guide.session.takeover_verified=True
        with patch.object(guided.messagebox,'askyesno',return_value=False) as ask, \
             patch.object(guided.webbrowser,'open') as browser:
            with self.assertRaisesRegex(core.SetupError,'拔线'):
                guide.finish()
            guide.check_unplugged()
            usb_result=guide.run.call_args.args[2]
            with self.assertRaisesRegex(core.SetupError,'USB'):
                usb_result(['A'])
            self.assertFalse(guide.session.unplug_refresh_confirmed)
            guide.screen.assert_not_called()
            ask.assert_not_called()
            usb_result(['B'])
            ask.assert_called_once()
            browser.assert_not_called()
        self.assertTrue(guide.session.unplug_refresh_confirmed)
        stage,_,text,_,_=guide.screen.call_args.args
        self.assertEqual(stage,'finish')
        for instruction in ('到期前','7 天','Wi-Fi','LocalDevVPN','Connect','My Apps','Refresh All','明确成功'):
            self.assertIn(instruction,text)
        self.assertNotIn('充电',text)

    def test_support_choice_opens_creator_page(self):
        guide=self.renewal_guide()
        guide.session.store_ipa_completed=guide.session.takeover_verified=True
        guide.session.unplug_refresh_confirmed=True
        with patch.object(guided.messagebox,'askyesno',return_value=True) as ask, \
             patch.object(guided.webbrowser,'open') as browser:
            guide.finish()
        browser.assert_called_once_with(guided.CREATOR_PAGE)
        self.assertEqual(ask.call_args.kwargs['default'],guided.messagebox.NO)
        for text in ('卟啉君制作','充电','自愿','免费',guided.CREATOR_PAGE):
            self.assertIn(text,ask.call_args.args[1])

    def test_apple_503_uses_specific_article_only_for_apple_host(self):
        prefix='HTTP status server error (503 Service Temporarily Unavailable) for url '
        self.assertEqual(identify_error(prefix+'(https://gsa.apple.com/grandslam/GsService2)'),'apple_503')
        self.assertEqual(identify_error(prefix+'(https://gsa.apple.com.example.net/)'),'server_503')
        self.assertEqual(identify_error(prefix+'(https://gsa.apple.com@example.net/)'),'server_503')
        other='HTTP 503 for url (https://example.net/status); retry documentation '
        self.assertEqual(identify_error(other+'https://gsa.apple.com/grandslam/GsService2'),'server_503')
        self.assertEqual(identify_error('HTTP 503; docs for url https://gsa.apple.com/'),'server_503')
        self.assertEqual(identify_error('503'),'server_503')
        self.assertIsNone(identify_error('HTTP status server error (401 Unauthorized)'))

    def test_side_store_and_windows_errors_are_distinct(self):
        for text,key in (('错误 112','disk_pc'),('SideStore.OperationError 1004','store_account'),
                         ('1006','pair'),('SideStore.OperationError 1412','store_account'),
                         ('SideStore.OperationError 1414','vpn')):
            with self.subTest(text=text):
                self.assertEqual(identify_error(text),key)
        self.assertIsNone(identify_error('设备磁盘空间不足'))
        self.assertIsNone(identify_error('参考号 1004'))
        self.assertIsNone(identify_error('x'*1200+' HTTP 503'))

    def test_search_clears_pasted_error_after_matching(self):
        view=DiagnosticsWindow.__new__(DiagnosticsWindow)
        view.entry=Mock();view.entry.get.return_value='SideStore.OperationError 1414'
        view.hint=Mock();view.choose=Mock()
        view.search()
        view.entry.delete.assert_called_once_with(0,'end')
        view.choose.assert_called_once_with('vpn')

    def test_diagnosis_opens_at_current_stage_or_specific_error(self):
        guide=self.renewal_guide()
        guide.stage='store_import';guide.last_error=None;guide.diagnostics_view=None
        with patch.object(guided,'DiagnosticsWindow') as view:
            guide.open_diagnostics()
            view.assert_called_once_with(guide.root,'store_import')
            guide.last_error={'kind':'SetupError','stage':'sign','topic':'apple_503'}
            guide.open_diagnostics()
            view.return_value.choose.assert_called_once_with('apple_503')
        self.assertEqual(topic_for_stage('sign','NotPairedError'),'usb')
        self.assertEqual(topic_for_stage('unplug'),'renew')
        self.assertIn('gsa.apple.com',TOPICS['apple_503'].symptom)

    def test_renewal_offers_pc_first_without_device_or_launch(self):
        guide=self.renewal_guide();guide.small=Mock();guide.start=Mock()
        guide.renew_options()
        guide.start.assert_not_called()
        self.assertEqual(guide.screen.call_args.args[3],'电脑续签')
        guide.screen.call_args.args[4]()
        guide.start.assert_called_once_with(pc_renew=True)
        guide.small.call_args_list[0].args[1]()
        guide.start.assert_called_with(True)
        self.assertIn('已从苹果商店下架',guide.screen.call_args.args[2])
        guide.run.assert_not_called()

    def test_renewal_routes_must_not_mix(self):
        for mode in ({'external':True,'pc_renew':True},{'renew_only':True,'external':True},
                     {'renew_only':True,'pc_renew':True}):
            guide=self.renewal_guide()
            with self.assertRaises(core.SetupError):guide.start(**mode)
            guide.run.assert_not_called()

    def test_pc_renew_needs_existing_target_and_backup(self):
        guide=self.renewal_guide();guide.choice_games=[];guide.pc_renew=True
        guide.renew_only=False;guide.open_loader=Mock()
        with self.assertRaisesRegex(core.SetupError,'原游戏'):guide.confirm_device()
        guide.run.assert_not_called()
        guide.open_sign_game()
        ctx=Mock();ctx.manifest={'compatible':{}}
        with patch.object(guided.device,'backup_before_install',new=AsyncMock(return_value={'present':False})),\
             patch.object(core,'verified_tool') as tools:
            with self.assertRaisesRegex(core.SetupError,'原账号文件'):guide.run.call_args.args[1](ctx)
            tools.assert_not_called()
        guide.open_loader.assert_not_called()

    def test_pc_renew_verifies_without_automatic_resource_write(self):
        guide=self.renewal_guide();guide.pc_renew=True;guide.init_screen=Mock();guide.small=Mock()
        guide.verify_game()
        guide.run.call_args.args[2](guide.session.game)
        self.assertEqual(guide.screen.call_args.args[0],'pc_verified')
        self.assertIn('不能检查',guide.screen.call_args.args[2])
        guide.init_screen.assert_not_called()
        guide.small.call_args.args[1]()
        guide.init_screen.assert_called_once_with()

    def test_phone_option_must_have_installed_vpn_before_store_steps(self):
        for flag in (False,0,None,1,'true'):
            guide=self.renewal_guide();guide.pair_screen=Mock();guide.store_install_screen=Mock()
            snapshot={'apps':[]}
            if flag is not None:snapshot['local_vpn_installed']=flag
            with self.assertRaisesRegex(core.SetupError,'电脑续签'):guide.store_status(snapshot)
            guide.pair_screen.assert_not_called()
            guide.store_install_screen.assert_not_called()
            guide.renew_only=True;guide.choice_games=[];guide.snapshot=snapshot
            with self.assertRaisesRegex(core.SetupError,'电脑续签'):guide.confirm_device()
            guide.run.assert_not_called()
        guide.store_status({'local_vpn_installed':True,'apps':[]})
        guide.store_install_screen.assert_called_once_with()

    def test_samedevice_repair_rejects_another_sidestore_bundle(self):
        guide=self.renewal_guide();guide.pair_screen=Mock()
        snapshot={'local_vpn_installed':True,'apps':[{'CFBundleIdentifier':'com.SideStore.SideStore.OTHER'}]}
        with self.assertRaisesRegex(core.SetupError,'原应用标识'):
            guide.store_status(snapshot,guide.session.store)
        guide.pair_screen.assert_not_called()
        self.assertEqual(guide.session.store,'com.SideStore.SideStore.TEAM')
        guide.session.takeover_verified=guide.session.unplug_refresh_confirmed=True
        snapshot['apps'][0]['CFBundleIdentifier']=guide.session.store
        guide.store_status(snapshot,guide.session.store)
        guide.pair_screen.assert_called_once_with()
        self.assertFalse(guide.session.takeover_verified or guide.session.unplug_refresh_confirmed)

    def test_sidestore_help_covers_cache_side_effect_and_repair_conditions(self):
        guide=self.renewal_guide()
        with patch.object(guided.messagebox,'showinfo') as show:
            guide.store_install_help()
        _,text=show.call_args.args
        for condition in ('Storage Explorer 查看占用','Clear Data Cache… 会清除临时文件以及已卸载应用的备份',
                          '保留现有游戏和配对文件',
                          'RemotePairing-Only.mobiledevicepairing','LocalDevVPN','2.4.1','同一 Apple 账户','效果因设备而异'):
            self.assertIn(condition,text)

    def test_pairing_instructions_distinguish_file_check_from_actual_refresh(self):
        guide=self.renewal_guide();guide.small=Mock()
        guide.pair_screen()
        _,_,text,_,_=guide.screen.call_args.args
        self.assertLess(text.index('选中与向导相同的 iPhone 或 iPad'),text.index('放置 / Place'))
        for condition in ('已连接设备的 SideStore 容器','检查格式并核对回读','实际刷新成功才能确认'):
            self.assertIn(condition,text)

    def test_loader_temp_retry_reuses_current_process_and_copies_same_ipa(self):
        guide=self.renewal_guide();guide.clipboard=Mock();guide.context=Mock()
        guide.loader_temp_parent=guide.loader_temp_process=None
        ipa=Mock();ipa.stat.return_value.st_size=11
        with patch.object(guided.messagebox,'askokcancel',return_value=True), \
             patch.object(guided.filedialog,'askdirectory',return_value='roomy'), \
             patch.object(platform_tools,'launch_loader') as launch:
            launch.return_value.poll.return_value=None
            guide.choose_loader_temp(ipa)
            guide.open_loader(ipa)
            with self.assertRaisesRegex(core.SetupError,'完全退出'):
                guide.choose_loader_temp(ipa)
        launch.assert_called_once_with(guide.context.return_value,'roomy',ipa_bytes=11)
        guide.clipboard.assert_called_once_with(ipa)

    def test_loader_retry_stays_available_if_initial_launch_fails(self):
        guide=self.renewal_guide();guide.clipboard=Mock();guide.small=Mock()
        guide.open_loader=Mock(side_effect=OSError('synthetic failure'))
        ipa=Path('same.ipa')
        guide.open_sign_game()
        ready=guide.run.call_args.args[2]
        with self.assertRaises(OSError):
            ready(ipa)
        self.assertEqual(guide.screen.call_args.args[0],'sign')
        for call in guide.small.call_args_list:
            if call.args[0]=='空间不足 / 错误 112':
                with patch.object(guide,'choose_loader_temp') as temp_retry:
                    call.args[1]()
                temp_retry.assert_called_once_with(ipa)
                break
        else:
            self.fail('The disk space retry is missing')

    def test_original_and_lookalike_apps_never_chosen(self):
        rows=[self.valid(),{**self.valid(),'CFBundleIdentifier':'com.netease.g93na'},
              {**self.valid(),'CFBundleIdentifier':'com.netease.g93naFake.TEAM'}]
        self.assertEqual(game_choices({'apps':rows}),[rows[0]])

    def test_unique_new_game_is_selected_without_user_typing_bundle(self):
        a=self.valid();b={**a,'CFBundleIdentifier':'com.netease.g93na.NEW'}
        selected=choose_installed_game({'apps':[a,b]},{a['CFBundleIdentifier']},'',{'app_version':'v','app_build':'b'})
        self.assertEqual(selected,b['CFBundleIdentifier'])

    def test_multiple_or_wrong_version_games_stop(self):
        a=self.valid();b={**a,'CFBundleIdentifier':'com.netease.g93na.NEW'}
        with self.assertRaises(core.SetupError):choose_installed_game({'apps':[a,b]},set(),'',{'app_version':'v','app_build':'b'})
        with self.assertRaises(core.SetupError):choose_installed_game({'apps':[a]},set(),'',{'app_version':'WRONG','app_build':'b'})

    def test_existing_target_is_never_switched_to_another_new_app(self):
        a=self.valid();b={**a,'CFBundleIdentifier':'com.netease.g93na.NEW'}
        with self.assertRaises(core.SetupError):choose_installed_game({'apps':[b]},set(),a['CFBundleIdentifier'],{'app_version':'v','app_build':'b'})

    def test_known_installers_require_manifest_hash_before_launch(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);(root/'platform-installers').mkdir();target=root/'platform-installers/setup.exe';target.write_bytes(b'CHANGED')
            (root/'platform-files.json').write_text(json.dumps([{'key':'apple','name':'setup.exe','bytes':7,'sha256':'0'*64}]))
            context=core.Context(root,manifest={})
            with patch.object(core,'package_root',return_value=root),patch.object(core,'resource_root',return_value=root), \
                 patch.object(platform_tools.subprocess,'Popen',side_effect=AssertionError('must not execute')):
                with self.assertRaises(core.SetupError):platform_tools.launch_component(context,'apple')
                with self.assertRaises(core.SetupError):platform_tools.launch_component(context,'arbitrary-command')

    def test_component_detection_does_not_install_anything(self):
        with patch.object(platform_tools,'registry_value',return_value='1.0'), \
             patch.object(platform_tools.subprocess,'Popen',side_effect=AssertionError('no installs in detection')):
            result=platform_tools.inspect()
        self.assertTrue(result['webview_present'] and result['apple_driver_present'])

    def test_friendly_network_errors_distinguish_local_and_online_stages(self):
        self.assertIn('本地校验',explain_error('ConnectTimeout','files')['action'])
        self.assertIn('Apple',explain_error('ConnectTimeout','sign_game')['action'])
        self.assertNotIn('忽略',explain_error('SSLError','sign_game')['action'])
        self.assertIn('备份',explain_error('Cancelled','resources')['action'])

    def test_empty_and_incomplete_login_never_make_a_backup(self):
        import device
        for mode in ('empty','negative','oversize','short','overflow','changed','missing_bytes'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as folder:
                root=Path(folder);app=baseline.FakeAfc()
                key='/Documents/smc_login.json';app.files[key]=b'1234'
                if mode=='empty':app.files[key]=b''
                if mode in ('negative','oversize'):
                    app.stat=AsyncMock(return_value={'st_ifmt':'S_IFREG','st_size':-1 if mode=='negative' else 1048577})
                if mode=='short':app.fread=AsyncMock(side_effect=[b'12',b''])
                if mode=='overflow':app.fread=AsyncMock(return_value=b'12345')
                if mode=='missing_bytes':app.fread=AsyncMock(return_value=None)
                if mode=='changed':
                    app.stat=AsyncMock(side_effect=[{'st_ifmt':'S_IFREG','st_size':size} for size in (4,5)])
                ctx=core.Context(root,manifest={})
                with self.assertRaises(core.SetupError):
                    asyncio.run(device.backup_account(ctx,'A',core.GAME_PREFIX+'.TEAM',app,'preinstall_account_backup'))
                self.assertFalse(app.handles)
                self.assertFalse((root/'private-backups').exists())
                self.assertFalse(ctx.journal.exists())

    def test_complete_login_can_arrive_in_multiple_bounded_blocks(self):
        import device
        app=baseline.FakeAfc();app.files['/Documents/smc_login.json']=b'abcdef'
        app.fread=AsyncMock(side_effect=[b'ab',b'c',b'def'])
        app.get_file_contents=AsyncMock(side_effect=AssertionError)
        self.assertEqual(asyncio.run(device.read_login_file(Mock(),app)),b'abcdef')
        self.assertEqual([args.args[1] for args in app.fread.await_args_list],[6,4,3])
        self.assertFalse(app.handles)
        app.get_file_contents.assert_not_awaited()

    def test_backup_can_be_routed_outside_shareable_payload(self):
        import asyncio
        import device
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);payload=root/'payload';payload.mkdir();private=root/'private'
            context=core.Context(payload,manifest={});context.backup_directory=private
            app=baseline.FakeAfc()
            row=asyncio.run(device.backup_account(context,'A','com.netease.g93na.TEAM',app,'preinstall_account_backup'))
            self.assertTrue(Path(row['path']).is_relative_to(private))
            self.assertFalse((payload/'private-backups').exists())

    def test_loader_launch_shows_login_tip_and_avoids_duplicate_window(self):
        guide=self.renewal_guide();guide.context=Mock();guide.clipboard=Mock();guide.small=Mock()
        guide.log=None;guide.notice=None;guide.notice_var=None
        guide.loader_temp_parent=None;guide.loader_temp_process=None
        guide.loader_process=Mock();guide.loader_process.poll.return_value=None
        guide.show_notice=Mock()
        guide.open_loader(Path('game.ipa'))
        notice=guide.show_notice.call_args.args[0]
        self.assertIn(core.current_loader_version(),notice)
        # the tip keeps the concrete error and classifies the four causes instead of
        # unconditionally blaming an outdated iLoader
        for word in ('Apple ID','登录报错','错误码'):
            self.assertIn(word,notice)
        self.assertIn(core.LOGIN_HINT_SHORT, notice)
        with patch.object(platform_tools,'launch_loader') as launch:
            guide.loader_process.poll.return_value=0
            proc=Mock();launch.return_value=proc
            guide.open_loader(Path('game.ipa'))
        launch.assert_called_once_with(guide.context.return_value)
        self.assertIs(guide.loader_process,proc)

    def test_switching_install_mode_clears_previous_verification(self):
        session=Session('a',True,'A',core.GAME_PREFIX+'.TEAM',installation_verified=True,
                        game_closed_confirmed=True,resources_completed=True)
        session.set_external(True)
        self.assertTrue(session.external_signing)
        self.assertEqual((session.game,session.store),('',''))
        self.assertFalse(session.installation_verified or session.game_closed_confirmed or session.resources_completed)
        session.set_external(False)
        self.assertFalse(session.external_signing)

    def test_multi_device_needs_explicit_choice(self):
        guide=self.renewal_guide();guide.device_box=Mock();guide.device_box.current.return_value=-1
        guide.read_device=Mock()
        with self.assertRaises(core.SetupError):guide.use_selected_device(['A','B'])
        guide.read_device.assert_not_called()
        guide.device_box.current.return_value=1
        guide.use_selected_device(['A','B'])
        guide.read_device.assert_called_once_with('B')


def run():
    from review_regressions import ReviewRegressions
    from update_tests import UpdateTests, UpdateChannelTests
    suite=unittest.TestSuite([unittest.defaultTestLoader.loadTestsFromTestCase(baseline.OfflineTests),
                             unittest.defaultTestLoader.loadTestsFromTestCase(GuideTests),
                             unittest.defaultTestLoader.loadTestsFromTestCase(UpdateTests),
                             unittest.defaultTestLoader.loadTestsFromTestCase(UpdateChannelTests),
                             unittest.defaultTestLoader.loadTestsFromTestCase(ReviewRegressions)])
    output=io.StringIO();result=unittest.TextTestRunner(stream=output,verbosity=2).run(suite)
    if not result.wasSuccessful():raise RuntimeError(output.getvalue())
    return {'passed':result.testsRun,'failures':0,'network_operations':0,'actual_device_operations':0,'official_installer_executions':0}


if __name__=='__main__':print(json.dumps(run()))
