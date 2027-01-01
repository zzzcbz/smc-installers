"""Foreground Chinese step-by-step installer. No credential collection or hidden installs.

Original work: 卟啉君. Revision for iLoader 2.4.9 and UI/flow fixes: 王八、寒枭.
"""
import argparse
import asyncio
import hashlib
import json
import math
import os
from pathlib import Path
import queue
import re
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk, messagebox, filedialog
import webbrowser
import core
import device
import onboarding
import platform_tools
from workflow import Session, game_choices, choose_installed_game
from friendly_errors import explain_error
from diagnostics import DiagnosticsWindow, identify_error, topic_for_stage

VPN_PROJECT='https://github.com/jkcoxson/LocalDevVPN'
VPN_MISSING=('没有检测到本地连接工具「猫咪」（LocalDevVPN）。它已从苹果商店下架。\n'
             '请返回首页，点「只配置续签」→「电脑续签」。曾下载过的玩家可先到苹果商店的已购项目里尝试恢复。')
CREATOR_PAGE='https://space.bilibili.com/226055035'
CREATOR_SUPPORT=(
    f'原创 卟啉君制作 · 本修订版由 王八、寒枭 修改（更新 iLoader 至 {core.current_loader_version()}、优化界面并修正步骤问题）\n'
    'B 站个人空间：' + CREATOR_PAGE + '\n\n'
    '如果教程帮到了你，欢迎点赞、投币、关注。主页如有「充电」入口，也可以自愿打赏支持原创作者。\n'
    '安装器和教程免费使用。现在打开个人空间吗？'
)
SAVE_BRIDGE_NAME='SMC-Save-Bridge-offline.html'
SAVE_BRIDGE_TITLE='SMC 存档中转站'


def save_bridge_page():
    """Locate the bundled offline SMC 存档中转站 page (plain HTML, runs in the user browser)."""
    here=Path(__file__).resolve().parent
    for candidate in (core.package_root()/'docs'/SAVE_BRIDGE_NAME,
                      core.resource_root()/'docs'/SAVE_BRIDGE_NAME,
                      here.parent/'docs'/SAVE_BRIDGE_NAME):
        try:
            if candidate.is_file():
                return candidate
        except OSError:
            continue
    return None

MANUAL_RENEWAL=(
    '以后在签名到期前手动续签，免费 Apple 账户的签名通常为 7 天。\n'
    '① 连上无线网络（Wi-Fi），打开本地连接工具 LocalDevVPN，点「连接（Connect）」。\n'
    '② 打开续签工具 SideStore →「我的应用（My Apps）」，点游戏右侧的天数或「全部刷新（Refresh All）」，等刷新明确成功。'
)

ILOADER_LOGIN_TIP=(
    core.LOGIN_HINT_SHORT
    + '\n也可以单独下载官方新版 iloader 使用（不要直接覆盖本包 tools 里的文件，否则摘要校验不通过）。'
)

STORE_INSTALL_HELP=(
    '配对或连接异常：导入本机的 RemotePairing-Only.mobiledevicepairing，设为 Preferred，'
    '彻底关闭再打开 SideStore。保持 Wi-Fi，确认 LocalDevVPN 已连接。\n\n'
    '大 IPA 导入闪退或空间不足：先看设置 → 通用 → iPhone／iPad 储存空间。'
    'SideStore 导入时需要额外空间；剩余储存空间也不能说明运行内存够用。\n'
    '在 SideStore → Settings → TECHY THINGS → Storage Explorer 查看占用，保留现有游戏和配对文件。\n'
    'Clear Data Cache… 会清除临时文件以及已卸载应用的备份。\n\n'
    '仍然闪退时，备份后可尝试用随包的 iLoader '+core.current_loader_version()+'、同一 Apple 账户覆盖安装随包的 SideStore，'
    '保持原有应用标识，再检查配对和刷新并重试同一个游戏 IPA。'
    '旧版 iLoader 2.4.1 曾在一台 iPhone 上解决过大包闪退，效果因设备而异。'
)

# ---- Mecha HUD palette (dark steel + signal orange + HUD cyan) ----
BG='#0b1119'
INK='#e9f2fb'
BODY='#a9bdd0'
MUTED='#7e95ab'
CARD='#121c29'
BORDER='#24384c'
NAVY='#0c1420'
NAVY_SOFT='#162435'
NAVY_LINE='#2a4056'
ORANGE='#ff7a1a'
ORANGE_HOT='#ff9a45'
GOLD='#ffd166'
CYAN='#35d7f2'
GREEN='#4de0a0'
AMBER_BG='#2c2210'
AMBER_FG='#ffd27a'
AMBER_LINE='#8a5f1c'
RED_SOFT='#331820'
RED_INK='#ff9aa4'
TEAL='#ff7a1a'
TEAL_DARK='#e0640c'
TEAL_SOFT='#2a1b0f'
HOME_BG='#0b1119'
HOME_PANEL='#111b28'
HOME_PANEL2='#162334'
HOME_LINE='#27465e'
HOME_TEXT='#8fa9c0'
HOME_INDIGO='#4a3fd6'
HOME_TEAL='#0e8f8a'
HOME_BRONZE='#b0721f'
LATIN='Bahnschrift SemiBold'

# ---- Page-transition backgrounds (default: mecha) ----
THEMES={
    'mecha':{
        'name':'机甲 · 赤鸦（默认）','desc':'深钢底色 · 信号橙 · HUD 青',
        'bg':'#070c13','panelA':'#0d1826','panelB':'#112133','grid':'#1b3348',
        'accent':'#ff7a1a','accent2':'#35d7f2','white':'#ffffff','sub':'#9cc3d8','dim':'#223c52',
    },
    'azure':{
        'name':'机甲 · 苍蓝','desc':'冷色装甲 · 电光蓝 · 冰青',
        'bg':'#040b14','panelA':'#081a2c','panelB':'#0c2439','grid':'#143a56',
        'accent':'#3aa8ff','accent2':'#7ef0ff','white':'#ffffff','sub':'#9bc9e6','dim':'#1c4666',
    },
    'crimson':{
        'name':'机甲 · 熔金','desc':'暗红装甲 · 熔岩橙 · 鎏金',
        'bg':'#10070a','panelA':'#1d0c13','panelB':'#28121b','grid':'#43202c',
        'accent':'#ff523d','accent2':'#ffd166','white':'#ffffff','sub':'#e0b0aa','dim':'#4a2530',
    },
    'custom':{
        'name':'自定义图片','desc':'选择本机 PNG / JPG 作为切换背景',
        'bg':'#070c13','panelA':'#0d1826','panelB':'#112133','grid':'#1b3348',
        'accent':'#ff7a1a','accent2':'#35d7f2','white':'#ffffff','sub':'#9cc3d8','dim':'#223c52',
    },
}
THEME_ORDER=('mecha','azure','crimson','custom')

INSTALL_STEPS=('1 检查组件','2 连接设备','3 安装游戏','4 首次打开','5 导入资源','6 完成')
RENEW_STEPS=('1 安装 SideStore','2 配对文件','3 连接猫咪','4 刷新生效','5 接管游戏','6 拔线测试')
STAGE_STEPS={
    'components':(INSTALL_STEPS,0),'connect':(INSTALL_STEPS,1),'choose':(INSTALL_STEPS,2),
    'sign':(INSTALL_STEPS,2),'init':(INSTALL_STEPS,3),'resources':(INSTALL_STEPS,4),
    'game_ready':(INSTALL_STEPS,5),
    'store_install':(RENEW_STEPS,0),'store_pair':(RENEW_STEPS,1),'vpn':(RENEW_STEPS,2),
    'store_login':(RENEW_STEPS,3),'store_import':(RENEW_STEPS,4),'unplug':(RENEW_STEPS,5),
    'finish':(RENEW_STEPS,5),'pc_verified':(RENEW_STEPS,5),
}


def window_style(root):
    style=ttk.Style(root)
    style.theme_use('clam')
    root.configure(bg=BG)
    base=('Microsoft YaHei UI',10)
    root.option_add('*Font',base)
    style.configure('.',background=BG,foreground=INK,font=base,bordercolor=BORDER,
                    lightcolor=CARD,darkcolor=CARD,troughcolor='#132132')
    style.configure('TFrame',background=BG)
    style.configure('TLabel',background=BG,foreground=INK)
    # -- light widgets kept for the light Guide / Diagnostics windows --
    style.configure('TButton',padding=(11,6),background='#ffffff',foreground='#16324a',
                    bordercolor='#d5e2eb',lightcolor='#ffffff',darkcolor='#ffffff',
                    focuscolor='#a9d0cc',relief='flat')
    style.map('TButton',
              background=[('disabled','#eef2f5'),('pressed','#d6e8e6'),('active','#e7f1f3')],
              foreground=[('disabled','#8a9aa8')],
              bordercolor=[('active','#9cc9c5')])
    style.configure('TScrollbar',background='#cfdde8',troughcolor='#e9f0f5',bordercolor='#e9f0f5',
                    lightcolor='#e9f0f5',darkcolor='#e9f0f5',arrowcolor='#4a657a')
    style.configure('TEntry',fieldbackground='#ffffff',foreground='#16324a',bordercolor='#d5e2eb',
                    lightcolor='#ffffff',darkcolor='#ffffff',insertcolor='#16324a',padding=4)
    style.map('TEntry',fieldbackground=[('readonly','#ffffff')])
    style.configure('TCombobox',padding=6,fieldbackground='#ffffff',background='#ffffff',
                    foreground='#16324a',bordercolor='#d5e2eb',arrowcolor='#16324a',
                    lightcolor='#ffffff',darkcolor='#ffffff')
    style.map('TCombobox',fieldbackground=[('readonly','#ffffff')],foreground=[('readonly','#16324a')])
    style.configure('TPanedwindow',background='#edf3f7')
    style.configure('TSeparator',background=BORDER)
    # -- mecha HUD widgets used by the wizard --
    style.configure('Dark.TCombobox',padding=6,fieldbackground='#101c2a',background='#1a2c3f',
                    foreground='#e9f2fb',bordercolor='#2d5673',arrowcolor=CYAN,
                    lightcolor='#101c2a',darkcolor='#101c2a')
    style.map('Dark.TCombobox',fieldbackground=[('readonly','#101c2a')],foreground=[('readonly','#e9f2fb')],
              bordercolor=[('active',CYAN)])
    style.configure('Primary.TButton',background=ORANGE,foreground='#160f07',
                    font=('Microsoft YaHei UI',10,'bold'),padding=(18,9),
                    bordercolor=ORANGE_HOT,lightcolor=ORANGE,darkcolor=ORANGE,focuscolor=CYAN)
    style.map('Primary.TButton',
              background=[('disabled','#4a3a2c'),('pressed','#d9620c'),('active',ORANGE_HOT)],
              foreground=[('disabled','#9a8b7c'),('active','#120c05')],
              bordercolor=[('active','#ffd166')])
    style.configure('Soft.TButton',background='#122a3a',foreground='#7fe3f5',
                    bordercolor='#23506a',lightcolor='#122a3a',darkcolor='#122a3a',
                    padding=(10,6),font=('Microsoft YaHei UI',9))
    style.map('Soft.TButton',
              background=[('disabled','#111b26'),('pressed','#1b3d52'),('active','#1a3a4e')],
              foreground=[('disabled','#4f6274')],
              bordercolor=[('active',CYAN)])
    style.configure('Ghost.TButton',background='#101a27',foreground='#a9bfd3',
                    bordercolor='#243a50',lightcolor='#101a27',darkcolor='#101a27',
                    padding=(9,5),font=('Microsoft YaHei UI',9))
    style.map('Ghost.TButton',
              background=[('disabled','#0e151e'),('pressed','#1a2b3d'),('active','#182a3b')],
              foreground=[('disabled','#47596b')],bordercolor=[('active','#3a6a86')])
    style.configure('Stop.TButton',background='#331820',foreground='#ff9aa4',
                    bordercolor='#6a2a35',lightcolor='#331820',darkcolor='#331820',
                    padding=(10,5),font=('Microsoft YaHei UI',9))
    style.map('Stop.TButton',
              background=[('disabled','#15161c'),('pressed','#4a1f2a'),('active','#451d27')],
              foreground=[('disabled','#5f4a50')],bordercolor=[('active','#ff5566')])
    style.configure('Header.TButton',background='#152436',foreground='#bfe9f5',
                    bordercolor='#2b465c',lightcolor='#152436',darkcolor='#152436',
                    padding=(10,6),font=('Microsoft YaHei UI',9,'bold'),focuscolor=CYAN)
    style.map('Header.TButton',
              background=[('pressed','#1e3a52'),('active','#1c354c')],
              foreground=[('active','#ffffff')],
              bordercolor=[('active',CYAN)])
    style.configure('TProgressbar',background=CYAN,troughcolor='#142232',borderwidth=0,
                    lightcolor=CYAN,darkcolor=CYAN,bordercolor='#142232',thickness=6)
    style.configure('Diag.Treeview',background='#ffffff',fieldbackground='#ffffff',foreground='#16324a',
                    rowheight=30,font=('Microsoft YaHei UI',10),borderwidth=0)
    style.map('Diag.Treeview',background=[('selected','#0b7a73')],foreground=[('selected','white')])
    w,h=min(1040,root.winfo_screenwidth()-40),min(720,root.winfo_screenheight()-112)
    root.geometry(f'{w}x{h}+{max(0,(root.winfo_screenwidth()-w)//2)}+{max(0,(root.winfo_screenheight()-h)//2-12)}')
    root.minsize(min(w,900),min(h,610))


class Guide:
    def __init__(self,root,auto_probe=True,show_first_run=True,auto_update=True):
        self.root=root
        root.title(f'乌鸦服 · iPhone / iPad 安装向导 {core.VERSION} · 原创 {core.ORIGINAL_AUTHOR} · 修改 {core.MODIFIERS}')
        window_style(root)
        self.events=queue.Queue();self.busy=False;self.active=None;self.stage='intro';self.renew_only=False
        self.pc_renew=False
        self.session=Session(str(core.package_root()/'game-files'))
        self.snapshot=None;self.before=set();self.last_error=None;self.last_log=0
        self.diagnostics_view=None
        self.compact=core.compact_package()
        self.book=None
        self.loader_temp_parent=None
        self.loader_temp_process=None
        self.loader_process=None
        self.private=Path(os.environ.get('LOCALAPPDATA',str(Path.home())))/'CrowIOSInstaller'
        self.status=tk.StringVar(value='只想找账号？点「只查账号文件」即可，无需开始安装。')
        self.head=tk.StringVar();self.body=tk.StringVar()
        self.notice_var=tk.StringVar()
        self._build_header()
        outer=ttk.Frame(root,padding=(22,12,22,12));outer.pack(fill='both',expand=True)
        self.outer=outer
        self.head_label=ttk.Label(outer,textvariable=self.head,font=('Microsoft YaHei UI',17,'bold'),
                                  foreground=INK)
        self.head_label.pack(anchor='w',pady=(0,4))
        body=ttk.Label(outer,textvariable=self.body,wraplength=950,justify='left',
                       font=('Microsoft YaHei UI',11),foreground=BODY)
        body.pack(anchor='w',fill='x')
        body.bind('<Configure>',lambda e:body.configure(wraplength=max(240,e.width-12)))
        self.body_label=body
        self.notice=tk.Label(outer,textvariable=self.notice_var,bg=AMBER_BG,fg=AMBER_FG,
                             justify='left',anchor='w',padx=14,pady=9,
                             font=('Microsoft YaHei UI',10,'bold'),
                             wraplength=self._wrap_for(900,34),
                             highlightthickness=1,highlightbackground=AMBER_LINE)
        self.notice.bind('<Configure>',lambda e:self.notice.configure(wraplength=self._wrap_for(e.width,34)))
        self.extra=ttk.Frame(outer);self.extra.pack(fill='both',expand=True,pady=(8,6))
        self.footer=ttk.Frame(outer);self.footer.pack(side='bottom',fill='x',before=self.extra)
        self.actions=ttk.Frame(self.footer);self.actions.pack(fill='x',pady=2)
        self.main=ttk.Button(self.actions,text='开始',command=self.start,style='Primary.TButton');self.main.pack(side='left')
        self.secondary=ttk.Frame(self.actions);self.secondary.pack(side='left',padx=10)
        status=ttk.Label(self.footer,textvariable=self.status,wraplength=910,foreground=BODY,
                         font=('Microsoft YaHei UI',9))
        status.pack(anchor='w',fill='x',pady=(8,2))
        status.bind('<Configure>',lambda e:status.configure(wraplength=max(220,e.width-10)))
        self.status_label=status
        self.progress=ttk.Progressbar(self.footer,maximum=1);self.progress.pack(fill='x',pady=(4,6))
        self.log=tk.Text(self.footer,height=3,wrap='char',state='disabled',font=('Microsoft YaHei UI',9),
                         bg='#0d1622',fg='#8fb0c7',relief='flat',padx=10,pady=5,insertbackground='#8fb0c7',
                         highlightthickness=1,highlightbackground=BORDER,highlightcolor=CYAN)
        self.log.pack(fill='x')
        bottom=ttk.Frame(self.footer);bottom.pack(fill='x',pady=(8,0))
        ttk.Button(bottom,text='安装诊断',command=self.open_diagnostics,style='Ghost.TButton').pack(side='left',padx=(0,6))
        ttk.Button(bottom,text='随包说明',command=self.help,style='Ghost.TButton').pack(side='left')
        ttk.Button(bottom,text='使用说明',command=self.user_manual,style='Ghost.TButton').pack(side='left',padx=(6,0))
        ttk.Button(bottom,text='账号位置与备份',command=lambda:self.show_book('account'),style='Ghost.TButton').pack(side='left',padx=(6,0))
        ttk.Button(bottom,text='电脑账号备份',command=self.backups,style='Ghost.TButton').pack(side='left',padx=6)
        ttk.Button(bottom,text='复制求助信息',command=self.support_report,style='Ghost.TButton').pack(side='left')
        self.stop=ttk.Button(bottom,text='停止当前步骤',command=self.cancel,style='Stop.TButton');self.stop.pack(side='right')
        self.stop.state(['disabled'])
        self.home=ttk.Button(bottom,text='返回首页',command=self.home_screen,style='Ghost.TButton')
        root.protocol('WM_DELETE_WINDOW',self.close);root.after(100,self.drain)
        root.report_callback_exception=lambda kind,error,tb:self.error(kind.__name__,str(error) if isinstance(error,core.SetupError) else None,self.stage)
        self._fx_window=None;self._fx_canvas=None
        self._fx_ready=False
        self._in_screen=False
        self._transition_active=False
        self._trans_token=0
        self._trans_after=None
        self._trans_info=None
        self._bg_dialog=None
        self._account_dialog=None
        self._account_dialog_open=False
        self._auto_probe_enabled=bool(auto_probe)
        self._auto_update_enabled=bool(auto_update)
        self._update_dialog=None
        self._update_state=None
        self.device_state={'state':'probing'}
        self.device_window=None
        self.device_canvas=None
        self.device_check_canvas=None
        self.device_strip_canvas=None
        self._device_queue=queue.Queue()
        self._device_probe_running=False
        self._device_tick_after=None
        self._device_collect_after=None
        self._device_probe_deadline=0.0
        self._manifest_cache=None
        self.first_run_window=None
        self._show_first_run_enabled=bool(show_first_run)
        self._load_ui_settings()
        self._init_click_fx()
        self.intro()
        self.root.after(420,self._enable_transitions)
        if self._auto_probe_enabled:self._schedule_device_tick(450)
        if self._auto_update_enabled:self.root.after(2600,self._auto_check_updates)
        if self._show_first_run_enabled and not getattr(self,'intro_seen',False):
            self.root.after(480,self._maybe_show_first_run)

    def _build_header(self):
        header=tk.Frame(self.root,bg=NAVY,padx=22,pady=11);header.pack(fill='x')
        self.header=header
        left=tk.Frame(header,bg=NAVY);left.pack(side='left',anchor='w')
        tk.Label(left,text='▍乌鸦服 · iPhone / iPad 安装向导',bg=NAVY,fg='white',
                 font=('Microsoft YaHei UI',15,'bold')).pack(anchor='w')
        edition='小更新' if self.compact else '完整版'
        self.subtitle=tk.Label(left,
            text=f'{edition} {core.VERSION}   ·   iLoader {core.current_loader_version()}   ·   原创 {core.ORIGINAL_AUTHOR}   ·   修改 {core.MODIFIERS}',
            bg=NAVY,fg='#8fb7c9',font=('Microsoft YaHei UI',9))
        self.subtitle.pack(anchor='w',pady=(2,0))
        tools=tk.Frame(header,bg=NAVY);tools.pack(side='right',anchor='e')
        ttk.Button(tools,text='卟啉君 · B 站与充电',command=self.creator_support,style='Header.TButton').pack(side='right')
        ttk.Button(tools,text='全能签与账号指南',command=lambda:self.show_book('sign'),style='Header.TButton').pack(side='right',padx=(0,6))
        ttk.Button(tools,text='使用说明',command=self.user_manual,style='Header.TButton').pack(side='right',padx=(0,6))
        self.steps=tk.Frame(self.root,bg='#0f1a27',padx=22,pady=6)
        self.step_labels=[]

    def _stage_steps(self,stage):
        info=STAGE_STEPS.get(stage)
        if not info:
            if self.steps.winfo_manager():self.steps.pack_forget()
            return
        names,active=info
        if [label.cget('text') for label in self.step_labels]!=list(names):
            for label in self.step_labels:label.destroy()
            self.step_labels=[]
            for name in names:
                label=tk.Label(self.steps,text=name,font=('Microsoft YaHei UI',9),padx=12,pady=3)
                label.pack(side='left',padx=(0,6))
                self.step_labels.append(label)
        for index,label in enumerate(self.step_labels):
            if index==active:
                label.configure(bg=ORANGE,fg='#170f06',font=('Microsoft YaHei UI',9,'bold'))
            elif index<active:
                label.configure(bg='#14384a',fg='#7fe3f5',font=('Microsoft YaHei UI',9))
            else:
                label.configure(bg='#0f1a27',fg='#6f879d',font=('Microsoft YaHei UI',9))
        if not self.steps.winfo_manager():
            self.steps.pack(fill='x',before=self.outer)

    def _wrap_for(self, width_px, padding=24):
        """Convert a pixel width into Tk screen units so wraplength tracks tk scaling.

        winfo_width()/event.width are pixels; wraplength is in the Tk screen unit that
        scales with tk scaling. At scaling ≈ 1.33 a raw pixel wraplength is ~1/1.33 too
        wide, which is why the yellow notice used to overflow and get clipped at 900x610.
        """
        try:
            scale=float(self.root.tk.call('tk','scaling'))
        except Exception:
            scale=1.0
        if not scale or scale<=0:scale=1.0
        return max(160,int(width_px/scale)-padding)

    def show_notice(self,text):
        var=getattr(self,'notice_var',None);label=getattr(self,'notice',None)
        if var is not None:var.set(text)
        if label is not None:
            label.configure(wraplength=self._wrap_for(max(320,self.root.winfo_width()-80),34))
            if not label.winfo_manager():label.pack(fill='x',pady=(4,8),before=self.extra)

    def clear_notice(self):
        label=getattr(self,'notice',None)
        if label is not None and label.winfo_manager():label.pack_forget()

    def screen(self,stage,title,text,button,command):
        # Page changes are frozen while a step runs so a stray click cannot jump
        # mid-check; the first chosen route keeps control until it finishes.
        if getattr(self,'busy',False):return
        animate=(getattr(self,'_fx_ready',False) and not getattr(self,'_in_screen',False) and stage!=self.stage)
        token=self._begin_transition(stage,title) if animate else None
        self._in_screen=True
        try:
            self._build_screen(stage,title,text,button,command)
        except Exception:
            if token is not None:self._end_transition(token)
            raise
        finally:
            self._in_screen=False
        if token is not None:
            try:self._schedule_transition_reveal(token)
            except Exception:self._end_transition(token)

    def _build_screen(self,stage,title,text,button,command):
        self.stage=stage;self.head.set(title);self.body.set(text)
        self.clear_notice()
        if stage=='intro':
            for widget in (self.header,self.steps,self.head_label,self.body_label,self.actions):
                if widget.winfo_manager():widget.pack_forget()
        else:
            if not self.header.winfo_manager():self.header.pack(fill='x',before=self.outer)
            self._stage_steps(stage)
            if not self.head_label.winfo_manager():self.head_label.pack(anchor='w',pady=(0,4),before=self.extra)
            if not self.body_label.winfo_manager():self.body_label.pack(anchor='w',fill='x',before=self.extra)
            if not self.actions.winfo_manager():self.actions.pack(fill='x',pady=2,before=self.status_label)
        for child in self.extra.winfo_children():child.destroy()
        for child in self.secondary.winfo_children():child.destroy()
        self.main.configure(text=button,command=command,state='normal')
        self.progress['value']=0
        if stage=='intro':
            self.home.pack_forget()
        elif not self.home.winfo_manager():
            self.home.pack(side='right',padx=(6,0))
        self.last_error=None

    def home_screen(self):
        if getattr(self,'_transition_active',False):return
        if self.busy:
            self.status.set('本步仍在运行。可点「停止当前步骤」，等它结束后再返回首页。')
            return
        self.loader_temp_parent=None;self.loader_temp_process=None;self.loader_process=None
        self.clear_notice()
        self.session=Session(self.session.directory)
        self.before=set()
        self.snapshot=None
        self.renew_only=False
        self.pc_renew=False
        log=getattr(self,'log',None)
        if log is not None:
            log.configure(state='normal');log.delete('1.0','end');log.configure(state='disabled')
        self.last_error=None
        self.intro()

    def small(self,text,command):
        n=len(self.secondary.winfo_children())
        per_row=2 if self.stage=='sign' else 3
        ttk.Button(self.secondary,text=text,command=command,style='Soft.TButton').grid(
            row=n//per_row,column=n%per_row,padx=3,pady=3,sticky='ew')

    def show_account_backup(self, auto_scan=True):
        if getattr(self,'_transition_active',False) or getattr(self,'busy',False):return
        dialog=getattr(self,'_account_dialog',None)
        if dialog is not None and dialog.window.winfo_exists():
            dialog.window.lift();dialog.window.focus_force();return
        self._account_dialog=AccountSwitchDialog(self, auto_scan=auto_scan)

    def show_book(self,key):
        if getattr(self,'_transition_active',False):return
        if self.book and self.book.window.winfo_exists():
            self.book.show(key)
            self.book.window.lift()
            return
        self.book=onboarding.GuideBook(self.root,key,self.backups,
            lambda:not self.busy and self.stage!='connect')

    def emit(self,text,fraction=None):self.events.put(('progress',(text,fraction)))

    def context(self):
        context=core.Context(self.session.directory,self.emit)
        key=hashlib.sha256((self.session.serial+'|'+str(Path(self.session.directory).resolve())).encode()).hexdigest()[:24]
        context.journal=self.private/'sessions'/(key+'.json')
        context.backup_directory=self.private/'private-backups'
        return context

    def run(self,title,fn,done):
        if self.busy:return
        self.busy=True;self.main.state(['disabled'])
        stop=getattr(self,'stop',None)
        if stop is not None:stop.state(['!disabled'])
        cancel_request=threading.Event();self.operation_cancel=cancel_request
        for child in self.secondary.winfo_children():child.state(['disabled'])
        self.status.set(title+'，请稍等…')
        def work():
            try:
                context=self.context();context.cancel=cancel_request;self.active=context
                with core.exclusive_directory(context.directory):
                    context.check()
                    result=fn(context)
                    context.check()
                self.events.put(('done',(result,done,context)))
            except Exception as exc:
                if self.stage=='resources':self.session.game_closed_confirmed=False
                text=str(exc) if isinstance(exc,core.SetupError) else None
                self.events.put(('error',(type(exc).__name__,text,self.stage)))
        core.start_worker(work)

    def drain(self):
        while True:
            try:kind,value=self.events.get_nowait()
            except queue.Empty:break
            if kind=='progress':
                text,fraction=value;self.status.set(text)
                if fraction is not None:self.progress['value']=max(0,min(1,fraction))
                if time.monotonic()-self.last_log>3 or fraction==1:self.append(text)
            else:
                self.active=None
                self.busy=False;self.main.state(['!disabled'])
                stop=getattr(self,'stop',None)
                if stop is not None:stop.state(['disabled'])
                for child in self.secondary.winfo_children():child.state(['!disabled'])
                if kind=='done':
                    result,callback,context=value
                    if context.cancel.is_set():
                        self.error('Cancelled','已停止；不再启动下一步。当前备份和已写入的检查记录保留。',self.stage)
                        continue
                    try:callback(result)
                    except Exception as exc:self.error(type(exc).__name__,str(exc) if isinstance(exc,core.SetupError) else None,self.stage)
                else:self.error(*value)
        # workers run with GC off; reclaim cycles here on the Tk/main thread instead
        self._gc_ticks=getattr(self,'_gc_ticks',0)+1
        if self._gc_ticks%300==0:core.main_thread_collect()
        self.root.after(100,self.drain)

    def append(self,text):
        self.last_log=time.monotonic();self.log.configure(state='normal')
        self.log.insert('end',time.strftime('%H:%M:%S ')+text+'\n');self.log.see('end');self.log.configure(state='disabled')

    def error(self,kind,text,stage):
        category={'intro':'files','components':'drivers','connect':'device','choose':'device','sign':'sign_game',
                  'init':'device','resources':'resources','store_install':'sidestore','store_pair':'sidestore'}.get(stage,'renewal')
        row=explain_error(kind,category)
        detail=text or (row['detail']+'\n'+row['action'])
        self.last_error={'kind':kind,'stage':stage,'topic':identify_error(text or '') or topic_for_stage(stage,kind)}
        self.status.set('本步还没完成：'+detail)
        self.append('本步未完成 ['+kind+'] '+detail)
        messagebox.showerror(row['title'],detail+'\n\n可在向导底部打开「安装诊断」。解决后可重试当前步骤。',parent=self.root)

    def open_diagnostics(self):
        key=self.last_error['topic'] if self.last_error else topic_for_stage(self.stage)
        if self.diagnostics_view and self.diagnostics_view.window.winfo_exists():
            self.diagnostics_view.choose(key)
            self.diagnostics_view.window.lift()
            self.diagnostics_view.window.focus_set()
        else:
            self.diagnostics_view=DiagnosticsWindow(self.root,key)

    def _chamfer(self,x0,y0,x1,y1,cut):
        """Polygon with two cut corners: classic mecha panel outline."""
        cut=min(cut,max(2,(x1-x0)/4),(y1-y0)/4)
        return (x0+cut,y0,x1,y0,x1,y1-cut,x1-cut,y1,x0,y1,x0,y0+cut)

    def _home_bind(self):
        canvas=self.home_canvas
        for tag,action in self.home_actions.items():
            canvas.tag_bind(tag,'<Button-1>',lambda _e,fn=action:self._home_hit(fn))
            canvas.tag_bind(tag,'<Enter>',lambda _e,t=tag:self._home_hover(t,True))
            canvas.tag_bind(tag,'<Leave>',lambda _e,t=tag:self._home_hover(t,False))

    def _home_hit(self,action):
        if getattr(self,'_transition_active',False):return
        try:action()
        except core.SetupError as exc:self.error('SetupError',str(exc),self.stage)

    def _home_hover(self,tag,inside):
        canvas=getattr(self,'home_canvas',None);panel=getattr(self,'home_panels',{}).get(tag)
        if canvas is None or panel is None:return
        item,normal,hot=panel
        canvas.itemconfigure(item,**(hot if inside else normal))
        canvas.configure(cursor='hand2' if inside else '')

    def _draw_home(self,_event=None):
        canvas=getattr(self,'home_canvas',None)
        if canvas is None:return
        try:W=max(360,int(canvas.winfo_width()));H=max(280,int(canvas.winfo_height()))
        except tk.TclError:return
        canvas.delete('all');self.home_panels={}
        Y='Microsoft YaHei UI';L=LATIN
        panels=self.home_panels
        # HUD corner brackets
        for cx,cy,sx,sy in ((5,5,1,1),(W-5,5,-1,1),(5,H-5,1,-1),(W-5,H-5,-1,-1)):
            canvas.create_line(cx,cy,cx+20*sx,cy,fill='#2a5a72',width=2)
            canvas.create_line(cx,cy,cx,cy+12*sy,fill='#2a5a72',width=2)
        # ---------- hero band (compact: device status strip sits above it) ----------
        hh=82
        canvas.create_polygon(self._chamfer(0,0,W,hh,12),fill='#101b29',outline='#2a4c66',width=1)
        canvas.create_line(16,6,W-16,6,fill='#1c3348')
        for i in range(8):
            hx=18+i*9
            canvas.create_polygon(hx,hh-9,hx+5,hh-9,hx+10,hh-3,hx+5,hh-3,
                                  fill=ORANGE if i%2==0 else '#243a4e',outline='')
        ex,ey,es=16,14,46
        canvas.create_polygon(self._chamfer(ex,ey,ex+es,ey+es,9),fill=ORANGE,outline='#ffc164',width=1)
        canvas.create_text(ex+es/2,ey+es/2,text='鸦',fill='#171008',font=(Y,20,'bold'))
        crow=canvas.create_text(74,26,text='CROW',anchor='w',fill='#ffffff',font=(L,23))
        bbox=canvas.bbox(crow)
        canvas.create_text(bbox[2]+9,25,text='安装助手',anchor='w',fill=ORANGE_HOT,font=(Y,16,'bold'))
        canvas.create_text(75,55,text='MECHA DEPLOY SYSTEM  //  iPhone / iPad 游戏安装 · 离线资源 · 续签',
                           anchor='w',fill='#6fd7ea',font=(Y,9))
        # right side: chips + credits + links
        rx=W-18
        for text,color in (('v0.4.3','#7e95ab'),('iLoader '+core.current_loader_version(),CYAN),('修订版 r13',ORANGE_HOT)):
            tid=canvas.create_text(rx-10,19,text=text,anchor='e',fill=color,font=(L,9,'bold'))
            bb=canvas.bbox(tid);left=bb[0]-10
            poly=canvas.create_polygon(self._chamfer(left,10,rx,29,4),fill='#16283a',outline=color,width=1)
            canvas.tag_raise(tid);rx=left-8
        canvas.create_text(W-18,41,text=f'原创 {core.ORIGINAL_AUTHOR}  //  修改 {core.MODIFIERS}',anchor='e',
                           fill=GOLD,font=(Y,9,'bold'))
        lx=W-18
        for text,tag in (('B 站与充电','link_bili'),('全能签与账号指南','link_book'),('切换背景','link_bg'),
                         ('检查更新','link_update'),('使用说明','link_manual')):
            item=canvas.create_text(lx,61,text=text,anchor='e',fill='#7fd8ea',font=(Y,9),tags=(tag,))
            bb=canvas.bbox(item);lx=bb[0]-14
            panels[tag]=(item,{'fill':'#7fd8ea'},{'fill':'#ffffff'})
        # ---------- primary action ----------
        ay=hh+6;ah=50
        primary=canvas.create_polygon(self._chamfer(0,ay,W,ay+ah,11),fill=ORANGE,outline='#ffb066',width=1,tags=('act_primary',))
        canvas.create_polygon(self._chamfer(14,ay+10,48,ay+ah-10,6),fill='#1b1209',outline='#7a3f0c')
        canvas.create_text(31,ay+ah/2,text='01',fill=ORANGE_HOT,font=(L,14,'bold'),tags=('act_primary',))
        canvas.create_text(62,ay+13,text='用 iLoader 安装游戏',anchor='w',fill='#170f06',font=(Y,13,'bold'),tags=('act_primary',))
        canvas.create_text(63,ay+34,text='PRIMARY  //  首次安装 / 电脑续签 · 自动打开随包 iLoader '+core.current_loader_version(),
                           anchor='w',fill='#43290c',font=(Y,9,'bold'),tags=('act_primary',))
        bx0,bx1=W-146,W-12;by0,by1=ay+10,ay+ah-10
        canvas.create_polygon(self._chamfer(bx0,by0,bx1,by1,7),fill='#141c28',outline=GOLD,width=1,tags=('act_primary',))
        canvas.create_text((bx0+bx1)/2,(by0+by1)/2,text='开始安装  >>',fill=GOLD,font=(Y,10,'bold'),tags=('act_primary',))
        panels['act_primary']=(primary,{'outline':'#ffb066','width':1},{'outline':'#fff3d6','width':2})
        # ---------- numbered secondary tiles ----------
        ty=ay+ah+6;th=54;gap=8;tw=(W-2*gap)/3
        tiles=(
            ('act_external','02','已用全能签安装，只导入资源','不登录 iLoader · 只校验并导入 24 项资源',CYAN,'READY'),
            ('act_renew','03','只配置续签','电脑续签 / 手机续签（已装猫咪）',GREEN,'RENEW'),
            ('act_dir','04','选择游戏目录','重新定位已解压的完整版或 game-files',ORANGE_HOT,'PATH'),
        )
        for i,(tag,num,title,desc,accent,code) in enumerate(tiles):
            x0=i*(tw+gap);x1=x0+tw
            panel=canvas.create_polygon(self._chamfer(x0,ty,x1,ty+th,9),fill='#111b28',outline=HOME_LINE,width=1,tags=(tag,))
            canvas.create_polygon(x0+3,ty+8,x0+7,ty+8,x0+7,ty+th-8,x0+3,ty+th-8,fill=accent,outline='',tags=(tag,))
            canvas.create_text(x0+14,ty+8,text=num,anchor='nw',fill=accent,font=(L,11,'bold'),tags=(tag,))
            canvas.create_text(x0+40,ty+7,text=title,anchor='nw',fill='#e9f2fb',font=(Y,10,'bold'),tags=(tag,))
            canvas.create_text(x0+14,ty+29,text=desc,anchor='nw',fill=MUTED,font=(Y,9),tags=(tag,))
            canvas.create_text(x1-10,ty+9,text=code,anchor='ne',fill=accent,font=(L,8,'bold'),tags=(tag,))
            panels[tag]=(panel,{'outline':HOME_LINE,'width':1},{'outline':accent,'width':2})
        # ---------- bottom account strip: read-only check + backup / switch ----------
        sy=H-28
        canvas.create_polygon(self._chamfer(0,sy,W,sy+26,8),fill='#0f1925',outline='#22405a',width=1)
        canvas.create_text(14,sy+13,text='ACCOUNT  //',anchor='w',fill=CYAN,font=(L,8,'bold'))
        check=canvas.create_polygon(self._chamfer(104,sy+3,210,sy+23,5),fill='#12283a',outline=CYAN,width=1,tags=('act_check',))
        canvas.create_text(157,sy+13,text='只查账号文件',fill='#e9f2fb',font=(Y,9,'bold'),tags=('act_check',))
        backup=canvas.create_polygon(self._chamfer(218,sy+3,368,sy+23,5),fill='#2a1d10',outline=GOLD,width=1,tags=('act_backup',))
        canvas.create_text(293,sy+13,text='备份 / 切换账号',fill='#ffe2b8',font=(Y,9,'bold'),tags=('act_backup',))
        bridge=canvas.create_polygon(self._chamfer(376,sy+3,496,sy+23,5),fill='#122a26',outline=GREEN,width=1,tags=('act_bridge',))
        canvas.create_text(436,sy+13,text='存档中转站',fill='#d8fff0',font=(Y,9,'bold'),tags=('act_bridge',))
        canvas.create_text(508,sy+13,text='导出/导入换号会自动备份；PC / 安卓备份先用中转站转成 smc_login.json',
                           anchor='w',fill=MUTED,font=(Y,9))
        panels['act_check']=(check,{'outline':CYAN,'width':1},{'outline':'#ffffff','width':2})
        panels['act_backup']=(backup,{'outline':GOLD,'width':1},{'outline':'#ffffff','width':2})
        panels['act_bridge']=(bridge,{'outline':GREEN,'width':1},{'outline':'#ffffff','width':2})
        # ---------- guide cards ----------
        cy=ty+th+8;ch=max(96,sy-6-cy);cw=(W-2*gap)/3
        tips=(
            ('act_sign','GUIDE-A // SIGN','全能签怎么装','手机导入安装包并签名，\n再回电脑导入游戏资源。','查看步骤  >>',CYAN),
            ('act_access','GUIDE-B // ACCESS','找不到游戏文件夹','先在本机搜游戏英文名，\n再检查是否开启文件访问。','查看方法  >>',GREEN),
            ('act_account','GUIDE-C // ACCOUNT','账号文件在哪里','在游戏文件夹第一层找\nsmc_login.json，先拷贝。','查看备份  >>',GOLD),
        )
        for i,(tag,code,title,desc,link,accent) in enumerate(tips):
            x0=i*(cw+gap);x1=x0+cw
            panel=canvas.create_polygon(self._chamfer(x0,cy,x1,cy+ch,10),fill='#101a26',outline='#223a4f',width=1,tags=(tag,))
            canvas.create_line(x0+18,cy+1,x0+cw*0.42,cy+1,fill=accent,width=3,tags=(tag,))
            canvas.create_text(x0+16,cy+7,text=code,anchor='nw',fill=accent,font=(L,8,'bold'),tags=(tag,))
            canvas.create_text(x0+16,cy+20,text=title,anchor='nw',fill='#e9f2fb',font=(Y,11,'bold'),tags=(tag,))
            canvas.create_text(x0+16,cy+40,text=desc,anchor='nw',fill=MUTED,font=(Y,9),tags=(tag,))
            canvas.create_text(x0+16,cy+ch-15,text=link,anchor='w',fill=accent,font=(Y,9,'bold'),tags=(tag,))
            panels[tag]=(panel,{'outline':'#223a4f','width':1},{'outline':accent,'width':2})

    # ---------- read-only device status, profile and requirement checks ----------
    def _manifest_cached(self):
        cache=getattr(self,'_manifest_cache',None)
        if cache is None:
            try:cache=core.load_manifest()
            except Exception:cache={}
            self._manifest_cache=cache
        return cache

    def _requirements(self):
        return device.minimum_requirements(self._manifest_cached())

    def _device_eval(self,state):
        try:return device.evaluate_device(state,self._manifest_cached())
        except Exception:return device.evaluate_device(state,{})

    @staticmethod
    def _device_level_color(level):
        return {'ok':GREEN,'warn':GOLD,'fail':'#ff6b6b','unknown':MUTED}.get(level,MUTED)

    @staticmethod
    def _fit_text(text,font,max_width):
        text=str(text or '')
        try:
            if font.measure(text)<=max_width:return text
            out=text
            while len(out)>1 and font.measure(out+'…')>max_width:out=out[:-1]
            return out+'…'
        except tk.TclError:
            return text

    def _schedule_device_tick(self,delay=350):
        if not getattr(self,'_auto_probe_enabled',False):return
        try:
            if getattr(self,'_device_tick_after',None) is not None:
                self.root.after_cancel(self._device_tick_after)
        except Exception:pass
        self._device_tick_after=None
        try:self._device_tick_after=self.root.after(delay,self._device_tick)
        except tk.TclError:pass

    def _device_tick(self):
        self._device_tick_after=None
        if not getattr(self,'_auto_probe_enabled',False):return
        try:
            if not self.root.winfo_exists():return
            stage=getattr(self,'stage',None)
            active=(stage in ('intro','connect') and not getattr(self,'busy',True)
                    and not getattr(self,'_transition_active',False)
                    and not getattr(self,'_account_dialog_open',False)
                    and self.root.state()=='normal' and self.root.winfo_viewable())
        except tk.TclError:return
        if active and not self._device_probe_running:self._start_device_probe()
        try:self._device_tick_after=self.root.after(1800 if active else 1400,self._device_tick)
        except tk.TclError:pass

    async def _probe_device_async(self):
        try:
            serials=await asyncio.wait_for(device.devices(),timeout=2.8)
        except Exception:
            return {'state':'none'}
        if not serials:return {'state':'none'}
        serial=serials[0]
        try:
            info=await asyncio.wait_for(device.device_overview(serial),timeout=5.0)
        except Exception:
            return {'state':'untrusted','serial_masked':device.mask_identifier(serial),'count':len(serials)}
        info['state']='connected';info['count']=len(serials)
        return info

    def _start_device_probe(self):
        if self._device_probe_running or not getattr(self,'_auto_probe_enabled',False):return
        self._device_probe_running=True
        self._device_probe_deadline=time.time()+12
        # Every probe gets a sequence number; a late result from an older request is
        # discarded so switching to another device can never show the previous one.
        self._device_probe_seq=getattr(self,'_device_probe_seq',0)+1
        seq=self._device_probe_seq
        while True:
            try:self._device_queue.get_nowait()
            except queue.Empty:break
        def work():
            try:result=asyncio.run(self._probe_device_async())
            except Exception:result={'state':'none'}
            if isinstance(result,dict):
                result['_seq']=seq
            self._device_queue.put(result)
        core.start_worker(work)
        try:self._device_collect_after=self.root.after(120,self._collect_device_probe)
        except tk.TclError:self._device_probe_running=False

    def _collect_device_probe(self):
        self._device_collect_after=None
        if not self._device_probe_running:return
        try:result=self._device_queue.get_nowait()
        except queue.Empty:
            if time.time()>self._device_probe_deadline:
                self._device_probe_running=False
                if self.device_state.get('state')=='probing':self.device_state={'state':'none'}
                self._refresh_device_ui()
                return
            try:self._device_collect_after=self.root.after(100,self._collect_device_probe)
            except tk.TclError:pass
            return
        self._device_probe_running=False
        latest=getattr(self,'_device_probe_seq',0)
        if isinstance(result,dict):
            seq=result.get('_seq',0)
            if seq and seq<latest:
                # a stale answer from an earlier request: drop it and let the newer
                # request's result (or the next tick) drive the display
                return
            result.pop('_seq',None)
            self.device_state=result
        else:
            self.device_state={'state':'none'}
        self._refresh_device_ui()

    def _device_probe_now(self,manual=False):
        if not getattr(self,'_auto_probe_enabled',False) or self._device_probe_running:
            # A refresh while a probe is in flight re-arms nothing but must NOT let the
            # older answer win; bump the sequence so it gets discarded on arrival.
            if self._device_probe_running and manual:
                self._device_probe_seq=getattr(self,'_device_probe_seq',0)+1
            return
        if self.device_state.get('state')!='connected':
            self.device_state={'state':'probing'}
            self._refresh_device_ui()
        self._start_device_probe()

    def _refresh_device_ui(self):
        try:
            stage=getattr(self,'stage',None)
            if stage=='intro':self._draw_device_panel()
            elif stage=='connect':self._draw_device_check()
            elif stage=='choose':self._draw_device_strip()
            win=getattr(self,'device_window',None)
            if win is not None and win.window.winfo_exists():win.update(self.device_state,self._manifest_cached())
        except tk.TclError:pass

    def _device_panel_click(self,_event=None):
        kind=getattr(self,'device_state',{}).get('state')
        if kind in ('connected','untrusted'):self.show_device_details()
        else:self._device_probe_now(manual=True)

    def _draw_device_panel(self,_event=None):
        canvas=getattr(self,'device_canvas',None)
        if canvas is None:return
        try:
            if not canvas.winfo_exists():return
            W=max(300,int(canvas.winfo_width()));H=max(48,int(canvas.winfo_height()))
        except tk.TclError:return
        canvas.delete('all');self.device_panels={}
        state=getattr(self,'device_state',{'state':'probing'});kind=state.get('state','none')
        Y='Microsoft YaHei UI';L=LATIN
        badge='';action=''
        if kind=='connected':
            ev=self._device_eval(state);color=GREEN;accent=self._device_level_color(ev['overall'])
            line1=f"设备已连接  ·  {state.get('model') or state.get('name') or 'iPhone / iPad'}"
            ios=state.get('ios') or '未知';chip=state.get('chip') or '—';ram=state.get('ram_gb')
            free=state.get('free_bytes') or 0;total=state.get('total_bytes') or 0;bat=state.get('battery')
            parts=[f'iOS/iPadOS {ios}',str(chip),(f'{ram:g}GB 内存' if ram else '内存未识别'),
                   (f'{total/device.GIB:.0f}GB · 可用 {free/device.GIB:.1f}GB' if total and free else (f'可用 {free/device.GIB:.1f}GB' if free else '储存未识别'))]
            if bat is not None:parts.append(f'电池 {bat}%'+(' 充电中' if state.get('charging') else ''))
            line2=' · '.join(parts);badge=ev['short'];action='查看详情 >>'
        elif kind=='untrusted':
            color=GOLD;accent=GOLD
            line1='已发现手机  ·  尚未解锁或未信任'
            line2='解锁屏幕，在手机上点「信任」并输入锁屏密码，随后会自动读取配置'
            badge='待信任';action='查看详情 >>'
        elif kind=='probing':
            color=CYAN;accent=CYAN
            line1='正在检测手机连接…'
            line2='只读 USB 检测：不会自动安装、不会修改手机；连接并信任后会显示配置与最低配置对比'
            action=''
        else:
            color='#6f879d';accent='#6f879d'
            line1='未检测到手机'
            line2='用数据线连接 iPhone / iPad，解锁并点「信任此电脑」，左上角会自动显示手机配置'
            action='刷新 >>'
        canvas.create_polygon(self._chamfer(0,0,W,H,8),fill='#0e1a27',outline=HOME_LINE,width=1,tags=('dev_panel',))
        canvas.create_polygon(3,8,7,8,7,H-8,3,H-8,fill=color,outline='',tags=('dev_panel',))
        cx,cy=26,H/2
        canvas.create_oval(cx-10,cy-10,cx+10,cy+10,outline=color,width=1,tags=('dev_panel',))
        canvas.create_oval(cx-5,cy-5,cx+5,cy+5,fill=color,outline='',tags=('dev_panel',))
        f1=tkfont.Font(family=Y,size=11,weight='bold');f2=tkfont.Font(family=Y,size=9)
        if action:
            act=canvas.create_text(W-16,cy,text=action,anchor='e',fill=accent,font=(Y,9,'bold'),tags=('dev_action',))
            ab=canvas.bbox(act);right_limit=ab[0]-14
        else:act=None;right_limit=W-16
        if badge:
            fb=tkfont.Font(family=Y,size=9,weight='bold');bw=fb.measure(badge)+18
            bx1=right_limit;bx0=bx1-bw;by0=cy-11;by1=cy+11
            canvas.create_polygon(self._chamfer(bx0,by0,bx1,by1,4),fill='#102434',outline=accent,width=1,tags=('dev_panel',))
            canvas.create_text((bx0+bx1)/2,cy,text=badge,fill=accent,font=fb,tags=('dev_panel',))
            right_limit=bx0-12
        maxw=max(120,right_limit-46)
        canvas.create_text(46,cy-11,text=self._fit_text(line1,f1,maxw),anchor='w',fill='#e9f2fb',font=f1,tags=('dev_panel',))
        canvas.create_text(46,cy+10,text=self._fit_text(line2,f2,maxw),anchor='w',fill=HOME_TEXT,font=f2,tags=('dev_panel',))
        self.device_panels={'action':act}

    def _draw_device_check(self,_event=None):
        canvas=getattr(self,'device_check_canvas',None)
        if canvas is None:return
        try:
            if not canvas.winfo_exists():return
            W=max(360,int(canvas.winfo_width()));H=max(108,int(canvas.winfo_height() or 0))
        except tk.TclError:return
        canvas.delete('all')
        state=getattr(self,'device_state',{'state':'probing'});kind=state.get('state','none')
        Y='Microsoft YaHei UI';compact=H<158
        canvas.create_polygon(self._chamfer(0,0,W,H,10),fill='#0e1a27',outline=HOME_LINE,width=1)
        if kind=='connected':
            ev=self._device_eval(state);accent=self._device_level_color(ev['overall'])
            canvas.create_polygon(3,10,7,10,7,H-10,3,H-10,fill=GREEN,outline='')
            if compact:
                cy=15;badge_y0=5;badge_y1=25;y0=30;ch=46;sy=82;sh=32;foot_y=H-8
                title_font=(Y,10,'bold');title_max=W-238;label_dy=7;value_dy=21;need_dy=35;line1_dy=10;line2_dy=23
            else:
                cy=20;badge_y0=8;badge_y1=32;y0=40;ch=56;sy=104;sh=38;foot_y=H-11
                title_font=(Y,11,'bold');title_max=W-250;label_dy=10;value_dy=27;need_dy=44;line1_dy=12;line2_dy=27
            cx=24
            canvas.create_oval(cx-9,cy-9,cx+9,cy+9,outline=GREEN,width=1);canvas.create_oval(cx-4,cy-4,cx+4,cy+4,fill=GREEN,outline='')
            title=f"设备体检  //  {state.get('model') or state.get('name') or 'iPhone / iPad'}  ·  iOS/iPadOS {state.get('ios') or '—'}  ·  {state.get('chip') or '—'}  ·  {state.get('ram_gb') or '—'}GB 内存"
            canvas.create_text(42,cy,text=self._fit_text(title,tkfont.Font(family=Y,size=title_font[1],weight='bold'),title_max),anchor='w',fill='#e9f2fb',font=title_font)
            fb=tkfont.Font(family=Y,size=10,weight='bold');badge=ev['short'];bw=fb.measure(badge)+24
            bx1=W-16;bx0=bx1-bw
            canvas.create_polygon(self._chamfer(bx0,badge_y0,bx1,badge_y1,5),fill='#102434',outline=accent,width=1)
            canvas.create_text((bx0+bx1)/2,cy,text=badge,fill=accent,font=fb)
            gap=8;card_w=(W-32-3*gap)/4
            for i,row in enumerate(ev['checks'][:4]):
                x0=16+i*(card_w+gap);x1=x0+card_w;col=self._device_level_color(row['level'])
                canvas.create_polygon(self._chamfer(x0,y0,x1,y0+ch,6),fill='#111f2f',outline='#223a4f',width=1)
                canvas.create_rectangle(x0+1,y0+7,x0+5,y0+ch-7,fill=col,outline='')
                canvas.create_text(x0+13,y0+label_dy,text=row['label'],anchor='w',fill=MUTED,font=(Y,8))
                canvas.create_text(x0+13,y0+value_dy,text=self._fit_text(row['value'],tkfont.Font(family=Y,size=9,weight='bold'),card_w-20),anchor='w',fill='#e9f2fb',font=(Y,9,'bold'))
                canvas.create_text(x0+13,y0+need_dy,text=self._fit_text(row['need'],tkfont.Font(family=Y,size=8),card_w-72),anchor='w',fill=MUTED,font=(Y,8))
                canvas.create_text(x1-8,y0+need_dy,text=row['status'],anchor='e',fill=col,font=(Y,8,'bold'))
            st=ev['storage'];scol=self._device_level_color(st['level'])
            canvas.create_polygon(self._chamfer(16,sy,W-16,sy+sh,6),fill='#0f1c2a',outline='#22405a',width=1)
            need_line=f"下载/安装空间：需要约 {st['need_bytes']/device.GIB:.1f} GB（建议预留 {st['rec_free_bytes']/device.GIB:.0f} GB）"
            if st['free_bytes']:need_line+=f"  ·  当前可用 {st['free_bytes']/device.GIB:.1f} GB"
            canvas.create_text(28,sy+line1_dy,text=self._fit_text(need_line,tkfont.Font(family=Y,size=9,weight='bold'),W-70),anchor='w',fill='#cfe2f2',font=(Y,9,'bold'))
            canvas.create_text(28,sy+line2_dy,text=self._fit_text(st['text'],tkfont.Font(family=Y,size=9,weight='bold'),W-70),anchor='w',fill=scol,font=(Y,9,'bold'))
            canvas.create_text(18,foot_y,text='只读 USB 检测 · 不会安装或修改手机 · 芯片/内存按机型表估算',anchor='w',fill=MUTED,font=(Y,8))
            canvas.create_text(W-18,foot_y,text='查看完整设备详情 >>',anchor='e',fill=CYAN,font=(Y,9,'bold'))
            return
        accent=GOLD if kind=='untrusted' else (CYAN if kind=='probing' else '#6f879d')
        canvas.create_polygon(3,10,7,10,7,H-10,3,H-10,fill=accent,outline='')
        if compact:
            cx,cy=24,18;head_y=18;desc_y=38;req_title_y=60;req_line_y=78;note_y=98;foot_y=H-8;head_size=11
        else:
            cx,cy=26,24;head_y=24;desc_y=48;req_title_y=78;req_line_y=98;note_y=120;foot_y=H-11;head_size=12
        canvas.create_oval(cx-9,cy-9,cx+9,cy+9,outline=accent,width=1);canvas.create_oval(cx-4,cy-4,cx+4,cy+4,fill=accent,outline='')
        if kind=='untrusted':
            head='已发现手机，但还没解锁或信任';desc='解锁屏幕，在手机上点「信任」并输入锁屏密码；保持数据线连接，这里会自动显示配置对比。'
        elif kind=='probing':
            head='正在检测手机连接…';desc='只读 USB 检测；连接并信任后会自动显示手机配置，并与最低配置对比。'
        else:
            head='等待连接手机…';desc='用数据线连接 iPhone / iPad，解锁并停在主屏幕，出现「信任此电脑」时点信任。连接后这里会自动显示配置对比。'
        canvas.create_text(42,head_y,text=head,anchor='w',fill='#e9f2fb',font=(Y,head_size,'bold'))
        canvas.create_text(42,desc_y,text=self._fit_text(desc,tkfont.Font(family=Y,size=9),W-76),anchor='w',fill=BODY,font=(Y,9))
        req=self._requirements()
        canvas.create_text(20,req_title_y,text='本安装器最低要求',anchor='w',fill=CYAN,font=(Y,9,'bold'))
        req_text=(f"系统 ≥ iOS/iPadOS {req['min_ios']}   ·   运行内存 ≥ {req['min_ram_gb']:g} GB   ·   可用储存 ≥ {req['min_free_bytes']/device.GIB:.1f} GB（建议 {req['rec_free_bytes']/device.GIB:.0f} GB）   ·   电量 ≥ {req['min_battery']}%")
        canvas.create_text(20,req_line_y,text=self._fit_text(req_text,tkfont.Font(family=Y,size=9),W-40),anchor='w',fill='#cfe2f2',font=(Y,9))
        note=f"下载/安装约需 {req['need_bytes']/device.GIB:.1f} GB（安装包 {req['ipa_bytes']/device.GIB:.1f} GB + 离线资源 {req['assets_bytes']/device.GIB:.1f} GB），另需约 1.5 GB 临时空间。"
        canvas.create_text(20,note_y,text=self._fit_text(note,tkfont.Font(family=Y,size=8),W-40),anchor='w',fill=MUTED,font=(Y,8))
        canvas.create_text(W-18,foot_y,text='点击查看详情 >>',anchor='e',fill=accent,font=(Y,9,'bold'))

    def _draw_device_strip(self,_event=None):
        canvas=getattr(self,'device_strip_canvas',None)
        if canvas is None:return
        try:
            if not canvas.winfo_exists():return
            W=max(300,int(canvas.winfo_width()));H=max(40,int(canvas.winfo_height()))
        except tk.TclError:return
        canvas.delete('all')
        state=getattr(self,'device_state',{'state':'none'});kind=state.get('state','none')
        Y='Microsoft YaHei UI'
        canvas.create_polygon(self._chamfer(0,0,W,H,7),fill='#0e1a27',outline=HOME_LINE,width=1)
        if kind=='connected':
            ev=self._device_eval(state);col=self._device_level_color(ev['overall'])
            text=f"设备体检：{ev['short']}  ·  {ev['storage']['short']}（可用 {ev['storage']['free_bytes']/device.GIB:.1f} GB）  ·  点击查看设备详情与最低配置对比"
        else:
            col=GOLD if kind=='untrusted' else '#6f879d'
            text='设备已连接  ·  点击查看设备详情与最低配置对比'
        cy=H/2
        canvas.create_oval(16,cy-5,26,cy+5,fill=col,outline='')
        canvas.create_text(36,cy,text=self._fit_text(text,tkfont.Font(family=Y,size=9),W-140),anchor='w',fill='#dcebf7',font=(Y,9))
        canvas.create_text(W-14,cy,text='设备详情 >>',anchor='e',fill=CYAN,font=(Y,9,'bold'))

    def show_device_details(self):
        if getattr(self,'_transition_active',False):return
        manifest=self._manifest_cached()
        win=getattr(self,'device_window',None)
        if win is not None and win.window.winfo_exists():
            win.update(self.device_state,manifest);win.window.lift();return
        self.device_window=DeviceDetailsWindow(self.root,self.device_state,manifest,on_refresh=self._device_probe_now)

    # ---------- mecha click feedback (click-through HUD overlay) ----------
    FX_KEY='#010203'

    def _init_click_fx(self):
        if os.name!='nt':return
        try:
            overlay=tk.Toplevel(self.root)
            overlay.withdraw()
            overlay.overrideredirect(True)
            overlay.configure(bg=self.FX_KEY)
            overlay.wm_attributes('-transparentcolor',self.FX_KEY)
            overlay.wm_attributes('-topmost',True)
            overlay.wm_attributes('-disabled',True)  # 点击穿透：特效层不拦截鼠标
            canvas=tk.Canvas(overlay,bg=self.FX_KEY,highlightthickness=0,bd=0)
            canvas.pack(fill='both',expand=True)
            self._fx_window=overlay;self._fx_canvas=canvas
            self.root.bind('<ButtonPress-1>',self._on_global_click,add='+')
            self.root.bind('<Configure>',lambda e:self._sync_fx(),add='+')
            self.root.bind('<Unmap>',lambda e:self._hide_fx(),add='+')
            self.root.bind('<Map>',lambda e:self.root.after(30,self._sync_fx),add='+')
        except tk.TclError:
            self._fx_window=None;self._fx_canvas=None

    def _sync_fx(self):
        if not self._fx_window:return
        try:
            if self.root.state()=='iconic' or not self.root.winfo_viewable():
                self._hide_fx();return
            x,y=self.root.winfo_rootx(),self.root.winfo_rooty()
            w,h=max(1,self.root.winfo_width()),max(1,self.root.winfo_height())
            self._fx_window.geometry(f'{w}x{h}+{x}+{y}')
            if self._fx_window.state()=='withdrawn':self._fx_window.deiconify()
            self._bring_fx_front()
        except tk.TclError:pass

    def _bring_fx_front(self):
        if not self._fx_window:return
        try:self._fx_window.lift()
        except tk.TclError:pass

    def _hide_fx(self):
        if not self._fx_window:return
        try:self._fx_window.withdraw()
        except tk.TclError:pass

    def _on_global_click(self,event):
        if not self._fx_canvas or getattr(self,'_transition_active',False):return
        try:
            if event.widget is None or event.widget.winfo_toplevel() is not self.root:return
            x=event.x_root-self.root.winfo_rootx();y=event.y_root-self.root.winfo_rooty()
            if not (0<=x<=self.root.winfo_width() and 0<=y<=self.root.winfo_height()):return
        except Exception:return
        self._spawn_ripple(x,y)

    @staticmethod
    def _mix(c1,c2,k):
        a=(int(c1[1:3],16),int(c1[3:5],16),int(c1[5:7],16));b=(int(c2[1:3],16),int(c2[3:5],16),int(c2[5:7],16))
        return '#%02x%02x%02x'%tuple(int(a[i]+(b[i]-a[i])*k) for i in range(3))

    def _spawn_ripple(self,x,y):
        canvas=self._fx_canvas
        if canvas is None:return
        self._bring_fx_front()
        try:
            def diamond(rx,ry):
                return (x,y-ry,x+rx,y,x,y+ry,x-rx,y)
            ring_orange=canvas.create_polygon(*diamond(7,7),fill='',outline=ORANGE,width=2)
            ring_cyan=canvas.create_polygon(*diamond(4,4),fill='',outline=CYAN,width=2)
            dot=canvas.create_polygon(*diamond(3,3),fill='#ffffff',outline='')
            ticks=[canvas.create_line(x,y,x,y,fill=CYAN,width=2) for _ in range(4)]
            frames=23
            def step(i):
                try:
                    t=i/(frames-1)
                    ease=1-(1-t)**3
                    # orange inner reticle ring
                    r1=8+40*ease
                    canvas.coords(ring_orange,*diamond(r1,r1*1.25))
                    canvas.itemconfigure(ring_orange,outline=self._mix(ORANGE,'#3a210f',t**1.6),width=2 if t<0.6 else 1)
                    # cyan delayed outer ring
                    t2=max(0.0,(t-0.12)/0.88)
                    ease2=1-(1-t2)**3
                    if t2<=0:canvas.itemconfigure(ring_cyan,state='hidden')
                    else:
                        r2=6+64*ease2
                        canvas.itemconfigure(ring_cyan,state='normal',outline=self._mix(CYAN,'#0d3340',t2**1.5),width=2 if t2<0.55 else 1)
                        canvas.coords(ring_cyan,*diamond(r2,r2*1.25))
                    # center flash
                    if t<0.3:
                        d=5*(1-t/0.3)
                        canvas.itemconfigure(dot,state='normal',fill=self._mix('#ffffff',ORANGE,t*2))
                        canvas.coords(dot,*diamond(d,d))
                    else:canvas.itemconfigure(dot,state='hidden')
                    # four HUD ticks flying outward
                    reach=8+26*ease
                    for k,(dx,dy) in enumerate(((1,0),(-1,0),(0,1),(0,-1))):
                        canvas.coords(ticks[k],x+dx*reach,y+dy*reach,x+dx*(reach+6),y+dy*(reach+6))
                        canvas.itemconfigure(ticks[k],fill=self._mix(CYAN,'#0d3340',t**1.5))
                    if i<frames-1:canvas.after(16,lambda:step(i+1))
                    else:
                        for item in (ring_orange,ring_cyan,dot,*ticks):canvas.delete(item)
                except tk.TclError:pass
            step(0)
        except tk.TclError:pass

    # ---------- mecha page transitions (Honkai-style cut-in) ----------
    def _enable_transitions(self):
        self._fx_ready=True

    def _fx_available(self):
        window=getattr(self,'_fx_window',None);canvas=getattr(self,'_fx_canvas',None)
        if window is None or canvas is None or os.name!='nt':return False
        try:
            if self.root.state() in ('iconic','withdrawn'):return False
            if not self.root.winfo_viewable():return False
            alpha=self.root.wm_attributes('-alpha')
            if alpha is not None and float(alpha)<0.5:return False
            if self.root.winfo_width()<120 or self.root.winfo_height()<120:return False
        except (tk.TclError,ValueError,TypeError):return False
        return True

    def _load_ui_settings(self):
        self.theme_key='mecha';self.custom_background='';self.intro_seen=False
        try:
            path=self.private/'ui-settings.json'
            if path.is_file():
                data=json.loads(path.read_text(encoding='utf-8'))
                self.intro_seen=bool(data.get('intro_seen'))
                key=str(data.get('transition_theme') or 'mecha')
                custom=str(data.get('custom_background') or '')
                if key=='custom' and custom and Path(custom).is_file():
                    self.theme_key='custom';self.custom_background=custom
                elif key in THEMES:self.theme_key=key
        except Exception:
            self.theme_key='mecha';self.custom_background='';self.intro_seen=False

    def _save_ui_settings(self):
        try:
            path=self.private/'ui-settings.json'
            path.parent.mkdir(parents=True,exist_ok=True)
            tmp=path.with_suffix('.tmp')
            tmp.write_text(json.dumps({'transition_theme':self.theme_key,
                                       'custom_background':self.custom_background,
                                       'intro_seen':bool(getattr(self,'intro_seen',False))},ensure_ascii=False,indent=2),encoding='utf-8')
            os.replace(tmp,path)
        except Exception:pass

    # ---------- first-launch mandatory guide ----------
    def _maybe_show_first_run(self):
        if not getattr(self,'_show_first_run_enabled',False) or getattr(self,'intro_seen',False):return
        win=getattr(self,'first_run_window',None)
        if win is not None:
            try:
                if win.window.winfo_exists():win.window.lift();return
            except tk.TclError:pass
        try:
            self.first_run_window=FirstRunIntro(self.root,on_close=self._first_run_done,on_open_manual=self.user_manual)
            if hasattr(self,'status'):self.status.set('首次启动：请先阅读使用介绍；右下角 5 秒倒计时结束后才能关闭。')
        except tk.TclError:
            self.first_run_window=None

    def _first_run_done(self):
        self.first_run_window=None
        self.intro_seen=True
        self._save_ui_settings()
        try:
            if hasattr(self,'status'):self.status.set('欢迎使用！已记录首次使用介绍阅读状态，以后启动不再弹出。')
            if hasattr(self,'root'):self.root.focus_set()
        except tk.TclError:pass

    def _theme_colors(self):
        key=getattr(self,'theme_key','mecha')
        if key=='custom' and not (self.custom_background and Path(self.custom_background).is_file()):key='mecha'
        return THEMES.get(key,THEMES['mecha'])

    @staticmethod
    def _wrap_px(text,font,max_width):
        tokens=re.findall(r'[A-Za-z0-9_./+\-]+|.',text)
        lines=[];line=''
        for token in tokens:
            if token=='\n':
                if line:lines.append(line);line=''
                continue
            if font.measure(line+token)<=max_width or not line:
                if not line and font.measure(token)>max_width:
                    part=''
                    for ch in token:
                        if font.measure(part+ch)<=max_width or not part:part+=ch
                        else:lines.append(part);part=ch
                    line=part
                else:line+=token
            else:
                if token in '，。、；：！？）》」』”’·':
                    line+=token;lines.append(line);line=''
                else:
                    lines.append(line);line=token
        if line:lines.append(line)
        return lines or ['']

    def _title_layout(self,title,max_width):
        """Prefer one large line; shrink a little before wrapping, then split into two balanced lines."""
        for size in (23,21,19):
            font=tkfont.Font(family='Microsoft YaHei UI',size=size,weight='bold')
            if font.measure(title)<=max_width:return font,[title]
        tokens=re.findall(r'[A-Za-z0-9_./+\-]+|.',title)
        for size in (22,21,20,19,18):
            font=tkfont.Font(family='Microsoft YaHei UI',size=size,weight='bold')
            best=None
            for k in range(1,len(tokens)):
                a=''.join(tokens[:k]).rstrip();b=''.join(tokens[k:]).lstrip()
                if not a or not b:continue
                wa,wb=font.measure(a),font.measure(b)
                if wa>max_width or wb>max_width:continue
                prev=tokens[k-1]
                bonus=0 if (prev.isspace() or prev in '，。、；：！？）」』·/') else 40
                score=max(wa,wb)+bonus+abs(wa-wb)*0.15
                if best is None or score<best[0]:best=(score,[a,b])
            if best:return font,best[1]
        font=tkfont.Font(family='Microsoft YaHei UI',size=17,weight='bold')
        lines=self._wrap_px(title,font,max_width)
        if len(lines)>2:
            lines=lines[:2];last=lines[1]
            while len(last)>1 and font.measure(last+'…')>max_width:last=last[:-1]
            lines[1]=last+'…'
        return font,lines

    @staticmethod
    def _cover_pil(path,W,H,dim=0.40):
        from PIL import Image,ImageEnhance
        img=Image.open(path).convert('RGB')
        scale=max(W/max(1,img.width),H/max(1,img.height))
        img=img.resize((max(1,int(img.width*scale+0.5)),max(1,int(img.height*scale+0.5))),Image.LANCZOS)
        left=max(0,(img.width-W)//2);top=max(0,(img.height-H)//2)
        img=img.crop((left,top,left+W,top+H))
        img=ImageEnhance.Brightness(img).enhance(dim)
        img=ImageEnhance.Color(img).enhance(0.9)
        return img

    def _begin_transition(self,stage,title,demo=False):
        if not self._fx_available():return None
        try:
            self._cancel_transition()
            token=self._trans_token
            self._sync_fx()
            self._transition_active=True
            self._draw_transition_cover(stage,title,demo=demo)
            self._fx_canvas.update_idletasks();self.root.update_idletasks()
            try:self._fx_window.grab_set()   # 切换期间由覆盖层接管鼠标，避免双击误触下一页按钮
            except tk.TclError:pass
            try:self.root.focus_set()
            except tk.TclError:pass
            return token
        except Exception:
            self._cancel_transition()
            return None

    def _cancel_transition(self):
        self._trans_token=getattr(self,'_trans_token',0)+1
        pending=getattr(self,'_trans_after',None)
        if pending is not None:
            try:self.root.after_cancel(pending)
            except Exception:pass
        self._trans_after=None
        was_active=getattr(self,'_transition_active',False)
        self._transition_active=False
        self._trans_info=None
        canvas=getattr(self,'_fx_canvas',None);window=getattr(self,'_fx_window',None)
        if canvas is not None:
            try:canvas.delete('all')
            except tk.TclError:pass
        if window is not None:
            if was_active:
                try:window.grab_release()
                except tk.TclError:pass
            try:window.wm_attributes('-disabled',True)
            except tk.TclError:pass

    def _schedule_transition_reveal(self,token):
        if token!=self._trans_token:return
        try:self._trans_after=self.root.after(55,lambda:self._start_transition_reveal(token))
        except tk.TclError:self._end_transition(token)

    def _start_transition_reveal(self,token):
        if token!=self._trans_token:return
        self._trans_after=None
        if not self._transition_active or self._trans_info is None:
            self._end_transition(token);return
        self._step_transition(token)

    def _end_transition(self,token):
        if token!=self._trans_token:return
        self._trans_after=None
        self._transition_active=False
        self._trans_info=None
        canvas=getattr(self,'_fx_canvas',None);window=getattr(self,'_fx_window',None)
        try:
            if canvas is not None:canvas.delete('all')
            if window is not None:
                try:window.grab_release()
                except tk.TclError:pass
                window.wm_attributes('-disabled',True)
                if self._fx_available():self._sync_fx()
                else:window.withdraw()
        except tk.TclError:pass

    def _play_demo_transition(self):
        if not self._fx_available():return
        try:
            token=self._begin_transition(self.stage,self.head.get() or 'CROW 安装助手',demo=True)
            if token is not None:self._schedule_transition_reveal(token)
        except Exception:
            self._cancel_transition()

    def _draw_transition_cover(self,stage,title,demo=False):
        canvas=self._fx_canvas
        W=max(360,int(self.root.winfo_width()));H=max(280,int(self.root.winfo_height()))
        c=self._theme_colors();Y='Microsoft YaHei UI';L=LATIN
        y1=H*0.34;y2=H*0.66
        info={'W':W,'H':H,'frames':22,'frame':1,'kind':'panels','last_ease':0.0,'banner_dx':0.0,
              'y1':y1,'y2':y2,'strips':[],'cuts':[],'shards':[],'slash':[],'photo':None}
        canvas.delete('all')
        custom_ok=False
        if getattr(self,'theme_key','mecha')=='custom' and self.custom_background and Path(self.custom_background).is_file():
            try:
                from PIL import ImageTk
                img=self._cover_pil(self.custom_background,W,H,0.52)
                photos=[];strips=[];n=8
                for i in range(n):
                    x0=int(round(i*W/n));x1=int(round((i+1)*W/n))
                    if x1<=x0:continue
                    photo=ImageTk.PhotoImage(img.crop((x0,0,x1,H)))
                    tag='trStrip%d'%len(strips)
                    canvas.create_image(x0,0,anchor='nw',image=photo,tags=('trStrip',tag))
                    photos.append(photo);strips.append({'tag':tag,'last':0.0})
                info['kind']='custom';info['strips']=strips;info['photo']=photos;info['frames']=24
                custom_ok=True
            except Exception:
                custom_ok=False;canvas.delete('all')
        if not custom_ok:
            canvas.create_polygon(0,0,W,0,W,y2,0,y1,fill=c['panelA'],outline='',tags=('trA',))
            canvas.create_polygon(0,y1,W,y2,W,H,0,H,fill=c['panelB'],outline='',tags=('trB',))
            for frac in (0.22,0.46,0.70):
                yy=y1*frac;canvas.create_line(0,yy,W,yy,fill=c['grid'],width=1,tags=('trA',))
            for frac in (0.34,0.66):
                yy=y2+(H-y2)*frac;canvas.create_line(0,yy,W,yy,fill=c['grid'],width=1,tags=('trB',))
            for off in (26,52,78):
                canvas.create_line(W-160-off,y1*0.16,W-40-off,y1*0.16+70,fill=c['dim'],width=1,tags=('trA',))
            for off in (20,44):
                canvas.create_line(30+off,H-70,110+off,H-18,fill=c['dim'],width=2,tags=('trB',))
            canvas.create_text(W-24,y1*0.17,text='CROW',anchor='ne',fill=c['grid'],font=(L,54,'bold'),tags=('trA',))
            canvas.create_rectangle(28,22,38,32,fill=c['accent'],outline='',tags=('trA',))
            canvas.create_text(46,27,text='CROW // SYSTEM SHIFT',anchor='w',fill=c['accent2'],font=(L,10,'bold'),tags=('trA',))
            for i in range(10):
                hx=28+i*14
                canvas.create_polygon(hx,48,hx+7,48,hx+12,57,hx+5,57,fill=c['accent'] if i%2==0 else c['dim'],outline='',tags=('trA',))
            for i in range(8):
                hx=28+i*14
                canvas.create_polygon(hx,H-26,hx+7,H-26,hx+12,H-17,hx+5,H-17,fill=c['accent'] if i%2==0 else c['dim'],outline='',tags=('trB',))
            canvas.create_text(28,H-48,text='MECHA DEPLOY SYSTEM  //  NEXT PHASE READY',anchor='w',fill=c['sub'],font=(L,10,'bold'),tags=('trB',))
            canvas.create_text(W-28,H-24,text='FRAME  //  CROW',anchor='e',fill=c['accent'],font=(L,10,'bold'),tags=('trB',))
        # ---- main diagonal slash (stays on the cut line, then thins out) ----
        slash1=canvas.create_line(0,y1-6,W,y2-6,fill=c['accent2'],width=2,tags=('trSlash',))
        slash2=canvas.create_line(0,y1,W,y2,fill=c['accent'],width=14,tags=('trSlash',))
        slash3=canvas.create_line(0,y1,W,y2,fill='#ffffff',width=4,tags=('trSlash',))
        info['slash']=[(slash1,2),(slash2,14),(slash3,4)]
        # ---- fast cut lines sweeping across during the reveal ----
        cuts=((c['white'],9,W*0.04,H*0.86,W*0.36,H*0.16,W*0.085,-H*0.006,8),
              (c['accent2'],7,W*0.94,H*0.10,W*0.62,H*0.90,-W*0.075,H*0.008,9),
              (c['accent'],11,W*0.22,H*0.98,W*0.64,H*0.04,W*0.095,-H*0.010,7))
        for idx,(color,width,x0,ya,xb,yb,vx,vy,die) in enumerate(cuts):
            tag='trCut%d'%idx
            canvas.create_line(x0,ya,xb,yb,fill=color,width=width,tags=('trCut',tag))
            info['cuts'].append({'tag':tag,'vx':vx,'vy':vy,'die':die,'gone':False})
        # ---- shards flying outward ----
        shard_specs=((0.10,0.26,-1.3,-0.9,10,c['accent2']),(0.90,0.24,1.2,-1.0,9,c['accent']),
                     (0.16,0.74,-1.2,0.9,8,c['accent']),(0.86,0.78,1.3,0.8,11,c['accent2']),
                     (0.06,0.50,-1.5,0.2,7,c['white']),(0.94,0.52,1.5,0.1,8,c['white']),
                     (0.26,0.12,-0.6,-1.4,7,c['accent']),(0.74,0.88,0.7,1.4,8,c['accent2']),
                     (0.36,0.90,-0.5,1.3,6,c['white']),(0.66,0.10,0.6,-1.3,6,c['accent']))
        for fx,fy,vx,vy,size,color in shard_specs:
            cx=fx*W;cy=fy*H
            item=canvas.create_polygon(cx,cy-size*0.6,cx+size,cy+size*0.5,cx-size*0.8,cy+size*0.6,
                                       fill=color,outline='',tags=('trShard',))
            info['shards'].append({'item':item,'vx':vx,'vy':vy})
        # ---- HUD chips for the custom photo theme ----
        if custom_ok:
            canvas.create_polygon(24,20,330,20,342,32,342,48,24,48,fill='#08111b',outline=c['accent2'],width=1,tags=('trBanner',))
            canvas.create_text(38,34,text='CROW // SYSTEM SHIFT',anchor='w',fill=c['accent2'],font=(L,10,'bold'),tags=('trBanner',))
            canvas.create_polygon(W-300,20,W-24,20,W-24,48,W-312,48,W-324,36,fill='#08111b',outline=c['accent'],width=1,tags=('trBanner',))
            canvas.create_text(W-38,34,text='MECHA FRAME  //  CUSTOM',anchor='e',fill=c['accent'],font=(L,10,'bold'),tags=('trBanner',))
        # ---- cut-in title banner (opaque dark panel, pure white bold text) ----
        code=('SECTOR %02d'%(STAGE_STEPS[stage][1]+1)) if stage in STAGE_STEPS else ('HOME' if stage=='intro' else 'NEXT')
        stage_name=(stage or '').upper().replace('_',' ')
        x0=50;x1=W-50
        font,lines=self._title_layout(title,W-206)
        line_h=font.metrics('linespace');n=len(lines)
        bh=84+n*line_h;cy=H*0.50;by0=cy-bh/2;by1=cy+bh/2
        info['title_font']=font
        canvas.create_polygon(x0+28,by0+8,x1+8,by0+8,x1-14,by1+8,x0+8,by1+8,fill='#03070c',outline='',tags=('trBanner',))
        canvas.create_polygon(x0+22,by0,x1,by0,x1-22,by1,x0,by1,fill='#08111c',outline=c['accent'],width=2,tags=('trBanner',))
        canvas.create_polygon(x0,by1,x0+10,by1,x0+32,by0,x0+22,by0,fill=c['accent'],outline='',tags=('trBanner',))
        canvas.create_text(x0+48,by0+15,text=f'SYSTEM SHIFT  //  {code}  //  {stage_name}',anchor='w',fill=c['accent2'],
                           font=(L,9,'bold'),tags=('trBanner',))
        ty=by0+36
        for idx,line in enumerate(lines):
            yy=ty+idx*line_h
            canvas.create_text(x0+49,yy+2,text=line,anchor='nw',fill='#000000',font=font,tags=('trBanner',))
            canvas.create_text(x0+48,yy,text=line,anchor='nw',fill='#ffffff',font=font,tags=('trBanner',))
        canvas.create_text(x0+48,by1-22,text='MECHA DEPLOY SYSTEM  //  正在进入下一阶段',anchor='w',fill=c['sub'],
                           font=(Y,9),tags=('trBanner',))
        canvas.create_text(x1-28,cy,text='>>',anchor='e',fill=c['accent'],font=(L,26,'bold'),tags=('trBanner',))
        self._trans_info=info

    def _step_transition(self,token):
        if token!=self._trans_token:return
        info=getattr(self,'_trans_info',None);canvas=getattr(self,'_fx_canvas',None)
        if info is None or canvas is None:
            self._end_transition(token);return
        try:
            i=info['frame'];last=info['frames']-1;t=min(1.0,i/last)
            W=info['W'];H=info['H'];ease=1-(1-t)**3
            if info['kind']=='custom':
                n=len(info['strips']) or 1
                span=max(0.5,1-(n-1)*0.03)
                for idx,strip in enumerate(info['strips']):
                    local=max(0.0,min(1.0,(t-idx*0.03)/span))
                    e=1-(1-local)**3
                    target=(-H*1.06 if idx%2==0 else H*1.06)*e
                    delta=target-strip['last'];strip['last']=target
                    if delta:canvas.move(strip['tag'],0,delta)
            else:
                d=ease-info['last_ease'];info['last_ease']=ease
                if d:
                    canvas.move('trA',-W*0.62*d,-H*0.92*d)
                    canvas.move('trB',W*0.62*d,H*0.92*d)
            # banner cut-in slides off to the left
            bt=max(0.0,min(1.0,(t-0.14)/0.42));be=bt*bt*(3-2*bt)
            target=-W*0.98*be
            bd=target-info['banner_dx'];info['banner_dx']=target
            if bd:canvas.move('trBanner',bd,0)
            if bt>=1.0:canvas.delete('trBanner')
            # main slash thins out
            k=max(0.0,1-t/0.5)
            if k<=0:
                canvas.delete('trSlash')
            else:
                for item,base in info['slash']:
                    canvas.itemconfigure(item,width=max(1,int(round(base*k))))
            # cut lines sweep and leave
            for cut in info['cuts']:
                if i<=cut['die']:canvas.move(cut['tag'],cut['vx'],cut['vy'])
                elif not cut['gone']:
                    canvas.delete(cut['tag']);cut['gone']=True
            # shards fly out
            if t<0.8:
                for shard in info['shards']:
                    canvas.move(shard['item'],shard['vx']*W*0.016,shard['vy']*H*0.022)
            elif not info.get('shards_gone'):
                canvas.delete('trShard');info['shards_gone']=True
            if i>=last:
                self._end_transition(token);return
            info['frame']=i+1
            self._trans_after=self.root.after(15,lambda:self._step_transition(token))
        except tk.TclError:
            self._end_transition(token)
        except Exception:
            self._end_transition(token)

    def transition_settings(self):
        if getattr(self,'_transition_active',False):return
        if self._bg_dialog and self._bg_dialog.window.winfo_exists():
            self._bg_dialog.window.lift();return
        self._bg_dialog=BackgroundDialog(self.root,self.theme_key,self.custom_background,self._apply_theme)

    def _apply_theme(self,key,custom=''):
        if key=='custom':
            if not custom or not Path(custom).is_file():return
            self.theme_key='custom';self.custom_background=custom
        elif key in THEMES:
            self.theme_key=key
        else:return
        self._save_ui_settings()
        self.status.set('页面切换背景已切换为：'+THEMES[self.theme_key]['name']+'。切换页面时会显示新背景。')
        try:self.root.after(80,self._play_demo_transition)
        except tk.TclError:pass

    def intro(self):
        self.screen('intro','CROW 安装助手','',
                    '用 iLoader 安装',self.start)
        self.progress['value']=0
        self.status.set('SYSTEM READY  //  可直接查看教程或只读检查账号；向导不会要求输入证书、Apple 密码或验证码。')
        strip=tk.Canvas(self.extra,bg=HOME_BG,height=62,highlightthickness=0,bd=0,cursor='hand2')
        strip.pack(fill='x',pady=(0,6))
        self.device_canvas=strip
        strip.bind('<Configure>',self._draw_device_panel)
        strip.bind('<Button-1>',self._device_panel_click)
        canvas=tk.Canvas(self.extra,bg=HOME_BG,highlightthickness=0,bd=0)
        canvas.pack(fill='both',expand=True)
        self.home_canvas=canvas
        self.home_panels={}
        self.home_actions={
            'act_primary':self.start,
            'act_external':lambda:self.start(external=True),
            'act_renew':self.renew_options,
            'act_dir':self.choose_directory,
            'act_sign':lambda:self.show_book('sign'),
            'act_access':lambda:self.show_book('access'),
            'act_account':lambda:self.show_book('account'),
            'act_check':lambda:self.show_book('check'),
            'act_backup':self.show_account_backup,
            'act_bridge':self.open_save_bridge,
            'link_manual':self.user_manual,
            'link_book':lambda:self.show_book('sign'),
            'link_bg':self.transition_settings,
            'link_update':self.show_update_dialog,
            'link_bili':self.creator_support,
        }
        self._home_bind()
        canvas.bind('<Configure>',self._draw_home)
        canvas.after_idle(self._draw_home)
        self._draw_device_panel()
        if getattr(self,'_auto_probe_enabled',False):self._schedule_device_tick(300)

    def _nav_locked(self):
        """True while a step is running or a transition is playing: no mode/directory/page changes."""
        return bool(getattr(self,'busy',False) or getattr(self,'_transition_active',False))

    def choose_directory(self):
        if self._nav_locked():return False
        base=Path(self.session.directory)
        value=filedialog.askdirectory(initialdir=str(base if base.is_dir() else base.parent),
            title='选择已解压的完整版目录，或其中的 game-files 文件夹',mustexist=True,parent=self.root)
        if not value:return False
        self.session.change_directory(str(core.locate_game_files(value)))
        self.status.set('游戏文件目录已选好。请选择安装方式，向导会先校验文件。')
        return True

    def renew_options(self):
        if self._nav_locked():return
        self.screen('renew_options','怎么给原游戏续签？',
                    '用 iLoader 装的游戏，优先选「电脑续签」。先备份角色，保留原游戏。\n'
                    '① 电脑续签：用原苹果账户和原应用标识覆盖安装。只核对游戏和账号，不重复导入资源。\n'
                    '② 手机续签：需要已经装好本地连接工具「猫咪」（LocalDevVPN）。\n'
                    '猫咪已从苹果商店下架。以前下载过的可以去已购项目尝试恢复。没装好就用电脑续签。\n'
                    '③ 用全能签装的游戏，请在全能签中核对证书有效期，用原签名身份和原标识续签。',
                    '电脑续签',lambda:self.start(pc_renew=True))
        self.small('手机续签（已安装猫咪）',lambda:self.start(True))
        self.small('全能签说明',lambda:self.show_book('sign'))
        self.small('查看猫咪开发者说明',lambda:webbrowser.open(VPN_PROJECT))
        self.status.set('找不到原账号、签名身份或完整标识时请先停下。不要卸载。')

    def start(self,renew_only=False,external=False,pc_renew=False):
        # First choice wins: while a step runs or a page transition plays, further
        # mode / directory / renew clicks must not change anything (no double-start).
        if self._nav_locked():return
        if sum(map(bool,(renew_only,external,pc_renew)))>1:
            raise core.SetupError('请返回首页，只选择一种安装或续签方式。')
        if getattr(self,'compact',False) and not (Path(self.session.directory)/core.GAME_IPA).is_file():
            if not self.choose_directory():return
        self.renew_only=renew_only
        self.pc_renew=pc_renew
        self.session.set_external(external)
        def action(c):
            core.prepare_local_files(c)
            if not external:
                for key in ['iloader_runtime','iloader','sidestore']:core.verified_tool(c,key)
            return platform_tools.inspect()
        self.run('检查游戏与电脑组件',action,self.components)

    def components(self,result):
        self.session.files_ready=True
        if not result['platform_supported']:raise core.SetupError('此包适用于 Windows 10/11 的 x64 电脑。')
        missing=[]
        if not result['apple_driver_present']:missing.append(('apple','安装 Apple 设备驱动'))
        if not self.session.external_signing and not result['webview_present']:missing.append(('webview','安装 iLoader 所需的运行组件'))
        if missing:
            key,label=missing[0]
            self.screen('components','还差一个电脑组件，可从完整版安装',
                        '点击下面的大按钮，会打开官方完整安装器。\n在弹出的安装窗口按提示安装；Windows 授权和协议请亲自确认。\n'
                        '看到“完成”后回到这里，点击“安装完成，重新检查”。如果要求重启，先重启电脑。',label,
                        lambda:self.run('校验并打开官方安装器',lambda c:platform_tools.launch_component(c,key),lambda _:self.status.set('请在弹出的官方安装器中完成安装，再回到这里重新检查。')))
            self.small('安装完成，重新检查',lambda:self.components(platform_tools.inspect()))
            self.small('运行库修复工具',lambda:self.run('打开 VC 运行组件安装器',lambda c:platform_tools.launch_component(c,'vcruntime'),lambda _:None))
        else:self.connect_screen(True)

    def connect_screen(self,auto=False):
        self.screen('connect','2 / 6  用数据线连接并解锁 iPhone 或 iPad',
                    '把设备接到电脑，解锁并停在主屏幕。出现“信任此电脑”时，在设备上点信任并输入锁屏密码。\n'
                    '点击下面的按钮，程序会自动找设备并读取需要的应用信息。\n如果有多台设备，会让你先选自己的那一台。',
                    '我已连接并解锁，检测设备',self.scan)
        panel=tk.Canvas(self.extra,bg=BG,height=172,highlightthickness=0,bd=0,cursor='hand2')
        panel.pack(fill='x',pady=(2,6))
        self.device_check_canvas=panel
        panel.bind('<Configure>',self._draw_device_check)
        panel.bind('<Button-1>',self._device_panel_click)
        self._draw_device_check()
        self.small('启动连接服务（需管理员确认）',lambda:self.run('请求启动 Apple 连接服务',lambda c:platform_tools.request_start_apple_service(),
                   lambda _:self.status.set('请亲自完成 Windows 管理员确认；之后点击检测设备。请求已发出，不代表服务已启动。')))
        if getattr(self,'_auto_probe_enabled',False):self._schedule_device_tick(260)
        if auto:self.root.after(250,lambda:self.scan(True) if self.stage=='connect' and not self.busy else None)

    def use_selected_device(self,rows):
        index=self.device_box.current()
        if not 0<=index<len(rows):
            raise core.SetupError('请先在下面的列表里选择你自己的那台设备，再点「使用所选设备」。')
        self.read_device(rows[index])

    def scan(self,quiet=False):
        def done(rows):
            if not rows:
                if quiet:self.status.set('文件和组件已就绪。现在连接、解锁设备并信任此电脑，再点击检测设备。');return
                raise core.SetupError('还没检测到 iPhone 或 iPad。请检查数据线是否支持传输、设备是否解锁和信任，必要时打开随包 iTunes 完成连接提示。')
            if len(rows)==1:self.read_device(rows[0]);return
            self.screen('connect','选你自己的设备',
                        '电脑上连着多台设备。请点下面的下拉框，选你自己的那一台，再点「使用所选设备」。',
                        '使用所选设备',lambda:self.use_selected_device(rows))
            self.device_box=ttk.Combobox(self.extra,state='readonly',values=['设备 '+str(i+1)+'（编号末尾 '+s[-4:]+'）' for i,s in enumerate(rows)])
            self.device_box.pack(fill='x',pady=(2,6))
            ttk.Label(self.extra,text='提示：先看列表里的选项，确认选中的是你现在要安装的那台设备。',foreground=BODY).pack(anchor='w')
        self.run('寻找 USB 设备',lambda c:asyncio.run(device.devices()),done)

    def read_device(self,serial):
        self.session.select(serial)
        self.run('读取设备与游戏信息',lambda c:asyncio.run(device.inspect_device(serial)),self.choose)

    def choose(self,result):
        self.snapshot=result;games=game_choices(result,self.session.external_signing);self.before={r['CFBundleIdentifier'] for r in games}
        overview=result.get('overview') if isinstance(result,dict) else None
        if isinstance(overview,dict):
            # The manual read is authoritative for this screen; invalidate any probe
            # still in flight so a late answer cannot replace what we are about to show.
            self._device_probe_seq=getattr(self,'_device_probe_seq',0)+1
            self.device_state={'state':'connected',**overview}
        self.screen('choose','已找到：'+str(result['name'])+'（iOS/iPadOS '+str(result['os'])+'）',
                    '请确认这是你自己的设备。\n'+(('还没检测到全能签安装的游戏。请核对应用标识，或点「全能签与账号指南」查看安装步骤。'
                    if self.session.external_signing else
                    '还没检测到可续签的游戏，请核对原应用标识。' if self.renew_only or self.pc_renew else
                    '首次安装时可能没有旧游戏可以选择。已有角色却找不到时，请先返回首页检查账号。') if not games else
                    ('请选择全能签已安装的目标游戏。只核验并导入资源，不会重新签名；若有多个，请明确选择。' if self.session.external_signing else
                     '检测到已有侧载游戏，会先备份账号再覆盖；不会先卸载。若有多个，请选要保留的那个。')),
                    '使用这台设备，继续',self.confirm_device)
        strip=tk.Canvas(self.extra,bg=BG,height=54,highlightthickness=0,bd=0,cursor='hand2')
        strip.pack(fill='x',pady=(0,6))
        self.device_strip_canvas=strip
        strip.bind('<Configure>',self._draw_device_strip)
        strip.bind('<Button-1>',self._device_panel_click)
        self._draw_device_strip()
        self.choice_games=games
        if games:
            values=[onboarding.choice_label(r) for r in games]
            self.game_box=ttk.Combobox(self.extra,state='readonly',values=values,style='Dark.TCombobox');self.game_box.pack(fill='x',pady=(4,8))
            self.game_hint=tk.StringVar(value='有多份游戏时，请核对版本与完整标识，不要只看名称。')
            hint=ttk.Label(self.extra,textvariable=self.game_hint,wraplength=810,foreground=BODY)
            hint.pack(anchor='w')
            hint.bind('<Configure>',lambda e,hint=hint:hint.configure(wraplength=max(260,e.width-8)))
            def selection(_=None):
                index=self.game_box.current()
                if index<0:return
                selected=games[index]
                match='匹配随包版本' if onboarding.compatible(selected,core.load_manifest()) else '版本或构建号不匹配'
                self.game_hint.set(f'{match}   ·   {onboarding.sharing_hint(selected)}\n应用标识  '+selected['CFBundleIdentifier'])
            self.game_box.bind('<<ComboboxSelected>>',selection)
            if len(games)==1:
                self.game_box.current(0)
                selection()
        self.small('重新检测设备',self.connect_screen)
        self.small('开启文件访问',lambda:self.show_book('access'))

    def confirm_device(self):
        game=''
        # Use the very profile the strip/details window is showing so the confirmation
        # can never disagree with what the user is looking at.
        overview=None
        state=getattr(self,'device_state',None)
        if isinstance(state,dict) and state.get('state')=='connected' and state.get('product_type'):
            overview=state
        elif isinstance(getattr(self,'snapshot',None),dict):
            candidate=self.snapshot.get('overview')
            if isinstance(candidate,dict):overview=candidate
        if isinstance(overview,dict):
            ev=device.evaluate_device(overview,self._manifest_cached())
            if ev['overall']=='fail':
                bad=[f"· {c['label']}：{c['value']}（要求 {c['need']}，{c['status']}）" for c in ev['checks'] if c['level']=='fail']
                if not messagebox.askyesno('设备配置或空间不足',
                    '检测结果：'+ev['verdict']+'。\n\n'+'\n'.join(bad)+'\n\n继续安装可能会失败或中途空间不足。仍要继续吗？',
                    default=messagebox.NO,parent=self.root):return
            elif ev['storage']['level']=='warn':
                if not messagebox.askyesno('储存空间偏紧',
                    f"手机当前可用 {ev['storage']['free_bytes']/device.GIB:.1f} GB，够下载安装，但建议预留 {ev['storage']['rec_free_bytes']/device.GIB:.0f} GB 更稳妥。\n\n仍要继续吗？",
                    default=messagebox.YES,parent=self.root):return
        if self.choice_games:
            index=self.game_box.current()
            if index<0:raise core.SetupError('请先选择要保留账号的那一个游戏。')
            game=self.choice_games[index]['CFBundleIdentifier']
            if self.session.external_signing and not messagebox.askyesno('确认资源导入目标',
                    '只向所选应用导入资源，请核对完整标识：\n\n'+game+'\n\n确认这是全能签已安装的目标游戏吗？',parent=self.root):return
        if getattr(self,'pc_renew',False) and not game:
            raise core.SetupError('电脑续签必须先选中原游戏。请核对设备和完整应用标识，保留原游戏。')
        if getattr(self,'renew_only',False) and self.snapshot.get('local_vpn_installed') is not True:
            raise core.SetupError(VPN_MISSING)
        self.session.select(self.session.serial,game)
        if self.session.external_signing:
            if not game:raise core.SetupError('尚未找到全能签安装的游戏。请保留 com.netease.g93na 原标识或其侧载后缀；改成其他标识时请按手动资源说明导入。')
            self.verify_game()
            return
        if self.renew_only:
            self.session.need_game()
            def verified(_):
                self.session.installation_verified=True
                self.renew_start()
            self.run('核对已有游戏与资源',lambda c:(asyncio.run(device.verify_install(c,self.session.serial,game)),asyncio.run(device.verify_assets_present(c,self.session.serial,game))),verified)
        else:self.open_sign_game()

    def clipboard(self,path):
        self.root.clipboard_clear();self.root.clipboard_append(str(path));self.root.update_idletasks()

    def loader_launched(self):
        log=getattr(self,'log',None)
        if log is not None:self.append(f'iLoader {core.current_loader_version()} 已启动')
        self.show_notice(f'iLoader {core.current_loader_version()} 已打开。'+ILOADER_LOGIN_TIP)

    def open_loader(self,ipa=None):
        context=self.context()
        if self.loader_temp_parent is None:
            if self.loader_process is not None and self.loader_process.poll() is None:
                self.status.set(f'iLoader {core.current_loader_version()} 已打开，请切回已有窗口。')
                self.loader_launched()
                return
            self.loader_process=platform_tools.launch_loader(context)
        else:
            if self.loader_temp_process is not None and self.loader_temp_process.poll() is None:
                self.status.set('iLoader 已打开，请切回现有窗口。')
                self.loader_launched()
                return
            self.loader_temp_process=platform_tools.launch_loader(
                context,self.loader_temp_parent,ipa_bytes=ipa.stat().st_size if ipa else None)
        self.loader_launched()

    def choose_loader_temp(self,ipa):
        if self.loader_temp_process is not None and self.loader_temp_process.poll() is None:
            raise core.SetupError('iLoader 仍在运行，请先完全退出，再重新选择临时目录。')
        if not messagebox.askokcancel('iLoader 提示磁盘空间不足（错误 112）',
            '解包要用 Windows 临时盘的空间。即使 IPA 放在别的盘，原来的临时盘也可能已满。\n'
            '请先退出 iLoader，包括通知区域里的窗口。接下来选一个有足够空间的本机盘目录，'
            '这款游戏建议预留约 12 GB。\n'
            '新开的 iLoader 会使用这个临时位置，可能需要重新登录；此设置只用于当前向导。'):
            return
        parent=filedialog.askdirectory(title='选择 iLoader 临时文件目录',mustexist=True)
        if not parent:return
        self.loader_temp_process=platform_tools.launch_loader(self.context(),parent,ipa_bytes=ipa.stat().st_size)
        self.loader_temp_parent=parent
        self.clipboard(ipa)
        self.loader_launched()
        self.status.set('已用所选临时盘打开 iLoader，并重新复制了 IPA 路径。请导入同一个 IPA 重试。')

    def open_sign_game(self):
        renewing=getattr(self,'pc_renew',False)
        if renewing:self.session.need_game()
        def action(c):
            ipa=c.verify(c.manifest['compatible'])
            if self.session.game:
                saved=asyncio.run(device.backup_before_install(c,self.session.serial,self.session.game))
                if renewing and (not isinstance(saved,dict) or saved.get('present') is not True):
                    raise core.SetupError('未找到原账号文件，已停止电脑续签。请先检查账号和备份，保留原游戏。')
            core.verified_tool(c,'iloader_runtime')
            return ipa
        def ready(ipa):
            existing=bool(self.session.game)
            self.screen('sign','电脑续签  /  用 iLoader '+core.current_loader_version()+' 覆盖安装' if renewing else '3 / 6  在 iLoader '+core.current_loader_version()+' 中安装游戏',
                        ('① 在 iLoader 登录原苹果账户，完成验证。选择同一台设备。\n' if existing else
                         '① 在 iLoader 亲自登录自己的苹果账户，完成验证。选择同一台设备。\n')+
                        '② 点「导入安装包（Import IPA）」，在文件名框按 Ctrl+V 粘贴路径，再点打开。\n'
                        +('③ 保持原来的完整应用标识（包括后缀），不要先卸载。原标识为\n'+self.session.game+'\n' if existing else
                          '③ 保持默认应用标识，不要开启多开。\n')+
                        '等 iLoader 明确显示安装成功，再回到本窗口点下方按钮，检查设备上的游戏。\n'
                        '提示：'+core.LOGIN_HINT_SHORT+' 启动后会显示黄色提醒。',
                        'iLoader 已显示安装成功，检查并继续',self.verify_game)
            self.small('重新复制游戏路径',lambda:self.clipboard(ipa))
            self.small('重新打开 iLoader',lambda:self.open_loader(ipa))
            self.small('空间不足 / 错误 112',lambda:self.choose_loader_temp(ipa))
            self.small('已用全能签安装，改走资源导入',self.external_resources)
            self.clipboard(ipa);self.open_loader(ipa)
        self.run('核对游戏并备份已有账号',action,ready)

    def external_resources(self):
        if self.busy:return
        self.pc_renew=self.renew_only=False
        self.session.set_external(True)
        self.run('读取全能签安装的游戏',lambda c:asyncio.run(device.inspect_device(self.session.serial)),self.choose)

    def verify_game(self):
        def action(c):
            snapshot=asyncio.run(device.inspect_device(self.session.serial))
            bundle=choose_installed_game(snapshot,self.before,self.session.game,c.manifest,self.session.external_signing)
            if getattr(self,'pc_renew',False):
                asyncio.run(device.verify_install(c,self.session.serial,bundle,require_backup=True))
            else:
                asyncio.run(device.verify_install(c,self.session.serial,bundle))
            if self.session.external_signing:asyncio.run(device.backup_before_install(c,self.session.serial,bundle))
            return bundle
        def done(bundle):
            self.session.select(self.session.serial,bundle);self.session.installation_verified=True
            if getattr(self,'pc_renew',False):
                self.screen('pc_verified','已核对原应用和账号文件',
                            '请在 iLoader 里确认这次覆盖安装显示成功。向导不能检查新的签名到期日。\n'
                            '打开游戏，检查角色昵称、编号和模型。游戏正常就不用再导资源。\n'
                            '角色不同请停下，保留原件和电脑备份。免费签名通常为 7 天，请在到期前续签。',
                            '回到首页',self.home_screen)
                self.small('仅资源缺失时，查看导入步骤',self.init_screen)
                self.status.set('未重新导入资源。请在设备上确认角色和签名有效期。')
                return
            self.init_screen()
        self.run('自动验证刚安装的游戏',action,done)

    def init_screen(self):
        self.screen('init','4 / 6  现在在设备上打开游戏一次，再划掉它',
                    '如提示开发者模式：设置 → 隐私与安全性 → 开发者模式，按提示重启并开启。\n'
                    '如提示未受信任：设置 → 通用 → VPN 与设备管理 → 你的开发者账户 → 信任。\n'
                    '能打开游戏后，看到初始画面即可，先不要创建角色。\n'
                    '游戏内扩展包下载失败时，继续用本包离线资源导入，不必等待旧下载服务。\n'
                    '进入多任务卡片界面，把游戏卡片向上划走。只回主屏幕不算彻底关闭。',
                    '我已打开一次并划掉游戏，自动导入资源',self.resources)

    def resources(self):
        self.session.game_closed_confirmed=True;self.session.need_resource_write()
        self.screen('resources','5 / 6  正在准备导入资源',
                    '请让设备保持解锁，数据线别拔，游戏先别打开。\n'
                    '程序会备份账号、导入 24 项资源，再逐项读回检查；旧资源会保留。\n'
                    '需要一点时间，等最后的完成提示，不要只看某次进度到了 100%。',
                    '我已再次退出游戏，重试导入资源',self.resources)
        self.small('恢复中断前的资源目录',self.recover_resources)
        def done(_):
            self.session.resources_completed=True
            self.screen('game_ready','6 / 6  资源已导入，现在到设备上进游戏',
                        '现在可以打开游戏。在线选择 Crow / Crows，等待资源检查后进入大厅。\n'
                        '打开机甲或驾驶员页面，确认可以显示 3D 模型。\n'+
                        ('全能签证书的有效期和续签请在原签名工具中确认。' if self.session.external_signing else
                         '免费签名通常为 7 天。请在到期前用电脑续签，或查看手机续签条件。'),
                        '已进大厅且 3D 正常，完成',
                        self.external_finish if self.session.external_signing else self.manual_finish)
        self.run('自动导入并读回校验资源',lambda c:asyncio.run(device.install_resources(c,self.session.serial,self.session.game)),done)

    def external_finish(self):
        if not self.session.resources_completed:raise core.SetupError('请先完成资源读回校验。')
        self.screen('external_finish','全能签安装路径：资源导入已完成',
                    '已完成 24 项资源读回校验。签名有效期、证书撤销及续签由原签名工具处理。\n'
                    '请保留当前游戏、原应用标识和账号备份；此路径不配置 SideStore 七天续签。',
                    '回到首页',self.home_screen)

    def recover_resources(self):
        if self.busy:return
        self.session.need_game()
        if not self.session.installation_verified:raise core.SetupError('请先验证原设备和原游戏，再恢复中断的资源。')
        if not messagebox.askyesno('先彻底关闭游戏','请先在设备的多任务界面划掉游戏。\n此操作只会在当前 extend 缺失且本机记录匹配时恢复旧资源，保留新暂存目录。\n\n确认游戏已关闭，要检查并恢复吗？',parent=self.root):return
        self.run('检查并恢复中断前的资源目录',lambda c:asyncio.run(device.recover_activation(c,self.session.serial,self.session.game)),lambda _:self.init_screen())

    def manual_finish(self):
        self.screen('manual_finish','本次游戏安装已完成',
                    '免费签名通常为 7 天。到期前点首页「只配置续签」→「电脑续签」。\n'
                    '仍用同一苹果账户和原应用标识覆盖安装，不要先卸载游戏。\n'
                    '只有已装本地连接工具「猫咪」（LocalDevVPN）的玩家才能继续本向导的手机续签。',
                    '回到首页',self.home_screen)
        self.small('配置手机续签（已安装猫咪）',self.renew_start)

    def renew_start(self):
        self.session.need_game()
        if not self.session.installation_verified:
            raise core.SetupError('请先验证设备上的游戏，再准备续签。')
        def action(c):
            asyncio.run(device.backup_before_install(c,self.session.serial,self.session.game))
            return asyncio.run(device.inspect_device(self.session.serial))
        self.run('备份当前游戏账号并检查续签工具',action,self.store_status)

    def store_status(self,snapshot,expected_store=''):
        if snapshot.get('local_vpn_installed') is not True:raise core.SetupError(VPN_MISSING)
        stores=[r for r in snapshot['apps'] if r['CFBundleIdentifier'].startswith(core.STORE_PREFIX+'.')]
        if len(stores)>1:raise core.SetupError('发现多个 SideStore，请先确认要使用的那个，不自动覆盖或猜选。')
        if expected_store and (not stores or stores[0]['CFBundleIdentifier'] != expected_store):
            raise core.SetupError('没有找到原应用标识的 SideStore。请确认使用了原 Apple 账户和应用标识；先保留游戏和配对文件。')
        self.session.reset_renewal()
        if stores:
            self.session.store=stores[0]['CFBundleIdentifier'];self.pair_screen();return
        self.session.store=''
        self.store_install_screen()

    def store_install_screen(self,repair=False):
        path=core.verified_tool(self.context(),'sidestore')
        expected_store=self.session.store if repair else ''
        self.screen('store_install','续签 1 / 6  '+('覆盖修复 SideStore' if repair else '安装随包的 SideStore'),
                    ('用随包的 iLoader '+core.current_loader_version()+' 和同一 Apple 账户，保持原有应用标识覆盖 SideStore。\n'
                     '保留当前游戏及配对文件。等 iLoader 明确显示安装成功，再检查配对并重新测试刷新。\n' if repair else
                     '安装文件已经带在包里，不用从 GitHub 下载。\n'
                     '点下面按钮打开 iLoader，再用同一个 Apple 账户导入本地 IPA。\n')+
                    '路径会自动复制：点 Import IPA，在文件名框 Ctrl+V，按提示安装。',
                    '打开 iLoader，复制 SideStore 安装路径',lambda:self.launch_store(path))
        self.small('已经安装成功，自动检查',lambda:self.check_store(expected_store))
        self.small('空间不足 / 错误 112',lambda:self.choose_loader_temp(path))

    def launch_store(self,path):
        self.clipboard(path);self.open_loader(path)
        self.status.set('请在 iLoader 导入已复制的 SideStore IPA；安装成功后点右侧“已经安装成功，自动检查”。')

    def check_store(self,expected_store=''):
        self.run('检查 SideStore',lambda c:asyncio.run(device.inspect_device(self.session.serial)),
                 lambda snapshot:self.store_status(snapshot,expected_store))

    def pair_screen(self):
        self.screen('store_pair','续签 2 / 6  自动准备远程配对文件',
                    '先点击大按钮，程序会从已连接设备的 SideStore 容器读取现有文件，检查格式并核对回读结果。\n'
                    '如果还没有：先在 iLoader 选中与向导相同的 iPhone 或 iPad。再点“管理配对文件 / Manage Pairing File”，\n'
                    '找到 SideStore，点它旁边的“放置 / Place”，然后回来再点大按钮。\n'
                    '配对是否对应该设备，要等后面 SideStore 实际刷新成功才能确认。只使用自己的配对文件，原密钥留在设备上。',
                    '检查并自动准备配对文件',self.pair)
        self.small('打开 iLoader 放置配对文件',self.open_loader)

    def pair(self):
        self.run('准备并读回核对远程配对文件',lambda c:asyncio.run(device.prepare_pairing(c,self.session.serial,self.session.store)),lambda _:self.vpn_screen())

    def vpn_screen(self):
        self.screen('vpn','续签 3 / 6  连接已装好的「猫咪」（LocalDevVPN）',
                    '连接无线网络（Wi-Fi），打开已安装的本地连接工具「猫咪」。\n'
                    '点「连接（Connect）」。按系统提示亲自允许添加虚拟专用网络（VPN）。\n'
                    '向导只能检测是否安装。请自己核对连接状态。\n'
                    '猫咪已从苹果商店下架。无法使用时，点「返回首页」→「只配置续签」→「电脑续签」。',
                    '我已点连接，检查并继续',self.check_vpn)
        self.small('查看猫咪开发者说明',lambda:webbrowser.open(VPN_PROJECT))

    def check_vpn(self):
        def done(snapshot):
            if snapshot.get('local_vpn_installed') is not True:raise core.SetupError(VPN_MISSING)
            self.store_login()
        self.run('检查设备是否安装了 LocalDevVPN',lambda c:asyncio.run(device.inspect_device(self.session.serial)),done)

    def store_login(self):
        self.screen('store_login','续签 4 / 6  在设备上让 SideStore 自己刷新成功一次',
                    '① 打开 SideStore，按提示信任开发者。\n'
                    '② Settings → Pairing File Management，长按 Remote Pairing File → Import / Replace，\n'
                    '选“我的 iPhone／我的 iPad → SideStore → RemotePairing-Only.mobiledevicepairing”，设为 Preferred，彻底关闭后重开。\n'
                    '③ 保持 Wi-Fi 和 LocalDevVPN，用签名游戏的同一个 Apple 账户登录 SideStore。\n'
                    '④ My Apps → 点 SideStore 右侧的天数。等它完成刷新并重新打开，确认没有错误。',
                    'SideStore 已刷新成功，自动复制游戏 IPA',self.copy_store_ipa)
        self.small('登录或配对出错怎么办',lambda:messagebox.showinfo('先保留错误，不要卸载游戏',
            '登录 -80045：本次旧流程曾通过关闭 On-Device Anisette、选择 SideStore (New)、关闭 Auto Rotation，\n'
            'Reset adi.pb 时取消 Keep Headers，彻底关闭后重开解决。新版本可能不同，请保留错误再确认。\n\n'
            'Pairing Required：确认导入了本机纯 RP 文件、选为 Preferred，并保持 LocalDevVPN 连接。\n'
            '看到原来的 7 DAYS 不等于已经刷新成功。'))
        self.small('闪退 / 空间不足',self.store_install_help)
        self.small('覆盖修复 SideStore',lambda:self.store_install_screen(repair=True))

    def store_install_help(self):
        messagebox.showinfo('SideStore 安装或刷新排查',STORE_INSTALL_HELP)

    def copy_store_ipa(self):
        self.session.reset_renewal()
        self.session.store_self_refresh_confirmed=True;self.session.need_store_write()
        def done(_):
            self.session.store_ipa_completed=True
            self.screen('store_import','续签 5 / 6  在 SideStore 接管游戏',
                        '游戏 IPA 已通过 USB 复制并读回校验，不用重新下载。\n'
                        '在 SideStore → My Apps → 左上角“＋” → 浏览 → 我的 iPhone／我的 iPad → SideStore，\n'
                        '选择 SMC-Crow-Offline-SideStore.ipa，保持原应用标识和同一 Apple 账户，覆盖安装。\n'
                        '不要先卸载游戏。等 SideStore 的 My Apps 出现游戏，并确认没有安装错误。',
                        'SideStore 已装入游戏，自动核对账号和资源',self.verify_migration)
            self.small('闪退 / 空间不足',self.store_install_help)
            self.small('覆盖修复 SideStore',lambda:self.store_install_screen(repair=True))
        self.run('复制游戏到 SideStore 并完整读回校验',lambda c:asyncio.run(device.stage_sidestore_ipa(c,self.session.serial,self.session.store)),done)

    def verify_migration(self):
        self.session.need_takeover_verification()
        def action(c):
            asyncio.run(device.verify_install(c,self.session.serial,self.session.game))
            return asyncio.run(device.verify_assets_present(c,self.session.serial,self.session.game))
        def done(_):
            self.session.takeover_verified=True
            self.unplug_screen()
        self.run('核对原应用标识、账号摘要及 24 项资源大小',action,done)

    def unplug_screen(self):
        self.screen('unplug','续签 6 / 6  拔线后真正测试一次',
                    '现在拔掉连接电脑的数据线，保持 Wi-Fi 和 LocalDevVPN。\n'
                    '在 SideStore → My Apps 点游戏右侧的天数，等刷新结束，确认没有错误，再打开游戏看看。\n'
                    '请在游戏刷新成功并能打开后，再点下面的按钮。\n'
                    '程序会检查 USB 是否仍连着；刷新及启动结果需要你亲自确认。',
                    '我已拔线且游戏刷新成功，继续',self.check_unplugged)
        self.small('闪退 / 配对异常',self.store_install_help)

    def check_unplugged(self):
        self.session.need_unplugged_check()
        def done(serials):
            if self.session.serial in serials:raise core.SetupError('仍检测到这台设备的 USB 连接。请先拔线，再在 SideStore 测试游戏刷新。')
            self.session.unplug_refresh_confirmed=True
            self.finish()
        self.run('确认数据线已拔掉',lambda c:asyncio.run(device.devices()),done)

    def finish(self):
        self.session.need_unplugged_check()
        if not self.session.unplug_refresh_confirmed:
            raise core.SetupError('请先确认拔线后游戏成功刷新并可以打开。')
        self.screen('finish','当前设置已完成',
                    '游戏和 SideStore 已按本流程检查，拔线刷新及启动结果已由你确认。\n\n'
                    +MANUAL_RENEWAL+'\n\n'
                    '账号备份只在本机；给别人分享原始 ZIP，不要分享私人备份或配对文件。\n'
                    +core.CREDITS,
                    '打开随包教程',self.help)
        self.status.set('可以关闭本窗口。向导没有创建计划任务或后台常驻服务。')
        if getattr(self,'_transition_active',False):self.root.after(520,self.creator_support)
        else:self.creator_support()

    def creator_support(self):
        if messagebox.askyesno('原创 卟啉君 · 支持作者',CREATOR_SUPPORT,
                               default=messagebox.NO,parent=self.root):
            webbrowser.open(CREATOR_PAGE)

    def help(self):
        path=core.package_root()/'docs/从这里开始.txt'
        if path.is_file():os.startfile(path)
        else:messagebox.showinfo('按当前步骤操作','先完成屏幕上的当前一步；遇到错误保留完整提示。')

    def user_manual(self):
        path=core.package_root()/'使用说明.txt'
        if path.is_file():os.startfile(path)
        else:messagebox.showinfo('还没有使用说明','请确认“使用说明.txt”和本程序在同一个文件夹里；也可以直接看「随包说明」。')

    def backups(self):
        path=self.private/'private-backups'
        if path.exists():os.startfile(path)
        else:messagebox.showinfo('还没有账号备份','首次安装前可能还没有游戏账号。生成的备份只会留在本机，不放进分享包。')

    def open_save_bridge(self,parent=None):
        path=save_bridge_page()
        if path is None:
            messagebox.showinfo('还没有存档中转站',
                '请确认「docs\\SMC-Save-Bridge-offline.html」和本程序在同一个文件夹里。\n'
                '它是卟啉君工具箱的离线转换页，用来把 PC / 安卓 / iOS 的账号备份互转。',parent=parent or self.root)
            return False
        try:
            os.startfile(path)
        except OSError:
            webbrowser.open(path.as_uri())
        return True

    # ---------- GitHub update channel (app + iLoader) ----------
    def show_update_dialog(self):
        if getattr(self,'_transition_active',False):
            self.root.after(520,self.show_update_dialog);return
        win=getattr(self,'_update_dialog',None)
        if win is not None and win.window.winfo_exists():
            win.window.lift();win.refresh();return
        self._update_dialog=UpdateDialog(self)

    def _auto_check_updates(self):
        if not getattr(self,'_auto_update_enabled',False):return
        def work():
            import updater
            return updater.check_all_updates()
        def done(result):
            self._update_state=result
            available=[]
            app=result.get('app') or {}
            loader=result.get('iloader') or {}
            if app.get('available'):
                available.append(f"安装器 {app.get('current')} → {app.get('latest')}")
            if loader.get('available'):
                available.append(f"iLoader {loader.get('current')} → {loader.get('latest')}")
            if available:
                self.show_notice('发现新版本：' + '；'.join(available) + '。点右上角「检查更新」下载并安装。')
            elif result.get('errors'):
                # silent on auto-check network problems; the manual dialog will explain
                pass
        def failed(_exc):
            pass
        self._run_background(work, done, failed)

    def _run_background(self, work, on_ok, on_error=None):
        """Run work() off-thread with GC disabled, marshal the result back onto Tk."""
        out=queue.Queue()
        def guarded():
            import gc
            enabled=gc.isenabled();gc.disable()
            try:
                value=work()
            except Exception as exc:
                out.put(('error',exc))
            else:
                out.put(('ok',value))
            finally:
                if enabled:gc.enable()
        threading.Thread(target=guarded,daemon=True).start()
        def pump():
            try:
                status,value=out.get_nowait()
            except queue.Empty:
                self.root.after(120,pump);return
            if status=='ok':
                if on_ok: on_ok(value)
            else:
                if on_error: on_error(value)
        self.root.after(120,pump)

    def support_report(self):
        value={'版本':core.VERSION,'iLoader':core.current_loader_version(),'原创':core.ORIGINAL_AUTHOR,'修改':core.MODIFIERS,
               '当前步骤':self.stage,'错误代号':self.last_error['kind'] if self.last_error else '无',
               '文件已校验':self.session.files_ready,'已选择设备':bool(self.session.serial),
               '游戏安装已验证':self.session.installation_verified,'资源已导入':self.session.resources_completed,
               '已确认SideStore自身刷新':self.session.store_self_refresh_confirmed,'游戏已复制到SideStore':self.session.store_ipa_completed,
               'SideStore接管已核对':self.session.takeover_verified,'已确认拔线后刷新':self.session.unplug_refresh_confirmed}
        self.clipboard(json.dumps(value,ensure_ascii=False,indent=2))
        self.status.set('求助信息已复制，你可以自行粘贴给协助者；未包含账户、设备编号、密钥或备份内容。')

    def cancel(self):
        if self.busy:
            pending=getattr(self,'operation_cancel',None)
            if pending is not None:pending.set()
            if self.active:self.active.cancel.set()
            self.status.set('正在停止，保留旧游戏、资源和备份；当前短事务结束后返回。')

    def close(self):
        first=getattr(self,'first_run_window',None)
        if first is not None:
            try:
                if first.window.winfo_exists():
                    first.try_close()
                    if first.window.winfo_exists():first.window.lift()
                    return
            except tk.TclError:pass
            self.first_run_window=None
        if self.busy:self.cancel();messagebox.showinfo('正在停止','请等当前步骤停止后再关闭。官方组件安装器若还在运行，请在它自己的窗口处理。')
        else:
            self._auto_probe_enabled=False
            self.root.destroy()


class AccountSwitchDialog:
    """User-friendly account backup export/import (account switching) for one selected game."""
    BG='#edf3f7'
    CARD='#ffffff'
    BORDER='#d5e2eb'
    INK='#16324a'
    BODY='#3f5d76'
    NAVY='#102a43'
    DANGER='#a33a2c'

    def __init__(self, guide, auto_scan=True):
        self.guide=guide
        self.manifest=guide._manifest_cached()
        self.rows=[]
        self.serial=''
        self.pending=False
        self.busy_action=''
        # One bound record of the last SUCCESSFUL switch: device + bundle + the
        # pre-switch backup path/sha + the post-switch sha. Undo is only offered
        # while this record still matches the selected game and the files on disk.
        self.last_switch=None
        self.last_export_dir=''
        self.events=queue.Queue()
        win=self.window=tk.Toplevel(guide.root)
        win.title('账号备份与切换 · 原创 '+core.ORIGINAL_AUTHOR+' · 修改 '+core.MODIFIERS)
        win.transient(guide.root)
        win.configure(bg=self.BG)
        sw,sh=win.winfo_screenwidth(),win.winfo_screenheight()
        w,h=min(920,sw-40),min(700,sh-110)
        win.geometry(f'{w}x{h}+{max(0,(sw-w)//2)}+{max(0,(sh-h)//2-18)}')
        win.minsize(min(780,w),min(610,h))
        guide._account_dialog_open=True
        style=ttk.Style(win)
        style.configure('Acct.TButton',padding=(12,7),font=('Microsoft YaHei UI',10),
                        background='#ffffff',foreground=self.INK,bordercolor=self.BORDER,
                        lightcolor='#ffffff',darkcolor='#ffffff')
        style.map('Acct.TButton',background=[('disabled','#eef2f5'),('active','#e7f1f3')],
                  foreground=[('disabled','#8a9aa8')],bordercolor=[('active','#9cc9c5')])
        style.configure('AcctPrimary.TButton',padding=(16,9),font=('Microsoft YaHei UI',11,'bold'),
                        background='#ff7a1a',foreground='#160f07',bordercolor='#ff9a45',
                        lightcolor='#ff7a1a',darkcolor='#ff7a1a')
        style.map('AcctPrimary.TButton',background=[('disabled','#e2cdbc'),('active','#ff9a45')],
                  foreground=[('disabled','#9b8c7f')])
        style.configure('AcctSoft.TButton',padding=(11,6),font=('Microsoft YaHei UI',10),
                        background='#e8f3f2',foreground='#0e494d',bordercolor='#b6d8d4',
                        lightcolor='#e8f3f2',darkcolor='#e8f3f2')
        style.map('AcctSoft.TButton',background=[('disabled','#eef2f5'),('active','#d5ecea')],
                  foreground=[('disabled','#8a9aa8')])
        header=tk.Frame(win,bg=self.NAVY,padx=18,pady=10)
        header.pack(fill='x')
        tk.Label(header,text='▍账号备份与切换',bg=self.NAVY,fg='white',
                 font=('Microsoft YaHei UI',15,'bold')).pack(side='left')
        tk.Label(header,text=core.CREDITS,bg=self.NAVY,fg='#ffd9a8',
                 font=('Microsoft YaHei UI',9,'bold')).pack(side='right')
        bottom=tk.Frame(win,bg=self.BG,padx=16,pady=10)
        bottom.pack(side='bottom',fill='x')
        self.folder_btn=ttk.Button(bottom,text='打开电脑账号备份文件夹',command=self.open_folder,
                                   style='AcctSoft.TButton')
        self.folder_btn.pack(side='left')
        self.bridge_btn=ttk.Button(bottom,text='存档中转站（跨平台转换）',
                                   command=lambda:self.guide.open_save_bridge(parent=self.window),
                                   style='AcctSoft.TButton')
        self.bridge_btn.pack(side='left',padx=(8,0))
        self.close_btn=ttk.Button(bottom,text='关闭',command=self.close,style='Acct.TButton')
        self.close_btn.pack(side='right')
        tk.Label(bottom,text='关闭窗口不会删除任何备份；只有点「确认切换」才会改动手机上的账号。',
                 bg=self.BG,fg='#5b7388',font=('Microsoft YaHei UI',9)).pack(side='right',padx=(0,10))
        body=tk.Frame(win,bg=self.BG,padx=16,pady=8)
        body.pack(fill='both',expand=True)

        def wrap(label,pad=40,minimum=260):
            label.configure(wraplength=max(minimum,w-pad))
            label.bind('<Configure>',lambda e,l=label,p=pad,m=minimum:l.configure(wraplength=max(m,e.width-p)))

        intro=tk.Label(body,text='先用「导出当前账号」把现在的账号保存成备份（就是 smc_login.json，纯 JSON，不做转换）；需要换号时，用「导入备份」直接写入另一个 smc_login.json 即可。导入前会自动把手机上的当前账号备份到电脑，可一键导回。PC / 安卓的备份先点下方「存档中转站」转成 iOS 的 smc_login.json。',
                       bg=self.BG,fg=self.INK,justify='left',anchor='w',
                       font=('Microsoft YaHei UI',10),wraplength=820)
        intro.pack(fill='x',pady=(0,6));wrap(intro,40,280)
        warning=tk.Label(body,text='注意：备份文件包含游戏登录凭据（smc_login.json），请只保存在自己的电脑或 U 盘，不要发给别人，也不要上传网盘或群里。',
                         bg='#fff4dc',fg='#7a4a00',justify='left',anchor='w',padx=10,pady=5,
                         font=('Microsoft YaHei UI',10,'bold'),highlightthickness=1,
                         highlightbackground='#e8cfa0',wraplength=790)
        warning.pack(fill='x',pady=(0,8));wrap(warning,40,280)

        dev=tk.Frame(body,bg=self.CARD,highlightthickness=1,highlightbackground=self.BORDER,padx=14,pady=8)
        dev.pack(fill='x')
        top=tk.Frame(dev,bg=self.CARD)
        top.pack(fill='x')
        tk.Label(top,text='第 1 步  连接手机并选择游戏',bg=self.CARD,fg=self.INK,
                 font=('Microsoft YaHei UI',11,'bold')).pack(side='left')
        self.scan_btn=ttk.Button(top,text='检测设备',command=self.scan,style='AcctSoft.TButton')
        self.scan_btn.pack(side='right')
        row=tk.Frame(dev,bg=self.CARD)
        row.pack(fill='x',pady=(6,2))
        self.choice=ttk.Combobox(row,state='disabled',values=(),font=('Microsoft YaHei UI',10))
        self.choice.pack(side='left',fill='x',expand=True)
        self.choice.bind('<<ComboboxSelected>>',self._selection)
        self.device_var=tk.StringVar(value='尚未检测。请解锁手机、信任电脑并连接数据线，然后点「检测设备」。')
        self.hint=tk.Label(dev,textvariable=self.device_var,bg=self.CARD,fg=self.BODY,
                           justify='left',anchor='w',font=('Microsoft YaHei UI',9),wraplength=780)
        self.hint.pack(fill='x',pady=(2,0));wrap(self.hint,22,260)

        acts=tk.Frame(body,bg=self.BG)
        acts.pack(fill='x',pady=(8,0))
        acts.columnconfigure(0,weight=1,uniform='acct')
        acts.columnconfigure(1,weight=1,uniform='acct')
        def card(col,title,desc,button_text,command,extra=None):
            frame=tk.Frame(acts,bg=self.CARD,highlightthickness=1,highlightbackground=self.BORDER,padx=14,pady=9)
            frame.grid(row=0,column=col,sticky='nsew',padx=(0,6) if col==0 else (6,0))
            tk.Label(frame,text=title,bg=self.CARD,fg=self.INK,anchor='w',
                     font=('Microsoft YaHei UI',12,'bold')).pack(fill='x')
            d=tk.Label(frame,text=desc,bg=self.CARD,fg=self.BODY,justify='left',anchor='nw',
                       font=('Microsoft YaHei UI',9),wraplength=370)
            d.pack(fill='x',pady=(3,8));wrap(d,28,220)
            btn=ttk.Button(frame,text=button_text,command=command,style='AcctPrimary.TButton')
            btn.pack(anchor='w')
            if extra is not None:
                extra(frame)
            return btn
        self.export_btn=card(0,'导出当前账号（备份）',
                             '把手机上当前游戏的 smc_login.json 原样保存到电脑（就是一个 .json 文件，不做任何转换）。以后随时可以导入回来。',
                             '导出当前账号备份…',self.export)
        def undo_extra(frame):
            self.undo_btn=ttk.Button(frame,text='导回切换前的账号',command=self.undo,style='Acct.TButton')
            self.undo_btn.pack(anchor='w',pady=(7,0))
        self.import_btn=card(1,'导入备份（切换账号）',
                             '选择一个 smc_login.json 备份文件（.json）直接写入手机，用来切换账号。导入前自动备份当前账号，并支持导回切换前的账号。',
                             '选择备份并切换账号…',self.import_backup,extra=undo_extra)

        res=tk.Frame(body,bg=self.CARD,highlightthickness=1,highlightbackground=self.BORDER,padx=14,pady=8)
        res.pack(fill='both',expand=True,pady=(8,0))
        self.message_var=tk.StringVar(value='准备就绪：先检测设备并选择游戏，然后选择左侧「导出当前账号备份…」或右侧「选择备份并切换账号…」。')
        self.message=tk.Label(res,textvariable=self.message_var,bg=self.CARD,fg=self.BODY,justify='left',
                              anchor='nw',font=('Microsoft YaHei UI',10),wraplength=820)
        self.message.pack(fill='both',expand=True);wrap(self.message,34,260)

        win.protocol('WM_DELETE_WINDOW',self.close)
        win.bind('<Escape>',lambda _e:self.close())
        self._refresh_controls()
        win.update_idletasks()
        win.grab_set()
        win.focus_set()
        if auto_scan:
            win.after(220,self.scan)

    def _allow(self):
        guide=self.guide
        return bool(guide is not None and not getattr(guide,'busy',False)
                    and not getattr(guide,'_transition_active',False))

    def _selected_row(self):
        try:index=self.choice.current()
        except tk.TclError:return None
        if 0<=index<len(self.rows):return self.rows[index]
        return None

    def _row_ready(self,row):
        return bool(row and onboarding.compatible(row,self.manifest)
                    and row.get('UIFileSharingEnabled') is True)

    def _selection(self,_event=None):
        row=self._selected_row()
        if row is None:
            self.device_var.set('检测到多份游戏时，请在上方列表选择要操作的那一份。' if len(self.rows)>1
                                else '尚未检测。请解锁手机、信任电脑并连接数据线，然后点「检测设备」。')
            self.hint.configure(fg=self.BODY)
        elif not onboarding.compatible(row,self.manifest):
            self.device_var.set('已选：'+onboarding.choice_label(row)+
                                f'\n版本或构建号与随包版本不符（需要 {self.manifest.get("app_version","?")} / {self.manifest.get("app_build","?")}），本窗口不会操作它。')
            self.hint.configure(fg=self.DANGER)
        elif row.get('UIFileSharingEnabled') is not True:
            self.device_var.set('已选：'+onboarding.choice_label(row)+'\n这个游戏没有开启电脑文件共享，无法读写账号文件。请先按「开启文件访问」处理。')
            self.hint.configure(fg=self.DANGER)
        else:
            self.device_var.set('已选：'+onboarding.choice_label(row)+'\n'+onboarding.sharing_hint(row))
            self.hint.configure(fg='#0b6b55')
        self._refresh_controls()

    def _undo_record_usable(self):
        """True only while the bound switch record still matches the selection and disk."""
        rec=self.last_switch
        if not rec or not rec.get('previous',{}).get('present'):
            return False
        prev=rec['previous']
        try:
            if not Path(prev.get('path','')).is_file():
                return False
            if device.account_digest(Path(prev['path']).read_bytes())!=prev.get('sha256'):
                return False
        except Exception:
            return False
        row=self._selected_row()
        if row is None:
            return False
        if rec.get('device')!=self.serial or rec.get('bundle')!=row.get('CFBundleIdentifier'):
            return False
        return True

    def _refresh_controls(self):
        try:
            busy=self.pending
            self.scan_btn.configure(state='disabled' if busy else 'normal',
                                    text='正在检测…' if busy and self.busy_action=='scan' else '检测设备')
            self.choice.configure(state='readonly' if (not busy and self.rows) else 'disabled')
            ready=not busy and self._row_ready(self._selected_row()) and self._allow()
            state='normal' if ready else 'disabled'
            self.export_btn.configure(state=state)
            self.import_btn.configure(state=state)
            undo_ok=bool(not busy and self._allow() and self._undo_record_usable())
            self.undo_btn.configure(state='normal' if undo_ok else 'disabled')
            self.folder_btn.configure(state='disabled' if busy else 'normal')
            self.bridge_btn.configure(state='disabled' if busy else 'normal')
            self.close_btn.configure(state='disabled' if busy else 'normal')
        except tk.TclError:
            pass

    def _set_message(self,text,kind='info'):
        color={'ok':'#0b6b55','error':self.DANGER,'warn':'#8a5300','info':self.BODY}.get(kind,self.BODY)
        try:
            self.message.configure(fg=color)
            self.message_var.set(text)
        except tk.TclError:
            pass

    def _ensure_poll(self):
        if getattr(self,'_poll_armed',False):return
        self._poll_armed=True
        try:self.window.after(100,self._poll)
        except (tk.TclError,RuntimeError):
            self._poll_armed=False
            self.pending=False;self.busy_action=''

    def _start(self,action,title,worker):
        if self.pending:return
        self.pending=True
        self.busy_action=action
        while True:
            try:self.events.get_nowait()
            except queue.Empty:break
        self._set_message(title,'info')
        self._refresh_controls()
        def run():
            try:payload=worker()
            except core.SetupError as exc:result=('error',action,str(exc))
            except Exception:result=('error',action,self._generic_error(action))
            else:result=('ok',action,payload)
            self.events.put(result)
        core.start_worker(run)
        self._ensure_poll()

    @staticmethod
    def _generic_error(action):
        if action=='scan':
            return '检测失败。请确认只连接一台已解锁并信任电脑的 iPhone / iPad，并且已安装随包版本的乌鸦服。'
        if action=='export':
            return '导出失败。请确认保存位置可写、手机已解锁、连接稳定，并且游戏已安装过。'
        return '导入失败。请确认手机已解锁、连接稳定、游戏已完全关闭；手机上的原账号没有被覆盖。'

    def _context(self,serial):
        directory=self.guide.session.directory
        context=core.Context(directory,manifest=self.manifest)
        key=hashlib.sha256((serial+'|'+str(Path(directory).resolve())).encode()).hexdigest()[:24]
        context.journal=self.guide.private/'sessions'/(key+'.json')
        context.backup_directory=self.guide.private/'private-backups'
        return context

    def scan(self):
        if self.pending:return
        if not self._allow():
            self._set_message('请先等待主窗口当前步骤结束，或完成当前动画后再检测设备。','warn');return
        self.rows=[];self.serial=''
        try:
            self.choice.configure(values=(),state='disabled');self.choice.set('')
        except tk.TclError:pass
        self.device_var.set('正在检测设备，请保持手机解锁并信任电脑…')
        self.hint.configure(fg=self.BODY)
        def work():
            async def task():
                return await asyncio.wait_for(onboarding.scan_games(),timeout=25)
            return asyncio.run(task())
        self._start('scan','正在检测设备，请保持手机解锁并信任电脑…',work)

    def _scan_done(self,payload):
        serial,rows=payload
        self.serial=serial;self.rows=list(rows)
        self.choice.configure(values=[onboarding.choice_label(r) for r in self.rows],state='readonly')
        if len(self.rows)==1:
            self.choice.current(0)
        else:
            self.choice.set('')
        self._selection()
        if len(self.rows)==1:
            self._set_message('设备已连接，并检测到 1 份游戏。确认上方游戏无误后，点左侧「导出当前账号备份…」或右侧「选择备份并切换账号…」。','info')
        else:
            self._set_message(f'设备已连接，共检测到 {len(self.rows)} 份游戏。请先在上方列表选择要操作的那一份，再导出或导入账号备份。','info')

    def export(self):
        if self.pending:return
        row=self._selected_row()
        if not self._row_ready(row):
            self._set_message('请先检测并选择一个与随包版本匹配、且已开启文件共享的游戏。','warn');return
        if not self._allow():
            self._set_message('请先等待主窗口当前步骤结束，再导出账号备份。','warn');return
        suggested='乌鸦服账号备份_'+time.strftime('%Y%m%d-%H%M%S')+device.ACCOUNT_BACKUP_SUFFIX
        save_options=dict(parent=self.window,title='保存账号备份（就是 smc_login.json 文件）',
            defaultextension=device.ACCOUNT_BACKUP_SUFFIX,initialfile=suggested,
            filetypes=[('账号备份 smc_login.json','*'+device.ACCOUNT_BACKUP_SUFFIX),('所有文件','*.*')])
        if self.last_export_dir:save_options['initialdir']=self.last_export_dir
        path=filedialog.asksaveasfilename(**save_options)
        if not path:return
        path=str(path)
        if not path.lower().endswith(device.ACCOUNT_BACKUP_SUFFIX):path+=device.ACCOUNT_BACKUP_SUFFIX
        serial=self.serial
        bundle=row['CFBundleIdentifier']
        def work():
            context=self._context(serial)
            async def task():
                return await asyncio.wait_for(device.export_account_backup(context,serial,bundle),timeout=30)
            rowdata=asyncio.run(task())
            data=rowdata['backup'];out=Path(path);temp=out.with_name(out.name+'.part')
            try:
                temp.write_bytes(data)
                if temp.read_bytes()!=data:raise core.SetupError('写入备份文件后校验失败，请检查磁盘空间后重试。')
                os.replace(temp,out)
            finally:
                try:
                    if temp.exists():temp.unlink()
                except OSError:pass
            if out.read_bytes()!=data:raise core.SetupError('备份文件写入后读回不一致，请换一个保存位置重试。')
            return {'path':str(out),'size':rowdata['size'],'sha256':rowdata['sha256']}
        self.last_export_dir=str(Path(path).parent)
        self._start('export','正在从手机读取当前账号并生成备份，请保持解锁和连接…',work)

    def _export_done(self,info):
        self.last_export_dir=str(Path(info['path']).parent)
        self._set_message('已导出当前账号备份：\n'+info['path']+
                          f"\n大小 {info['size']} 字节 · SHA-256 {info['sha256'][:16]}…\n"
                          '这个文件就是手机上的 smc_login.json（原样 JSON），含登录凭据，请自己妥善保管。\n'
                          '换号时点右侧「选择备份并切换账号…」，直接选这个文件即可。','ok')

    def _prepare_backup_file(self,file):
        try:
            path=Path(file)
            size=path.stat().st_size
            if size<=0 or size>device.ACCOUNT_BACKUP_FILE_LIMIT:
                raise core.SetupError('备份文件为空或过大，不是本安装器导出的账号备份。')
            raw=path.read_bytes()
        except OSError:
            messagebox.showerror('无法读取备份文件','无法读取这个文件。请确认它还在原来的位置，并且没有被其他程序占用。',parent=self.window)
            return None
        except core.SetupError as exc:
            messagebox.showerror('备份文件无法使用',str(exc),parent=self.window)
            self._set_message(str(exc),'error');return None
        try:
            parsed=device.parse_account_backup(raw)
        except core.SetupError as exc:
            messagebox.showerror('备份文件无法使用',str(exc)+'\n\n请选择游戏的 smc_login.json 文件（或安装器导出的 .json 备份），文件内容就是 JSON。',parent=self.window)
            self._set_message(str(exc),'error');return None
        return parsed

    def import_backup(self):
        if self.pending:return
        row=self._selected_row()
        if not self._row_ready(row):
            self._set_message('请先检测并选择一个与随包版本匹配、且已开启文件共享的游戏。','warn');return
        if not self._allow():
            self._set_message('请先等待主窗口当前步骤结束，再导入账号备份。','warn');return
        open_options=dict(parent=self.window,title='选择账号备份文件（smc_login.json）',
            filetypes=[('账号备份 smc_login.json','*'+device.ACCOUNT_BACKUP_SUFFIX),('所有文件','*.*')])
        if self.last_export_dir:open_options['initialdir']=self.last_export_dir
        file=filedialog.askopenfilename(**open_options)
        if not file:return
        parsed=self._prepare_backup_file(file)
        if parsed is None:return
        lines=['即将把备份文件直接写入手机并切换账号（原样写入，不做任何转换）。','',
               '备份文件：'+Path(file).name,
               '大小：'+str(parsed['size'])+' 字节',
               'SHA-256：'+parsed['sha256'][:16]+'…',
               '目标游戏：'+row['CFBundleIdentifier'],'',
                  '· 会覆盖手机上当前游戏的 smc_login.json；程序会先把当前账号自动备份到电脑。',
                  '· 请先在手机上从多任务界面划掉游戏，并保持解锁、数据线连接稳定。',
                  '· 切换完成后打开游戏核对角色；如果角色不对，可点「导回切换前的账号」。','',
                  '确认现在切换吗？']
        if not messagebox.askyesno('确认切换账号','\n'.join(lines),default=messagebox.NO,parent=self.window):return
        self._run_import(self.serial,row['CFBundleIdentifier'],parsed['content'],Path(file).name,undo=False)

    def _run_import(self,serial,bundle,content,note,undo=False,expect_current_sha=None,expect_content_sha=None):
        def work():
            context=self._context(serial)
            async def task():
                return await asyncio.wait_for(
                    device.import_account_backup(context,serial,bundle,content,note=note,
                        expect_current_sha=expect_current_sha,expect_content_sha=expect_content_sha),
                    timeout=45)
            return asyncio.run(task())
        title=('正在把切换前的账号导回手机，请保持解锁和连接…' if undo
               else '正在备份当前账号并写入所选备份，请保持解锁和连接…')
        self._start('undo' if undo else 'import',title,work)

    def _import_done(self,result,undo=False):
        previous=result.get('previous') or {}
        # Bind device + bundle + backup path + digests into one success record so a
        # later failure on another game can never borrow this undo target.
        self.last_switch={
            'device':result.get('serial') or self.serial,
            'bundle':result.get('bundle') or '',
            'previous':{'present':bool(previous.get('present')),
                        'path':str(previous.get('path','')),
                        'sha256':str(previous.get('sha256',''))},
            'new_sha256':str(result.get('sha256','')),
            'changed_at':str(result.get('changed_at','')),
        }
        if undo:
            title='已导回切换前的账号！请打开游戏核对角色。'
            if previous.get('present'):
                detail='刚才的账号已自动备份到：\n'+str(previous.get('path',''))+'\n如果还想换回去，可以再点「导回切换前的账号」。'
            else:
                detail='手机上现在没有账号文件。'
        else:
            title='账号已切换！请打开游戏核对角色。'
            if previous.get('present'):
                detail='切换前的账号已自动备份到：\n'+str(previous.get('path',''))+'\n如果角色不对，可以点「导回切换前的账号」。'
            else:
                detail='手机上原来没有账号文件；没有可自动导回的旧账号。'
        self._set_message(title+'\n'+detail,'ok')
        try:
            self.guide.session.installation_verified=False
            self.guide.session.game_closed_confirmed=False
        except Exception:
            pass

    def undo(self):
        if self.pending:return
        rec=self.last_switch
        if not self._undo_record_usable():
            messagebox.showinfo('没有可导回的账号',
                '当前没有可导回的切换前账号备份，或所选游戏与刚才切换的游戏不一致。\n'
                '如果需要换回，请在上方列表选中刚才切换的那一份游戏，或重新导入之前的导出文件。',
                parent=self.window)
            return
        if not self._allow():
            self._set_message('请先等待主窗口当前步骤结束，再导回账号。','warn');return
        prev=rec['previous']
        try:
            content=Path(prev['path']).read_bytes()
        except OSError:
            messagebox.showerror('无法读取切换前备份','切换前的账号备份文件读取失败，请重新导入之前导出的备份文件。',parent=self.window)
            return
        if device.account_digest(content)!=prev.get('sha256'):
            messagebox.showerror('备份文件已变化',
                '切换前的备份文件内容与切换记录不一致，已停止。\n请用「选择备份并切换账号…」重新导入确认过的备份。',
                parent=self.window)
            return
        serial=rec['device'];bundle=rec['bundle']
        target_label=(bundle or '未知游戏')
        row=self._selected_row() or {}
        if row.get('CFBundleIdentifier'):
            target_label=str(row.get('CFBundleDisplayName') or row.get('CFBundleIdentifier'))+'（'+str(bundle)+'）'
        if not messagebox.askyesno('导回切换前的账号',
            '将把切换前的账号重新写入手机，并覆盖当前账号。\n\n'
            '目标游戏：'+target_label+'\n'
            '目标设备：'+str(serial)[:12]+'…\n\n'
            '请先在手机上从多任务界面划掉游戏，并保持解锁、连接稳定。\n\n'
            '确认导回吗？',
            default=messagebox.NO,parent=self.window):return
        self._run_import(serial,bundle,content,'撤销切换',undo=True,
                         expect_current_sha=rec.get('new_sha256'),
                         expect_content_sha=prev.get('sha256'))

    def _poll(self):
        self._poll_armed=False
        try:
            if not self.window.winfo_exists():return
        except tk.TclError:
            return
        try:status,action,payload=self.events.get_nowait()
        except queue.Empty:
            status=action=payload=None
        if action is not None:
            self.pending=False
            self.busy_action=''
            if status=='error':
                if action=='scan':self.device_var.set('未检测到可用的设备或游戏。')
                self._set_message(payload,'error')
                self._refresh_controls()
            else:
                try:
                    if action=='scan':self._scan_done(payload)
                    elif action=='export':self._export_done(payload)
                    elif action=='import':self._import_done(payload,undo=False)
                    elif action=='undo':self._import_done(payload,undo=True)
                except Exception:
                    self._set_message('处理结果时出现问题，请关闭本窗口后重试。','error')
                self._refresh_controls()
        self._ensure_poll()

    def open_folder(self):
        path=self.guide.private/'private-backups'
        if path.exists():
            try:os.startfile(path)
            except OSError:messagebox.showinfo('账号备份文件夹',str(path),parent=self.window)
        else:
            messagebox.showinfo('还没有账号备份','导出账号或切换账号后，自动备份会保存在：\n'+str(path),parent=self.window)

    def close(self):
        if self.pending:
            self._set_message('正在处理账号文件，请等提示完成后再关闭窗口。','warn')
            return
        try:self.window.grab_release()
        except tk.TclError:pass
        self.guide._account_dialog_open=False
        self.guide._account_dialog=None
        try:self.window.destroy()
        except tk.TclError:pass
        try:self.guide._schedule_device_tick(300)
        except Exception:pass


def draw_theme_preview(canvas,key,W=320,H=118,custom_path=''):
    """Small self-contained preview of a transition background (used by the background dialog)."""
    canvas.delete('all')
    c=THEMES.get(key,THEMES['mecha']);L=LATIN;Y='Microsoft YaHei UI'
    W=max(120,int(W));custom_ok=False
    if key=='custom' and custom_path and Path(custom_path).is_file():
        try:
            from PIL import ImageTk
            photo=ImageTk.PhotoImage(Guide._cover_pil(custom_path,W,H,0.55))
            canvas._preview_photo=photo
            canvas.create_image(0,0,anchor='nw',image=photo)
            custom_ok=True
        except Exception:
            custom_ok=False;canvas.delete('all')
    if not custom_ok:
        canvas.create_rectangle(0,0,W,H,fill=c['bg'],outline='')
        y1=H*0.34;y2=H*0.66
        canvas.create_polygon(0,0,W,0,W,y2,0,y1,fill=c['panelA'],outline='')
        canvas.create_polygon(0,y1,W,y2,W,H,0,H,fill=c['panelB'],outline='')
        for frac in (0.32,0.64):
            canvas.create_line(0,y1*frac,W,y1*frac,fill=c['grid'])
        for frac in (0.35,0.70):
            canvas.create_line(0,y2+(H-y2)*frac,W,y2+(H-y2)*frac,fill=c['grid'])
        if key=='custom':
            canvas.create_text(W/2,H*0.16,text='选择图片后预览',fill=c['sub'],font=(Y,10))
    y1=H*0.34;y2=H*0.66
    canvas.create_line(0,y1,W,y2,fill=c['accent2'],width=1)
    canvas.create_line(0,y1,W,y2,fill=c['accent'],width=5)
    canvas.create_line(0,y1,W,y2,fill='#ffffff',width=2)
    x0=W*0.13;x1=W*0.87;bh=32;cy=H*0.5;by0=cy-bh/2;by1=cy+bh/2
    canvas.create_polygon(x0+7,by0,x1,by0,x1-7,by1,x0,by1,fill='#08111c',outline=c['accent'],width=1)
    canvas.create_polygon(x0,by1,x0+4,by1,x0+11,by0,x0+7,by0,fill=c['accent'],outline='')
    canvas.create_text(x0+17,cy-5,text='CROW',anchor='w',fill='#ffffff',font=(L,11,'bold'))
    canvas.create_text(x0+17,cy+8,text='PHASE SHIFT',anchor='w',fill=c['accent2'],font=(L,7,'bold'))


class BackgroundDialog:
    """Choose the page-transition background. Default: mecha. Custom: local image (dimmed)."""
    def __init__(self,parent,current_key,custom_path,on_apply):
        self.on_apply=on_apply
        self.selected=current_key if current_key in THEMES else 'mecha'
        self.custom=custom_path if custom_path and Path(custom_path).is_file() else ''
        self.window=win=tk.Toplevel(parent)
        win.title('页面切换背景 · 原创 '+core.ORIGINAL_AUTHOR+' · 修改 '+core.MODIFIERS)
        win.transient(parent);win.configure(bg=BG);win.resizable(False,False)
        header=tk.Frame(win,bg=NAVY,padx=20,pady=12);header.pack(fill='x')
        left=tk.Frame(header,bg=NAVY);left.pack(side='left')
        tk.Label(left,text='▍页面切换背景',bg=NAVY,fg='white',font=('Microsoft YaHei UI',15,'bold')).pack(anchor='w')
        tk.Label(left,text='默认「机甲 · 赤鸦」；也可选其它机甲配色或本机图片。标题始终放在深色面板上，保持清晰。',
                 bg=NAVY,fg='#8fb7c9',font=('Microsoft YaHei UI',9)).pack(anchor='w',pady=(2,0))
        tk.Label(header,text=core.CREDITS,bg=NAVY,fg=GOLD,font=('Microsoft YaHei UI',9,'bold')).pack(side='right',anchor='e')
        body=tk.Frame(win,bg=BG,padx=14,pady=8);body.pack(fill='both',expand=True)
        grid=tk.Frame(body,bg=BG);grid.pack(fill='both',expand=True)
        self.cards={};self.previews={}
        for idx,key in enumerate(THEME_ORDER):
            row,col=divmod(idx,2)
            grid.rowconfigure(row,weight=1);grid.columnconfigure(col,weight=1,uniform='bgcard')
            card=tk.Frame(grid,bg=CARD,highlightthickness=2,highlightbackground=BORDER,cursor='hand2')
            card.grid(row=row,column=col,sticky='nsew',padx=6,pady=6)
            preview=tk.Canvas(card,width=320,height=118,bg=BG,highlightthickness=0,bd=0,cursor='hand2')
            preview.pack(fill='x',padx=10,pady=(10,6))
            name=tk.Label(card,text=THEMES[key]['name'],bg=CARD,fg=INK,font=('Microsoft YaHei UI',11,'bold'),anchor='w',cursor='hand2')
            name.pack(fill='x',padx=12)
            desc=tk.Label(card,text=THEMES[key]['desc'],bg=CARD,fg=MUTED,font=('Microsoft YaHei UI',9),anchor='w',cursor='hand2')
            desc.pack(fill='x',padx=12,pady=(1,10))
            for widget in (card,preview,name,desc):
                widget.bind('<Button-1>',lambda _e,k=key:self.select(k))
                widget.bind('<Enter>',lambda _e,k=key:self.hover(k,True))
                widget.bind('<Leave>',lambda _e,k=key:self.hover(k,False))
            preview.bind('<Configure>',lambda _e,k=key,p=preview:self.redraw(k,p))
            self.cards[key]=card;self.previews[key]=preview
        self.note=tk.StringVar(value='')
        tk.Label(body,textvariable=self.note,bg=BG,fg='#8fb7c9',font=('Microsoft YaHei UI',9),anchor='w',
                 justify='left',wraplength=700).pack(fill='x',pady=(4,2))
        bottom=tk.Frame(win,bg=BG,padx=14,pady=12);bottom.pack(fill='x')
        ttk.Button(bottom,text='选择自定义图片…',command=self.pick_custom,style='Soft.TButton').pack(side='left')
        ttk.Button(bottom,text='应用背景',command=self.apply,style='Primary.TButton').pack(side='right')
        ttk.Button(bottom,text='取消',command=self.close,style='Ghost.TButton').pack(side='right',padx=(0,8))
        ttk.Button(bottom,text='恢复默认',command=lambda:self.select('mecha'),style='Ghost.TButton').pack(side='right',padx=(0,8))
        win.protocol('WM_DELETE_WINDOW',self.close)
        win.bind('<Escape>',lambda _e:self.close())
        self.refresh()
        win.update_idletasks()
        w=max(740,win.winfo_reqwidth());h=max(610,win.winfo_reqheight())
        try:
            px,py=parent.winfo_rootx(),parent.winfo_rooty();pw,ph=parent.winfo_width(),parent.winfo_height()
            sw,sh=win.winfo_screenwidth(),win.winfo_screenheight()
            x=max(0,min(sw-w,px+(pw-w)//2));y=max(0,min(sh-h-40,py+(ph-h)//2))
            win.geometry(f'{w}x{h}+{x}+{y}')
        except tk.TclError:
            win.geometry(f'{w}x{h}')
        win.grab_set();win.focus_set()

    def hover(self,key,inside):
        if self.selected==key:return
        try:self.cards[key].configure(highlightbackground=ORANGE_HOT if inside else BORDER)
        except tk.TclError:pass

    def redraw(self,key,preview):
        try:
            if preview.winfo_width()<=1:return
            cur=(key,self.custom if key=='custom' else '',preview.winfo_width())
            if getattr(preview,'_preview_key',None)==cur:return
            draw_theme_preview(preview,key,preview.winfo_width(),118,self.custom if key=='custom' else '')
            preview._preview_key=cur
        except tk.TclError:pass

    def refresh(self):
        for key in THEME_ORDER:
            selected=(key==self.selected)
            try:self.cards[key].configure(highlightbackground=ORANGE if selected else BORDER)
            except tk.TclError:pass
            preview=self.previews[key]
            try:
                w=preview.winfo_width()
                if w<=1:w=320
                cur=(key,self.custom if key=='custom' else '',w)
                draw_theme_preview(preview,key,w,118,self.custom if key=='custom' else '')
                preview._preview_key=cur
            except tk.TclError:pass
        if self.selected=='custom':
            if self.custom:
                self.note.set('自定义图片：'+self.custom+'\n图片会自动压暗，并叠加机甲切入面板；白色标题放在不透明深色面板上，保证清晰。')
            else:
                self.note.set('尚未选择自定义图片。点左下角「选择自定义图片…」挑一张 PNG / JPG；也可以直接点「应用背景」后再选。')
        else:
            self.note.set('当前选择：'+THEMES[self.selected]['name']+'。应用后会立即预览一次；之后每次切换页面都会使用该背景。')

    def select(self,key):
        if key not in THEMES:return
        self.selected=key
        self.refresh()

    def pick_custom(self):
        path=filedialog.askopenfilename(title='选择页面切换背景图片',parent=self.window,
            filetypes=[('图片文件','*.png *.jpg *.jpeg *.bmp *.gif *.webp'),('所有文件','*.*')])
        if not path:return
        try:
            from PIL import Image
            with Image.open(path) as im:im.verify()
        except Exception:
            messagebox.showerror('图片无法使用','这张图片无法读取。请换一张 PNG 或 JPG 图片。',parent=self.window)
            return
        self.custom=path;self.selected='custom';self.refresh()

    def apply(self):
        if self.selected=='custom':
            if not self.custom or not Path(self.custom).is_file():
                self.pick_custom()
                if not self.custom or not Path(self.custom).is_file():return
        try:
            self.on_apply(self.selected,self.custom if self.selected=='custom' else '')
        finally:
            self.close()

    def close(self):
        try:self.window.grab_release()
        except tk.TclError:pass
        try:self.window.destroy()
        except tk.TclError:pass


class DeviceDetailsWindow:
    """Read-only device profile, minimum-requirement comparison and storage estimate."""
    LEVEL_COLOR = {'ok': GREEN, 'warn': GOLD, 'fail': '#ff6b6b', 'unknown': MUTED}

    def __init__(self, parent, state, manifest, on_refresh=None):
        self.parent = parent
        self.manifest = manifest
        self.on_refresh = on_refresh
        self.window = win = tk.Toplevel(parent)
        win.title('设备详情与配置体检 · 原创 ' + core.ORIGINAL_AUTHOR + ' · 修改 ' + core.MODIFIERS)
        win.transient(parent)
        win.configure(bg=BG)
        win.resizable(False, False)
        header = tk.Frame(win, bg=NAVY, padx=20, pady=11)
        header.pack(fill='x')
        left = tk.Frame(header, bg=NAVY)
        left.pack(side='left')
        tk.Label(left, text='▍设备详情与配置体检', bg=NAVY, fg='white', font=('Microsoft YaHei UI', 15, 'bold')).pack(anchor='w')
        tk.Label(left, text='只读 USB 读取 · 不会安装或修改手机 · 芯片/内存按机型表估算', bg=NAVY, fg='#8fb7c9',
                 font=('Microsoft YaHei UI', 9)).pack(anchor='w', pady=(2, 0))
        tk.Label(header, text=core.CREDITS, bg=NAVY, fg=GOLD, font=('Microsoft YaHei UI', 9, 'bold')).pack(side='right', anchor='e')
        self.body = tk.Frame(win, bg=BG, padx=16, pady=10)
        self.body.pack(fill='both', expand=True)
        footer = tk.Frame(win, bg=BG, padx=16, pady=10)
        footer.pack(fill='x')
        ttk.Button(footer, text='关闭', command=self.close, style='Ghost.TButton').pack(side='right')
        ttk.Button(footer, text='重新检测', command=self.refresh, style='Soft.TButton').pack(side='right', padx=(0, 8))
        self.note = tk.StringVar(value='数据来自手机系统只读接口；刚插拔数据线时可点「重新检测」。')
        tk.Label(footer, textvariable=self.note, bg=BG, fg=MUTED, font=('Microsoft YaHei UI', 9)).pack(side='left')
        win.protocol('WM_DELETE_WINDOW', self.close)
        win.bind('<Escape>', lambda _e: self.close())
        self.update(state, manifest)
        win.update_idletasks()
        w = max(780, win.winfo_reqwidth())
        h = max(560, win.winfo_reqheight())
        try:
            px, py = parent.winfo_rootx(), parent.winfo_rooty()
            pw, ph = parent.winfo_width(), parent.winfo_height()
            sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
            h = min(h, max(480, sh - 80))
            x = max(0, min(sw - w, px + (pw - w) // 2))
            y = max(0, min(sh - h - 40, py + (ph - h) // 2))
            win.geometry(f'{w}x{h}+{x}+{y}')
        except tk.TclError:
            win.geometry(f'{w}x{h}')
        win.focus_set()

    def _card(self, parent, title, subtitle=''):
        card = tk.Frame(parent, bg=CARD, highlightthickness=1, highlightbackground=BORDER)
        card.pack(fill='x', pady=(0, 8))
        head = tk.Frame(card, bg=CARD)
        head.pack(fill='x', padx=12, pady=(8, 2))
        tk.Label(head, text=title, bg=CARD, fg=CYAN, font=('Microsoft YaHei UI', 10, 'bold')).pack(side='left')
        if subtitle:
            tk.Label(head, text=subtitle, bg=CARD, fg=MUTED, font=('Microsoft YaHei UI', 8)).pack(side='right')
        return card

    def update(self, state, manifest=None):
        if manifest is not None:
            self.manifest = manifest
        for child in self.body.winfo_children():
            child.destroy()
        state = state if isinstance(state, dict) else {'state': 'none'}
        kind = state.get('state', 'none')
        if kind == 'connected':
            ev = device.evaluate_device(state, self.manifest)
            accent = self.LEVEL_COLOR.get(ev['overall'], MUTED)
            summary = tk.Frame(self.body, bg=CARD, highlightthickness=1, highlightbackground=BORDER)
            summary.pack(fill='x', pady=(0, 8))
            tk.Frame(summary, bg=accent, width=4).pack(side='left', fill='y')
            inner = tk.Frame(summary, bg=CARD, padx=12, pady=9)
            inner.pack(side='left', fill='both', expand=True)
            row = tk.Frame(inner, bg=CARD)
            row.pack(fill='x')
            model = state.get('model') or state.get('name') or 'iPhone / iPad'
            tk.Label(row, text='● 已连接  ' + str(model), bg=CARD, fg='#e9f2fb',
                     font=('Microsoft YaHei UI', 14, 'bold')).pack(side='left')
            tk.Label(row, text=ev['short'], bg='#102434', fg=accent, padx=10, pady=2,
                     font=('Microsoft YaHei UI', 10, 'bold'), highlightthickness=1, highlightbackground=accent).pack(side='right')
            bits = []
            if state.get('name') and state.get('name') != model:
                bits.append('设备名 ' + str(state.get('name')))
            if state.get('ios'):
                bits.append('iOS/iPadOS ' + str(state.get('ios')) + (('（' + str(state.get('build')) + '）') if state.get('build') else ''))
            if state.get('chip'):
                bits.append(str(state.get('chip')))
            if state.get('ram_gb'):
                bits.append(f"{float(state.get('ram_gb')):g} GB 内存")
            if state.get('battery') is not None:
                bits.append(f"电池 {state.get('battery')}%" + (' · 充电中' if state.get('charging') else ''))
            tk.Label(inner, text='  ·  '.join(bits), bg=CARD, fg=BODY, font=('Microsoft YaHei UI', 9), anchor='w').pack(fill='x', pady=(4, 2))
            tk.Label(inner, text=ev['verdict'], bg=CARD, fg=accent, font=('Microsoft YaHei UI', 10, 'bold'), anchor='w').pack(fill='x')

            # ---- device configuration ----
            card = self._card(self.body, '设备配置', '只读读取 · 不保存、不上传')
            grid = tk.Frame(card, bg=CARD)
            grid.pack(fill='x', padx=12, pady=(2, 10))
            total = state.get('total_bytes') or 0
            free = state.get('free_bytes') or 0
            used = state.get('used_bytes') or (max(0, total - free) if total and free else 0)
            storage = (f'{total / device.GIB:.0f} GB · 可用 {free / device.GIB:.1f} GB') if total and free else (
                f'可用 {free / device.GIB:.1f} GB' if free else '未识别')
            battery = ('未识别' if state.get('battery') is None else
                       f"{state.get('battery')}%" + (' · 充电中' if state.get('charging') else ' · 未充电'))
            region = state.get('region') or '—'
            dtype = state.get('device_class') or '—'
            pairs = [
                ('设备名称', state.get('name') or '—'), ('机型 / 型号', model), ('机型标识', state.get('product_type') or '—'),
                ('芯片（估算）', state.get('chip') or '未识别'), ('运行内存（估算）', (f"{float(state.get('ram_gb')):g} GB" if state.get('ram_gb') else '未识别')),
                ('系统版本', ('iOS/iPadOS ' + str(state.get('ios') or '—') + (('（' + str(state.get('build')) + '）') if state.get('build') else ''))),
                ('电池电量', battery), ('储存空间', storage), ('设备类型 / 区域', f'{dtype} · {region}'),
                ('序列号（已隐藏）', state.get('serial_masked') or '—'), ('设备标识（已隐藏）', state.get('udid_masked') or '—'),
                ('检测方式', 'USB 只读（未配对时不读取）'),
            ]
            for idx, (label, value) in enumerate(pairs):
                r, c = divmod(idx, 3)
                cell = tk.Frame(grid, bg=CARD)
                cell.grid(row=r, column=c, sticky='nw', padx=(0, 10), pady=(0, 6))
                tk.Label(cell, text=label, bg=CARD, fg=MUTED, font=('Microsoft YaHei UI', 8), anchor='w').pack(anchor='w')
                tk.Label(cell, text=str(value), bg=CARD, fg='#e9f2fb', font=('Microsoft YaHei UI', 9, 'bold'), anchor='w',
                         justify='left', wraplength=236).pack(anchor='w')
            for c in range(3):
                grid.columnconfigure(c, weight=1, uniform='cfg')

            # ---- minimum requirement comparison ----
            card = self._card(self.body, '最低配置对比', '本安装器建议值，并非游戏官方公告')
            table = tk.Frame(card, bg=CARD)
            table.pack(fill='x', padx=12, pady=(2, 10))
            widths = (84, 250, 220, 86)
            for c, (text, w) in enumerate(zip(('项目', '当前设备', '最低要求', '结果'), widths)):
                tk.Label(table, text=text, bg=CARD, fg=MUTED, font=('Microsoft YaHei UI', 8, 'bold'), width=max(6, w // 14), anchor='w').grid(row=0, column=c, sticky='w', pady=(0, 3))
            for r, row in enumerate(ev['checks'], start=1):
                col = self.LEVEL_COLOR.get(row['level'], MUTED)
                tk.Label(table, text=row['label'], bg=CARD, fg='#cfe2f2', font=('Microsoft YaHei UI', 9, 'bold'), anchor='w').grid(row=r, column=0, sticky='w', pady=2)
                tk.Label(table, text=row['value'], bg=CARD, fg='#e9f2fb', font=('Microsoft YaHei UI', 9), anchor='w', justify='left', wraplength=245).grid(row=r, column=1, sticky='w', padx=(4, 8), pady=2)
                tk.Label(table, text=row['need'], bg=CARD, fg=BODY, font=('Microsoft YaHei UI', 9), anchor='w', justify='left', wraplength=215).grid(row=r, column=2, sticky='w', padx=(4, 8), pady=2)
                tk.Label(table, text=row['status'], bg=CARD, fg=col, font=('Microsoft YaHei UI', 9, 'bold'), anchor='w').grid(row=r, column=3, sticky='w', pady=2)
            table.columnconfigure(1, weight=1)
            table.columnconfigure(2, weight=1)

            # ---- storage estimate ----
            st = ev['storage']
            scol = self.LEVEL_COLOR.get(st['level'], MUTED)
            card = self._card(self.body, '下载 / 安装空间评估', '按随包实际大小计算')
            box = tk.Frame(card, bg=CARD)
            box.pack(fill='x', padx=12, pady=(2, 10))
            line1 = f"游戏安装包 {st['ipa_bytes'] / device.GIB:.2f} GB  +  离线资源 {st['assets_bytes'] / device.GIB:.2f} GB  =  合计约 {st['need_bytes'] / device.GIB:.2f} GB"
            line2 = f"安全安装最低可用空间 ≥ {st['min_free_bytes'] / device.GIB:.1f} GB（含约 1.5 GB 解包/临时余量） · 建议预留 {st['rec_free_bytes'] / device.GIB:.0f} GB"
            line3 = (f"手机当前可用 {st['free_bytes'] / device.GIB:.1f} GB  →  " if st['free_bytes'] else '') + st['text']
            for text, color, bold in ((line1, '#cfe2f2', False), (line2, BODY, False), (line3, scol, True)):
                tk.Label(box, text=text, bg=CARD, fg=color, font=('Microsoft YaHei UI', 9, 'bold' if bold else 'normal'),
                         anchor='w', justify='left', wraplength=700).pack(fill='x', pady=(0, 3))
            self._fit()
            return

        # ---- not connected / untrusted / probing ----
        accent = GOLD if kind == 'untrusted' else (CYAN if kind == 'probing' else '#6f879d')
        if kind == 'untrusted':
            title, tip = '已发现手机，但还没解锁或信任', '解锁屏幕，在手机上点「信任」并输入锁屏密码；保持数据线连接，然后点「重新检测」。'
        elif kind == 'probing':
            title, tip = '正在检测手机连接…', '只读 USB 检测中；连接并信任后会自动显示配置、最低配置对比和空间评估。'
        else:
            title, tip = '未连接手机', '用数据线连接 iPhone / iPad，解锁并停在主屏幕；出现「信任此电脑」时点信任，再点「重新检测」。'
        summary = tk.Frame(self.body, bg=CARD, highlightthickness=1, highlightbackground=BORDER)
        summary.pack(fill='x', pady=(0, 8))
        tk.Frame(summary, bg=accent, width=4).pack(side='left', fill='y')
        inner = tk.Frame(summary, bg=CARD, padx=12, pady=10)
        inner.pack(side='left', fill='both', expand=True)
        tk.Label(inner, text=title, bg=CARD, fg='#e9f2fb', font=('Microsoft YaHei UI', 13, 'bold'), anchor='w').pack(fill='x')
        tk.Label(inner, text=tip, bg=CARD, fg=BODY, font=('Microsoft YaHei UI', 9), anchor='w', justify='left', wraplength=700).pack(fill='x', pady=(4, 0))
        req = device.minimum_requirements(self.manifest)
        card = self._card(self.body, '本安装器最低要求', '连接手机后会自动逐项对比')
        box = tk.Frame(card, bg=CARD)
        box.pack(fill='x', padx=12, pady=(2, 10))
        for text in (f"系统版本：iOS / iPadOS {req['min_ios']} 或更高",
                     f"运行内存：{req['min_ram_gb']:g} GB 或更高（按机型表估算）",
                     f"可用储存：至少 {req['min_free_bytes'] / device.GIB:.1f} GB；建议预留 {req['rec_free_bytes'] / device.GIB:.0f} GB",
                     f"电池电量：{req['min_battery']}% 或更高，安装时不要低电量关机"):
            tk.Label(box, text='·  ' + text, bg=CARD, fg='#e9f2fb', font=('Microsoft YaHei UI', 9), anchor='w').pack(fill='x', pady=1)
        card = self._card(self.body, '下载 / 安装空间评估', '按随包实际大小计算')
        box = tk.Frame(card, bg=CARD)
        box.pack(fill='x', padx=12, pady=(2, 10))
        for text in (f"游戏安装包 {req['ipa_bytes'] / device.GIB:.2f} GB  +  离线资源 {req['assets_bytes'] / device.GIB:.2f} GB  =  合计约 {req['need_bytes'] / device.GIB:.2f} GB",
                     f"安全安装最低可用空间 ≥ {req['min_free_bytes'] / device.GIB:.1f} GB（含约 1.5 GB 解包/临时余量）",
                     f"建议预留 {req['rec_free_bytes'] / device.GIB:.0f} GB；达到这个余量时下载、解包和导入更稳。"):
            tk.Label(box, text=text, bg=CARD, fg='#cfe2f2', font=('Microsoft YaHei UI', 9), anchor='w', justify='left', wraplength=700).pack(fill='x', pady=1)
        self._fit()

    def _fit(self):
        """Keep the dialog snug around its content after switching between connected and waiting states."""
        try:
            win=self.window
            if not win.winfo_ismapped():return
            win.update_idletasks()
            w=max(780,win.winfo_reqwidth());h=max(460,win.winfo_reqheight())
            sw,sh=win.winfo_screenwidth(),win.winfo_screenheight()
            h=min(h,max(420,sh-80))
            m=re.match(r'(\d+)x(\d+)([+-]\d+)([+-]\d+)',win.geometry())
            x=int(m.group(3)) if m else max(0,(sw-w)//2);y=int(m.group(4)) if m else max(0,(sh-h)//2)
            x=max(0,min(sw-w,x));y=max(0,min(sh-h-40,y))
            if (win.winfo_width(),win.winfo_height())!=(w,h):win.geometry(f'{w}x{h}{x:+d}{y:+d}')
        except tk.TclError:pass

    def refresh(self):
        self.note.set('正在重新检测，请保持手机解锁并连接…')
        if callable(self.on_refresh):
            try:
                self.on_refresh()
            except Exception:
                pass

    def close(self):
        try:
            self.window.destroy()
        except tk.TclError:
            pass


class UpdateDialog:
    """Check GitHub for installer / iLoader updates, download and replace local files."""
    BG='#edf3f7'
    CARD='#ffffff'
    BORDER='#d5e2eb'
    INK='#16324a'
    BODY='#3f5d76'
    NAVY='#102a43'
    DANGER='#a33a2c'
    OK='#0b6b55'

    def __init__(self, guide):
        import updater
        self.updater=updater
        self.guide=guide
        self.pending=False
        self.busy_action=''
        self.result=guide._update_state
        self.window=tk.Toplevel(guide.root)
        win=self.window
        win.title('检查更新 · 安装器与 iLoader')
        win.configure(bg=self.BG)
        win.geometry('880x560')
        win.minsize(760,480)
        try:
            win.transient(guide.root)
        except tk.TclError:
            pass
        header=tk.Frame(win,bg=self.NAVY,padx=18,pady=10)
        header.pack(fill='x')
        tk.Label(header,text='▍检查更新',bg=self.NAVY,fg='white',
                 font=('Microsoft YaHei UI',15,'bold')).pack(side='left')
        tk.Label(header,text=core.CREDITS,bg=self.NAVY,fg='#ffd9a8',
                 font=('Microsoft YaHei UI',9,'bold')).pack(side='right')
        bottom=tk.Frame(win,bg=self.BG,padx=16,pady=10)
        bottom.pack(side='bottom',fill='x')
        self.check_btn=ttk.Button(bottom,text='检查更新',command=self.check,style='AcctSoft.TButton')
        self.check_btn.pack(side='left')
        self.apply_btn=ttk.Button(bottom,text='下载并安装更新',command=self.apply,style='AcctPrimary.TButton')
        self.apply_btn.pack(side='left',padx=(8,0))
        self.close_btn=ttk.Button(bottom,text='关闭',command=self.close,style='Acct.TButton')
        self.close_btn.pack(side='right')
        tk.Label(bottom,text='更新只替换安装器与 iLoader 工具，不会动 game-files 里的游戏和资源。',
                 bg=self.BG,fg='#5b7388',font=('Microsoft YaHei UI',9)).pack(side='right',padx=(0,10))
        body=tk.Frame(win,bg=self.BG,padx=16,pady=10)
        body.pack(fill='both',expand=True)

        self.row_frames={}
        for key in ('app','iloader'):
            frame=tk.Frame(body,bg=self.CARD,highlightthickness=1,highlightbackground=self.BORDER,padx=14,pady=10)
            frame.pack(fill='x',pady=(0,8))
            self.row_frames[key]=frame
        self.message_var=tk.StringVar(value='点「检查更新」查询 GitHub 上的安装器本体和 iLoader 新版本。')
        self.message=tk.Label(body,textvariable=self.message_var,bg=self.CARD,fg=self.BODY,
                              justify='left',anchor='nw',font=('Microsoft YaHei UI',10),wraplength=820)
        self.message.pack(fill='both',expand=True)
        self.progress=ttk.Progressbar(body,maximum=1)
        self.progress.pack(fill='x',pady=(8,0))

        self._render_rows()
        win.protocol('WM_DELETE_WINDOW',self.close)
        win.bind('<Escape>',lambda _e:self.close())
        self._refresh_controls()
        win.update_idletasks()
        win.grab_set()
        win.focus_set()
        if self.result:
            self._render_rows()
        else:
            self.check()

    # ----- rendering -----
    def _render_rows(self):
        data=self.result or {}
        for key,title in (('app','安装器本体  //  APP PACKAGE'),('iloader','iLoader  //  LOADER TOOL')):
            frame=self.row_frames[key]
            for child in frame.winfo_children():
                child.destroy()
            info=data.get(key) or {}
            tk.Label(frame,text=title,bg=self.CARD,fg=self.BODY,
                     font=('Microsoft YaHei UI',9,'bold')).pack(anchor='w')
            current=info.get('current') or ('?' if key=='app' else core.current_loader_version())
            latest=info.get('latest') or current
            if info.get('error'):
                headline=f'当前 {current}   ·   查询失败'
                color=self.DANGER
                detail=info.get('error')
            elif info.get('missing_release'):
                headline=f'当前 {current}   ·   尚未发布 Release'
                color=self.BODY
                detail=info.get('notes') or '这个仓库还没有发布过 Release。'
            elif info.get('available'):
                headline=f'当前 {current}   →   可更新到 {latest}'
                color='#8a5300'
                detail='在 GitHub 发现新版本。点下方「下载并安装更新」，或打开发布页查看说明。'
            else:
                headline=f'当前 {current}   ·   已是最新'
                color=self.OK
                detail='已经和 GitHub 上的最新 Release 一致。'
            tk.Label(frame,text=headline,bg=self.CARD,fg=color,anchor='w',
                     font=('Microsoft YaHei UI',13,'bold')).pack(anchor='w',pady=(2,2))
            if info.get('notes'):
                note=info['notes'].strip().splitlines()
                preview='\n'.join(note[:4])
                if len(note)>4:preview+='\n…'
            else:
                preview=detail
            tk.Label(frame,text=preview,bg=self.CARD,fg=self.BODY,justify='left',anchor='w',
                     font=('Microsoft YaHei UI',9),wraplength=780).pack(anchor='w')
            if info.get('release_url'):
                link=tk.Label(frame,text=info['release_url'],bg=self.CARD,fg='#1a6aa8',
                              cursor='hand2',font=('Microsoft YaHei UI',9,'underline'))
                link.pack(anchor='w',pady=(2,0))
                link.bind('<Button-1>',lambda _e,url=info['release_url']:webbrowser.open(url))
        self._refresh_controls()

    def _refresh_controls(self):
        try:
            busy=self.pending
            self.check_btn.configure(state='disabled' if busy else 'normal',
                                     text='正在检查…' if busy and self.busy_action=='check' else '检查更新')
            self.apply_btn.configure(state='disabled' if busy or not self._can_apply() else 'normal')
            self.close_btn.configure(state='disabled' if busy else 'normal')
        except tk.TclError:
            pass

    def _can_apply(self):
        if not getattr(self.updater,'AUTO_APPLY_ENABLED',True):
            return False
        data=self.result or {}
        for key in ('app','iloader'):
            info=data.get(key) or {}
            if info.get('available') and info.get('ready') and not info.get('error'):
                return True
        return False

    # ----- actions -----
    def check(self):
        if self.pending:return
        self.pending=True
        self.busy_action='check'
        self.message_var.set('正在查询 GitHub Release，请稍候…')
        self._refresh_controls()
        def work():
            return self.updater.check_all_updates()
        def ok(result):
            self.pending=False
            self.busy_action=''
            self.result=result
            self.guide._update_state=result
            self._render_rows()
            available=[k for k in ('app','iloader') if (result.get(k) or {}).get('available')]
            if available:
                names='、'.join({'app':'安装器本体','iloader':'iLoader'}[k] for k in available)
                if self._can_apply():
                    self.message_var.set('发现新版本：'+names+'。点「下载并安装更新」开始下载。\n'
                        '更新会先暂存并校验，替换后必须通过启动器原生校验，否则自动还原。')
                else:
                    self.message_var.set('发现新版本：'+names+'。\n'+
                        (getattr(self.updater,'AUTO_APPLY_BLOCKED_REASON','')
                         or '该版本缺少可信 SHA-256 摘要，已停用自动写入。')+'\n请点发布页链接手动下载。')
                self.message.configure(fg='#8a5300')
            elif result.get('errors'):
                self.message_var.set('部分查询失败：' + result['errors'][0])
                self.message.configure(fg=self.DANGER)
            elif (result.get('app') or {}).get('missing_release'):
                self.message_var.set('iLoader 已是最新。安装器本体的更新仓库尚未发布 GitHub Release，暂无可下载的更新包。')
                self.message.configure(fg=self.BODY)
            else:
                self.message_var.set('安装器本体和 iLoader 都已是最新版本。')
                self.message.configure(fg=self.OK)
            self._refresh_controls()
        def bad(exc):
            self.pending=False
            self.busy_action=''
            self.message_var.set('检查更新失败：' + str(exc))
            self.message.configure(fg=self.DANGER)
            self._refresh_controls()
        self.guide._run_background(work, ok, bad)

    def apply(self):
        if self.pending:return
        if not getattr(self.updater,'AUTO_APPLY_ENABLED',True):
            self.message_var.set(getattr(self.updater,'AUTO_APPLY_BLOCKED_REASON','') or '自动写入当前不可用，请到发布页手动下载。')
            self.message.configure(fg=self.DANGER);return
        data=self.result or {}
        targets=[]
        for key,fn in (('app','安装器本体'),('iloader','iLoader')):
            info=data.get(key) or {}
            if info.get('available') and info.get('ready') and not info.get('error'):
                targets.append((key,fn,info))
        if not targets:
            self.message_var.set('当前没有可安全安装的更新（缺少可信 SHA-256 摘要的包不会自动写入）。');return
        names='、'.join(f'{fn} {info.get("latest")}' for _k,fn,info in targets)
        if not messagebox.askyesno('确认下载并安装',
                f'将从 GitHub 官方发布页下载并替换：\n· {names}\n\n'
                '· 每个文件都核对发布方提供的 SHA-256 摘要，不符即停止。\n'
                '· 替换范围只含安装器与 iLoader 工具；game-files 里的游戏、资源、'
                '账号备份与私人文件不会改动。\n'
                '· 替换前先备份到 updates 文件夹；替换后必须通过启动器原生校验，'
                '不通过会自动还原，不会改写校验摘要来放行。\n'
                '· 安装器本体更新后需要重启程序。现在继续吗？',
                default=messagebox.NO,parent=self.window):
            return
        self.pending=True
        self.busy_action='apply'
        self.message_var.set('开始下载并安装更新，请保持网络连接…')
        self.message.configure(fg=self.BODY)
        self.progress.configure(value=0)
        self._refresh_controls()
        results=[]
        def progress(done,total):
            try:
                if total:
                    self.progress.configure(value=min(1,done/total))
            except tk.TclError:
                pass
        def work():
            import updater
            out=[]
            for key,_fn,info in targets:
                if key=='iloader':
                    out.append(updater.apply_iloader_update(info,progress=progress,
                        log=lambda t:None))
                else:
                    out.append(updater.apply_app_update(info,progress=progress,
                        log=lambda t:None))
            return out
        def ok(rows):
            self.pending=False
            self.busy_action=''
            results.clear();results.extend(rows)
            lines=['更新完成，并已通过启动器原生校验。']
            for row in rows:
                if row.get('kind')=='iloader':
                    if row.get('runtime_updated'):
                        lines.append(f"iLoader → {row.get('version')}，已替换：{', '.join(row.get('replaced') or [])}")
                    else:
                        # the launcher runtime is what actually runs; without it the
                        # version on the device has NOT really been upgraded
                        lines.append(f"iLoader 安装版已下载，但运行时未能从 MSI 解出，"
                                     f"实际运行的仍是原 {core.current_loader_version()}，未完成升级。")
                else:
                    lines.append(f"安装器本体 → {row.get('version')}，已替换 {len(row.get('applied') or [])} 项")
                    lines.append('请点右上角 × 关闭并重新打开安装器，使新版本生效。')
            self.message_var.set('\n'.join(lines))
            self.message.configure(fg=self.OK)
            self.guide.show_notice('更新已安装：' + names + '。请重启安装器使新版本生效。')
            self._refresh_controls()
            self.result=None
            self.guide._update_state=None
        def bad(exc):
            self.pending=False
            self.busy_action=''
            self.message_var.set('更新失败：' + str(exc))
            self.message.configure(fg=self.DANGER)
            self._refresh_controls()
        self.guide._run_background(work, ok, bad)

    def refresh(self):
        self._render_rows()

    def close(self):
        if self.pending:
            messagebox.showinfo('正在更新','请等下载/安装结束后再关闭本窗口。',parent=self.window)
            return
        try:
            self.window.grab_release()
        except tk.TclError:
            pass
        try:
            self.window.destroy()
        except tk.TclError:
            pass
        self.guide._update_dialog=None


FIRST_RUN_SECONDS = 5


class FirstRunIntro:
    """First-launch mandatory guide: modal, must stay for the whole countdown, close button appears bottom-right."""
    def __init__(self, parent, on_close=None, on_open_manual=None, seconds=FIRST_RUN_SECONDS):
        self.parent = parent
        self.on_close = on_close
        self.on_open_manual = on_open_manual
        self.seconds = max(1, int(seconds))
        self.deadline = None
        self.reached_bottom = False
        self._tick_after = None
        self._notice_until = 0.0
        self.ready = False
        win = self.window = tk.Toplevel(parent)
        win.title('首次启动必读 · 使用介绍 · 原创 ' + core.ORIGINAL_AUTHOR + ' · 修改 ' + core.MODIFIERS)
        win.transient(parent)
        win.configure(bg=BG)
        win.resizable(False, False)
        # header
        header = tk.Frame(win, bg=NAVY, padx=20, pady=12)
        header.pack(fill='x')
        left = tk.Frame(header, bg=NAVY)
        left.pack(side='left')
        tk.Label(left, text='▍首次启动必读 · 使用介绍', bg=NAVY, fg='white',
                 font=('Microsoft YaHei UI', 16, 'bold')).pack(anchor='w')
        tk.Label(left, text='第一次启动必须先看这份介绍：先把内容滑到最底部，再等右下角 5 秒倒计时结束，才能关闭。', bg=NAVY, fg='#9fd3e6',
                 font=('Microsoft YaHei UI', 9)).pack(anchor='w', pady=(3, 0))
        tk.Label(header, text=core.CREDITS, bg=NAVY, fg=GOLD,
                 font=('Microsoft YaHei UI', 9, 'bold')).pack(side='right', anchor='e')
        # body card with scrollable introduction text
        wrap = tk.Frame(win, bg=BG, padx=16, pady=12)
        wrap.pack(fill='both', expand=True)
        card = tk.Frame(wrap, bg='#0b1420', highlightthickness=1, highlightbackground=BORDER)
        card.pack(fill='both', expand=True)
        text = self.text = tk.Text(card, wrap='char', bd=0, relief='flat', bg='#0b1420', fg='#dbe9f6',
                                   font=('Microsoft YaHei UI', 10), padx=20, pady=14, spacing1=2, spacing3=4,
                                   insertbackground='#dbe9f6', cursor='arrow', width=52, height=16,
                                   selectbackground='#1d4e6b')
        bar = ttk.Scrollbar(card, orient='vertical', command=text.yview)
        text.configure(yscrollcommand=bar.set)
        bar.pack(side='right', fill='y')
        text.pack(side='left', fill='both', expand=True)
        Y = 'Microsoft YaHei UI'
        text.tag_configure('h1', font=(Y, 15, 'bold'), foreground='#ffffff', spacing1=4, spacing3=6)
        text.tag_configure('h2', font=(Y, 11, 'bold'), foreground=CYAN, spacing1=10, spacing3=3)
        text.tag_configure('body', font=(Y, 10), foreground='#dbe9f6', lmargin1=2, lmargin2=16, spacing1=2, spacing3=3)
        text.tag_configure('warn', font=(Y, 10, 'bold'), foreground='#ffd27a', lmargin1=2, lmargin2=16,
                           spacing1=4, spacing3=4)
        text.tag_configure('ok', font=(Y, 10), foreground='#8ee9c0', lmargin1=2, lmargin2=16, spacing1=2, spacing3=3)
        text.tag_configure('credit', font=(Y, 9, 'bold'), foreground=GOLD, spacing1=6, spacing3=2)
        text.tag_configure('tag', font=(Y, 9, 'bold'), foreground=ORANGE_HOT)
        lines = [
            ('欢迎使用 CROW 安装助手（乌鸦服 iPhone / iPad 安装向导）', 'h1'),
            (f'原创：卟啉君    修改者：王八、寒枭    随包 iLoader {core.current_loader_version()}', 'credit'),
            ('这份介绍只在第一次启动时出现。请花 1 分钟看完下面的关键提醒，倒计时结束后点右下角按钮即可进入主页面。', 'body'),
            ('一、首页左上角会自动识别你的手机', 'h2'),
            ('· 用能传数据的数据线连接 iPhone / iPad，解锁并停在主屏幕；弹出「信任此电脑」时点信任并输入锁屏密码。', 'body'),
            ('· 状态条会显示：设备已连接 · 机型、系统版本、芯片、内存、储存（可用空间）、电池，以及是否满足最低配置。', 'body'),
            ('· 点「查看详情 >>」可看完整设备配置、最低配置对比和下载空间评估；没连手机时点「刷新 >>」立即重测。', 'body'),
            ('二、第一次安装游戏：走橙色卡片 01', 'h2'),
            ('① 点首页橙色大卡片 01「用 iLoader 安装游戏」，向导会先校验随包游戏和工具，再检查电脑组件。', 'body'),
            ('② 第 2 步「连接设备」会自动做设备体检：系统 ≥ iOS/iPadOS 13.0、内存 ≥ 3 GB、可用储存 ≥ 8.6 GB（建议 12 GB）、电量 ≥ 20%。', 'body'),
            (f'③ 按屏幕 6 步提示走：连接设备 → 在随包 iLoader {core.current_loader_version()} 里亲自登录 Apple 账户并导入游戏 → 首次打开游戏 → 导入 24 项离线资源。', 'body'),
            ('④ 已经用全能签装好游戏、只想补资源：点卡片 02「已用全能签安装，只导入资源」，不需要登录 iLoader。', 'body'),
            ('三、续签与账号保护', 'h2'),
            ('· 游戏能玩后，点卡片 03「只配置续签」按提示续签；免费签名通常 7 天，到期前完成续签。', 'body'),
            ('· 已有角色请先备份 smc_login.json，不要卸载原游戏，不要改应用标识，不要把账号文件或配对文件发给别人。', 'body'),
            ('· 想换账号：在首页底部点「备份 / 切换账号」，先把当前账号导出成备份；换号时导入对应备份即可，导入前会自动备份当前账号，也可以一键导回。', 'body'),
            ('四、一定要记住的安全提醒', 'h2'),
            ('· 本向导不会索要你的 Apple 密码、验证码或证书；只在 iLoader 窗口里由你亲自登录。', 'warn'),
            ('· '+core.LOGIN_HINT_FULL.replace('\n', '\n· '), 'warn'),
            ('· 下载/安装约需 7.1 GB（安装包 3.60 GB + 离线资源 3.49 GB），另需约 1.5 GB 临时空间：手机至少留 8.6 GB，建议 12 GB。', 'warn'),
            ('· 电脑临时盘空间不足（错误 112）时，在 iLoader 步骤点「空间不足 / 错误 112」，换一个空间大的本地盘目录。', 'warn'),
            ('· 配置不达标或空间不足时，向导会弹窗提醒并默认不继续；请先按提示清理空间或更换设备。', 'warn'),
            ('五、卡住了怎么办', 'h2'),
            ('· 任何页面底部都有「安装诊断」「随包说明」「使用说明」「账号位置与备份」「复制求助信息」。', 'body'),
            ('· 首页右上角可点「切换背景」更换切页特效背景；点「使用说明」或下方按钮可打开完整教程。', 'body'),
            ('· 遇到报错先保留完整提示，按「安装诊断」里的步骤排查，或把「复制求助信息」的内容发给帮你排查的人。', 'body'),
        ]
        for text_value, tag in lines:
            text.insert('end', text_value + '\n', tag)
        text.configure(state='disabled')
        text.bind('<MouseWheel>', lambda e: (text.yview_scroll(int(-1 * (e.delta / 120)), 'units'), 'break')[1])
        text.bind('<Button-1>', lambda e: text.focus_set())
        # bottom bar: manual button left, countdown button bottom-right
        bottom = tk.Frame(win, bg=BG, padx=16, pady=12)
        bottom.pack(fill='x')
        ttk.Button(bottom, text='打开完整使用说明.txt', command=self.open_manual,
                   style='Soft.TButton').pack(side='left')
        tk.Label(bottom, text='提示：鼠标滚轮可继续向下阅读', bg=BG, fg=MUTED,
                 font=('Microsoft YaHei UI', 9)).pack(side='left', padx=12)
        self.close_button = ttk.Button(bottom, text='请先滑到最底部', command=self.try_close,
                                       style='Primary.TButton')
        self.close_button.state(['disabled'])
        self.close_button.pack(side='right')
        self.hint = tk.StringVar(value='滑到底部后开始 5 秒倒计时')
        tk.Label(bottom, textvariable=self.hint, bg=BG, fg='#ffd27a', font=('Microsoft YaHei UI', 9),
                 anchor='e').pack(side='right', padx=(0, 12))
        win.protocol('WM_DELETE_WINDOW', self.try_close)
        win.bind('<Escape>', lambda _e: self.try_close())
        win.bind('<Alt-F4>', lambda _e: self.try_close())
        # size and center over parent
        win.update_idletasks()
        sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
        w = min(max(780, win.winfo_reqwidth()), max(600, sw - 80))
        h = min(max(620, win.winfo_reqheight()), max(460, sh - 100))
        try:
            px, py = parent.winfo_rootx(), parent.winfo_rooty()
            pw, ph = parent.winfo_width(), parent.winfo_height()
            x = max(0, min(sw - w, px + (pw - w) // 2))
            y = max(0, min(sh - h - 40, py + (ph - h) // 2))
        except tk.TclError:
            x, y = max(0, (sw - w) // 2), max(0, (sh - h) // 2)
        win.geometry(f'{w}x{h}+{x}+{y}')
        win.deiconify()
        win.lift()
        try:
            win.attributes('-topmost', True)
        except tk.TclError:
            pass
        win.focus_force()
        self._grab()
        self._tick()

    def _grab(self):
        try:
            if not self.window.winfo_exists():
                return
            try:self.window.attributes('-topmost', False)
            except tk.TclError:pass
            self.window.grab_set()
            self.window.focus_force()
        except tk.TclError:
            try:self.window.after(80,self._grab)
            except tk.TclError:pass

    def open_manual(self):
        if callable(self.on_open_manual):
            try:
                self.on_open_manual()
            except Exception:
                pass

    def _at_bottom(self):
        try:
            top, bottom = self.text.yview()
            return float(bottom) >= 0.998
        except (tk.TclError, ValueError, TypeError):
            return False

    def _remaining(self):
        if self.deadline is None:
            return self.seconds
        return max(0, math.ceil(self.deadline - time.monotonic()))

    def _tick(self):
        self._tick_after = None
        try:
            if not self.window.winfo_exists():
                return
            if not self.reached_bottom:
                if not self._at_bottom():
                    self.ready = False
                    self.close_button.configure(text='请先滑到最底部')
                    self.close_button.state(['disabled'])
                    if time.monotonic() >= getattr(self,'_notice_until',0.0):
                        self.hint.set('滑到底部后开始 5 秒倒计时')
                    self._tick_after = self.window.after(100, self._tick)
                    return
                # reached the bottom: only now does the 5-second countdown start
                self.reached_bottom = True
                self._notice_until = 0.0
                self.deadline = time.monotonic() + self.seconds
            remaining = self._remaining()
            if remaining > 0:
                self.ready = False
                self.close_button.configure(text=f'关闭时间 {remaining} 秒')
                self.close_button.state(['disabled'])
                if time.monotonic() >= getattr(self,'_notice_until',0.0):
                    self.hint.set(f'已滑到最底部，请再等 {remaining} 秒')
                self._tick_after = self.window.after(100, self._tick)
            else:
                self.ready = True
                self.close_button.configure(text='我已阅读，关闭')
                self.close_button.state(['!disabled'])
                self.hint.set('倒计时结束，可以关闭了')
        except tk.TclError:
            pass

    def try_close(self):
        try:
            if not self.window.winfo_exists():
                return
            if not self.reached_bottom:
                self.hint.set('请先滑到最底部，再等 5 秒才能关闭。')
                self._notice_until = time.monotonic() + 2.2
                try:
                    self.window.lift()
                    self.window.focus_force()
                except tk.TclError:
                    pass
                return
            if self._remaining() > 0:
                self.hint.set('请先阅读使用介绍，倒计时结束后才能关闭。')
                self._notice_until = time.monotonic() + 2.2
                try:
                    self.window.lift()
                    self.window.focus_force()
                except tk.TclError:
                    pass
                return
            self._finish()
        except tk.TclError:
            pass

    def _finish(self):
        if self._tick_after is not None:
            try:
                self.window.after_cancel(self._tick_after)
            except Exception:
                pass
            self._tick_after = None
        try:
            self.window.grab_release()
        except tk.TclError:
            pass
        try:
            self.window.destroy()
        except tk.TclError:
            pass
        if callable(self.on_close):
            try:
                self.on_close()
            except Exception:
                pass


def launch_loader_selftest():
    """Start the bundled iLoader exactly as the wizard does, confirm a window appears, then close it."""
    import ctypes
    import hashlib
    import tempfile
    context=core.Context(Path(tempfile.gettempdir())/'crow-loader-test')
    runtime=core.verified_tool(context,'iloader_runtime')
    digest=hashlib.sha256(runtime.read_bytes()).hexdigest()
    process=platform_tools.launch_loader(context)
    user32=ctypes.windll.user32
    proc_type=ctypes.WINFUNCTYPE(ctypes.c_bool,ctypes.c_void_p,ctypes.c_void_p)
    user32.EnumWindows.argtypes=[proc_type,ctypes.c_void_p]
    user32.GetWindowThreadProcessId.argtypes=[ctypes.c_void_p,ctypes.POINTER(ctypes.c_ulong)]
    user32.GetWindowThreadProcessId.restype=ctypes.c_ulong
    user32.IsWindowVisible.argtypes=[ctypes.c_void_p]
    user32.IsWindowVisible.restype=ctypes.c_bool

    def visible_windows():
        found=[]
        def callback(hwnd,_):
            pid=ctypes.c_ulong()
            user32.GetWindowThreadProcessId(hwnd,ctypes.byref(pid))
            if pid.value==process.pid and user32.IsWindowVisible(hwnd):
                found.append(int(hwnd or 0))
            return True
        user32.EnumWindows(proc_type(callback),0)
        return found
    windows=[]
    deadline=time.time()+5
    while time.time()<deadline and process.poll() is None and not windows:
        time.sleep(0.25)
        windows=visible_windows()
    alive=process.poll() is None
    if alive:
        time.sleep(1)
        windows=windows or visible_windows()
    result={'loader_version':core.current_loader_version(),'runtime':runtime.name,
            'runtime_bytes':runtime.stat().st_size,'runtime_sha256':digest,
            'process_started':True,'alive_after_wait':alive,'window_detected':bool(windows),
            'pid':process.pid}
    if alive:
        process.terminate()
        try:process.wait(6)
        except Exception:process.kill();process.wait()
    result['closed_after_test']=process.poll() is not None
    result['exit_code']=process.poll()
    return result


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--self-test',action='store_true')
    parser.add_argument('--audit-files',type=Path)
    parser.add_argument('--inspect-components',action='store_true')
    parser.add_argument('--inspect-tools',type=Path)
    parser.add_argument('--check-ui',action='store_true')
    parser.add_argument('--check-transition',action='store_true')
    parser.add_argument('--check-device',action='store_true')
    parser.add_argument('--check-first-run',action='store_true')
    parser.add_argument('--check-account',action='store_true')
    parser.add_argument('--check-update',action='store_true')
    parser.add_argument('--test-launch-loader',action='store_true')
    parser.add_argument('--result-file',type=Path)
    args=parser.parse_args()
    if args.self_test or args.audit_files or args.inspect_components or args.inspect_tools or args.check_ui or args.check_transition or args.check_device or args.check_first_run or args.check_account or args.check_update or args.test_launch_loader:
        if args.self_test:
            import guide_tests
            result=guide_tests.run()
        elif args.check_ui:
            from update_tests import check_layout
            result=check_layout()
        elif args.check_transition:
            from update_tests import check_transition
            result=check_transition()
        elif args.check_device:
            from update_tests import check_device
            result=check_device()
        elif args.check_first_run:
            from update_tests import check_first_run
            result=check_first_run()
        elif args.check_account:
            from update_tests import check_account
            result=check_account()
        elif args.check_update:
            from update_tests import check_updates
            result=check_updates()
        elif args.test_launch_loader:
            result=launch_loader_selftest()
        elif args.inspect_tools:
            from unittest.mock import patch
            with patch('socket.socket',side_effect=AssertionError('network forbidden')),patch('subprocess.Popen',side_effect=AssertionError('process forbidden')):
                folder=core.locate_game_files(args.inspect_tools)
                context=core.Context(folder)
                tools={key:core.verified_tool(context,key).name for key in ('iloader_runtime','iloader','sidestore')}
                components=[platform_tools.verify_component(context,key).name for key in ('apple','webview','vcruntime')]
                help_text=(core.package_root()/'docs'/'全能签与账号指南.txt').read_text(encoding='utf-8-sig')
                if help_text!=onboarding.manual_text():raise RuntimeError('GUIDE_MISMATCH')
                result={'loader_version':core.current_loader_version(),'compact':core.compact_package(),'tools':tools,
                        'components':components,'offline_help_matches_ui':True,'device_operations':0}
        elif args.audit_files:
            from unittest.mock import patch
            context=core.Context(core.locate_game_files(args.audit_files))
            context.journal=Path(os.environ.get('TEMP',str(Path.home())))/('crow-audit-'+str(time.time_ns())+'.json')
            with patch('socket.socket',side_effect=AssertionError('network forbidden')),patch('subprocess.Popen',side_effect=AssertionError('process forbidden')):
                core.prepare_local_files(context)
            result={'local_files':'passed','network_and_process_guard':True,'device_operations':0}
        else:result=platform_tools.inspect()
        result['version']=core.VERSION
        if args.result_file:
            with args.result_file.open('x',encoding='utf-8') as out:json.dump(result,out,ensure_ascii=False,indent=2)
        return
    root=tk.Tk();Guide(root);root.mainloop()


if __name__=='__main__':main()
