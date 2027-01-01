"""Local, read-only troubleshooting for the guided installer.

Original work: 卟啉君. Revision for iLoader 2.4.9 and UI/flow fixes: 王八、寒枭.
"""
from dataclasses import dataclass
import re
import tkinter as tk
from tkinter import ttk
from urllib.parse import urlsplit
import webbrowser

import core


APPLE_STATUS = ('查看 Apple 系统状态', 'https://www.apple.com/support/systemstatus/')
APPLE_ACCOUNT = ('打开 Apple 账户管理', 'https://account.apple.com/')
APPLE_USB = ('查看 Apple 设备识别指引', 'https://support.apple.com/zh-cn/108643')
LOADER = ('查看 iLoader 项目', 'https://github.com/nab138/iloader')
STORE = ('查看 SideStore 排错指南', 'https://docs.sidestore.io/docs/troubleshooting')
VPN = ('查看猫咪开发者说明', 'https://github.com/jkcoxson/LocalDevVPN')
CROWS = ('查看 CROWS 社区服务状态', 'https://smc.horsecock.art/zh-Hans/')
MAX_ERROR = 1200


@dataclass(frozen=True)
class Topic:
    group: str
    title: str
    symptom: str
    steps: tuple[str, ...]
    retry: str
    links: tuple[tuple[str, str], ...] = ()


WINDOWS = '电脑与设备'
LOGIN = '登录与签名'
GAME = '安装与进服'
RENEW = 'SideStore 与续签'

TOPICS = {
    'files': Topic(WINDOWS, '解压不完整 / 文件校验失败',
        '向导打不开、提示缺文件、资源损坏或校验不一致。',
        ('把整个 ZIP 解压到有足够空间的本地磁盘，保留原文件夹结构。',
         '从解压后的目录双击「启动安装向导.exe」。若文件另存，选择同时含 IPA 和 extend.zip 的 game-files。',
         '同一个文件再次校验失败时，从原发布位置重新下载完整包。'),
        '回首页选择安装方式。小更新请先选择旧完整版或其中的 game-files（游戏文件夹）。'),
    'components': Topic(WINDOWS, 'iLoader 打不开 / 缺少 Windows 组件',
        '点击后没有窗口、出现空白窗口，或向导提示缺驱动、WebView2 或运行库。',
        (f'先完全退出原来打开的 iLoader。向导直接启动随包的 {core.current_loader_version()} 版。',
         '根据向导提示安装完整版中的官方组件。设备驱动用 iTunes，白屏时查网页显示组件（WebView2），缺运行库时点「运行库修复工具」。',
         '官方安装器要求重启时，先重启电脑，再打开本向导。'),
        '点「安装完成，重新检查」，回到设备步骤再打开 iLoader。', (LOADER,)),
    'usb': Topic(WINDOWS, '找不到 iPhone / iPad',
        '手机在充电，但向导或 iLoader 看不到设备；也可能卡在等待 USB。',
        ('解锁设备停在主屏幕，用支持数据传输的线直连电脑 USB 口。',
         '在手机上确认「信任此电脑」并输入锁屏密码。可用 Apple 设备或随包 iTunes 交叉检查。',
         '两边都看不到时换线或换 USB 口，按向导检查 Apple 驱动和连接服务。'),
        '确认电脑可以识别后点「检测设备」，在 iLoader 选择同一台手机。', (APPLE_USB,)),
    'apple_503': Topic(LOGIN, 'iLoader 登录 503 · Apple 认证请求',
        '发往 gsa.apple.com 的认证请求收到 HTTP 503。该请求暂时没得到可用响应，单凭截图无法判断影响范围或账户是否正常。',
        ('若另有明确的账号临时锁定或冷却提示，停止重复登录，按该提示等待；可查看「Apple 账户临时锁定 / 冷却期」。503 本身不能证明账号被锁。',
         '先查 Apple 系统状态。若账户服务异常，等恢复后再试；状态页正常也继续排查本机网络。',
         '确认电脑系统时间和时区正确。改用一条稳定网络，比如手机热点；如在用代理或加速器，可换到能直连的网络验证。',
         '若 Apple 账户网页也登录失败，先处理账户或网络；网页能登录但 iLoader 持续报 503，记下时间、iLoader 版本和 HTTP 状态码。'),
        '稍等后重开 iLoader，用原 Apple 账户手动登录一次。一直出现 503 时，用去除账号信息的报错向 iLoader 项目反馈。',
        (APPLE_STATUS, APPLE_ACCOUNT, LOADER)),
    'apple_locked': Topic(LOGIN, 'Apple 账户临时锁定 / 冷却期',
        '仅在 Apple、iLoader 的明确提示或针对该账户的诊断确认临时锁定时使用；单独一个 HTTP 503 不能确定。',
        ('停止反复登录或请求验证码。若已显示冷却截止时间，等待该时间结束后再手动尝试。',
         '没有准确截止时间时，不保证明天或固定 24 小时恢复。若提示出于安全原因锁定或停用，按 Apple 官方账户页面的解锁流程处理。',
         '等待期间，如已用全能签安装本包游戏，可从向导首页选「已用全能签安装，只导入资源」，无需再登录 iLoader。'),
        '以账户实际提示为准；等待结束后只手动试一次，仍失败就保留脱敏错误继续排查。', (APPLE_ACCOUNT, LOADER)),
    'apple_login': Topic(LOGIN, 'Apple 账户 / 验证码 / 登录超时',
        'iLoader 或 SideStore 提示密码不符、验证码未收到、网络超时或连接失败。',
        ('先在 Apple 账户网页确认同一个账号能够登录，并完成设备上的安全验证。',
         '在可信设备或可信号码上取当次验证码，根据 iLoader 或 SideStore 的提示填写。核对时间和网络后再试。',
         '遇到证书验证错误时先查时间和网络，保持系统的证书验证开启。分享报错前遮掉邮箱、验证码和会话信息。'),
        '用签名旧游戏的同一 Apple 账户重试。若报错处明确显示 gsa.apple.com 和 503，切到上面的 503 专项。',
        (APPLE_ACCOUNT, APPLE_STATUS)),
    'server_503': Topic(LOGIN, '其他服务返回 HTTP 503',
        '错误中显示 HTTP 503，但未确认来自 Apple 的 gsa.apple.com。',
        ('记下发生步骤和软件名，等待一会再手动重试。',
         '如果持续失败，换一条稳定网络并查看该软件的状态或排错说明。'),
        '确认是哪一项服务报错，再选择对应诊断。', (STORE, LOADER)),
    'disk_pc': Topic(GAME, 'iLoader 导入 IPA · Windows 错误 112',
        'iLoader 提示错误 112、临时目录空间不足或大 IPA 解包失败。',
        ('先为 Windows 系统盘留出启动空间，完全退出当前 iLoader。',
         '回向导点「空间不足 / 错误 112」，选择有足够空间的本地盘。',
         '重新导入同一个 IPA。临时盘设置只用于这次打开的 iLoader。'),
        'iLoader 明确显示安装成功后，再回向导自动检查。'),
    'sign': Topic(GAME, 'IPA 签名失败 / 应用打不开',
        'iLoader 未显示安装成功，或设备提示开发者未受信任、开发者模式未开启。',
        ('核对选中的设备、Apple 账户和向导给出的 IPA。覆盖时沿用旧游戏的应用标识，保留原游戏及备份。',
         '遇到应用数量、签名或账户限制时，先查看 iLoader 显示的原始错误，再按对应项目处理。',
         '设备提示开发者模式或信任开发者时，按 iOS 设置页指引完成。'),
        '看到 iLoader 安装成功且能打开游戏后，回向导核对。', (LOADER,)),
    'resources': Topic(GAME, '24 项资源导入中断 / 空间不足',
        '中途断线、设备存储不足，或向导还在读回核对资源。',
        ('确认设备可用空间，保持 USB 连接并解锁设备。',
         '在任务切换页彻底关闭游戏。资源未核对完成前保持关闭。',
         '回到原设备和原游戏，按向导重新检查并导入；若向导提供恢复入口，按当前提示处理。'),
        '看到 24 项全部读回验证并激活后，再打开游戏。'),
    'file_access': Topic(GAME, '在「文件」里找不到游戏 / 开启文件访问',
        '看不到游戏文件夹，或向导提示未确认文件共享。',
        ('打开一次游戏后从多任务划掉。在「文件」的「浏览」中选「我的 iPad」或「我的 iPhone」。搜索机动都市阿尔法的英文名 Super Mecha Champions。',
         '点向导上方「全能签与账号指南」→「只查账号文件」。若电脑能看到，先用「Apple 设备」保存一份游戏文稿中的登录文件。看不到不能判定账号丢失。',
         '在全能签的「资源」中选游戏安装包，点「签名」。查看「签名配置」或「更多设置」下方的「开启文件访问」。具体位置随版本变化。',
         '开关只影响新签的安装包。原账号没有备份时先停下，不要卸载、覆盖或多开。'),
        '参考「全能签与账号指南」中的「开启文件访问」。重新签名安装后再开一次游戏。',
        (('查看苹果电脑文件共享说明', 'https://support.apple.com/zh-cn/120402'),)),
    'account_location': Topic(GAME, '查找账号文件 / 备份旧角色',
        '需要找登录文件、迁移账号或区分两份同名游戏。',
        ('先划掉游戏。打开「文件」→「浏览」→「我的 iPad」或「我的 iPhone」→ Super Mecha Champions（机动都市阿尔法）。',
         '在第一层找 smc_login.json。看不到扩展名时搜 smc_login。长按文件并拷贝到游戏目录之外，不要移动原件。',
         '同名游戏先核对版本与完整应用标识。向导的「只查账号文件」只检查文件信息，不会生成备份。请勿分享登录文件。',
         '需要查看向导在电脑上保存的副本时，在底部点「电脑账号备份」。'),
        '点底部「账号位置与备份」查看实机目录示例和导入注意事项。'),
    'external_resources': Topic(GAME, '全能签安装 / 游戏内扩展包下载失败',
        'IPA 已经安装并可启动，但游戏里的扩展资源下载失败，或旧向导卡在 iLoader。',
        ('首页选「已用全能签安装，只导入资源」。USB 连接并信任电脑，明确选择手机上的目标游戏。此路径不打开 iLoader、不登录 Apple，也不配置 SideStore。',
         '仍须通过应用版本、构建号和文件共享核验，并打开游戏一次后从多任务划掉；然后导入随包 24 项离线资源并读回校验。',
         '手动导入时，从 game-files 取 extend.zip，解压后把 24 项资源放入目标游戏 Documents/extend，避免多套一层 extend。请先备份账号，保留旧资源。',
         '若签名时改成了其他应用标识，或文件共享被关闭，向导会停止，请核对签名设置或用能访问该应用文档的文件工具按手动说明导入。'),
        '资源来自随包 extend.zip；不要依赖游戏内旧扩展下载入口。签名是否持续有效由你的证书决定。'),
    'lobby': Topic(GAME, '游戏进不去 / 大厅模型异常',
        '游戏能启动，但找不到 Crows、进大厅超时，或机甲和驾驶员模型显示不全。',
        ('确认选服页选中 Crows，并确认当前网络能连到服务器。',
         '确认向导已完成 24 项资源读回验证；资源未完成时回到导入步骤。',
         '查看社区服务状态。持续异常时记录区服、时间、游戏画面及已通过的验证步骤。'),
        '重新进大厅，核对机甲或驾驶员 3D 模型，再开始配置续签。', (CROWS,)),
    'store_account': Topic(RENEW, 'SideStore 未登录 / Anisette 错误',
        'SideStore 报 1004（未登录）、1412（Anisette 请求失败），或登录后无法刷新。',
        ('1004：在 SideStore 设置登录原来签名游戏的 Apple 账户。',
         '1412：先检查设备网络；持续失败时按 SideStore 文档从应用自带列表选择另一个 Anisette 服务器。',
         '能登录后先在 My Apps 刷新 SideStore 自己，等它完成并重开。'),
        'SideStore 自身刷新成功后，再回向导继续复制游戏 IPA。', (STORE,)),
    'pair': Topic(RENEW, '配对无效 / SideStore 1006',
        'SideStore 不能识别设备、配对失效，或 iOS 更新后刷新失败。',
        ('USB 接回当前设备，在 iLoader 选择同一台设备。用 Manage Pairing File 给 SideStore 点 Place。',
         '回向导核对文件，再在 SideStore 的 Pairing File Management 导入本机 RemotePairing-Only.mobiledevicepairing。',
         '将 Remote 设为 Preferred，划掉并重开 SideStore。'),
        '保持 Wi-Fi 与 LocalDevVPN，确认 SideStore 实际能刷新。配对文件留在自己的设备上。', (STORE,)),
    'vpn': Topic(RENEW, 'LocalDevVPN 未连接 / SideStore 1414',
        '找不到本地隧道、SideStore 报 1414，或手机只开着移动数据。',
        ('本地连接工具「猫咪」（LocalDevVPN）已从苹果商店下架。以前下载过的玩家可在已购项目里尝试恢复。未安装时请在首页点「只配置续签」→「电脑续签」。',
         '已装好的玩家先连无线网络（Wi-Fi），打开猫咪，点「连接（Connect）」，按提示允许添加虚拟专用网络（VPN）。',
         '如其他 VPN 正在占用连接，可先手动断开，再连 LocalDevVPN。仍失败时检查配对文件。'),
        '返回 SideStore 的 My Apps 重试，等刷新明确成功。', (VPN, STORE)),
    'store_import': Topic(RENEW, 'SideStore 导入大 IPA 闪退',
        '导入时被退回主屏幕，或提示空间不足。可用储存空间与运行内存是两项检查。',
        ('在 iPhone/iPad 储存空间和 SideStore 的 Storage Explorer 看占用，先保留现有游戏、存档和配对文件。',
         'Clear Data Cache… 会清除临时文件及已卸载应用的备份；先核对再决定是否使用。',
         f'曾有一台 iPhone 用旧版 iLoader 2.4.1、原 Apple 账户和原应用标识覆盖 SideStore 后成功。本包使用 {core.current_loader_version()}，不能保证解决闪退。'
         '如果 Apple ID 登录时报错，先区分账户、网络、Apple 服务状态和 iLoader 版本问题，并保留具体报错；也可能是 iLoader 需要更新，可查看上方「iLoader 项目」页面的新版本。'),
        '覆盖后重新检查配对并刷新 SideStore，再导入同一游戏 IPA。', (STORE,)),
    'renew': Topic(RENEW, '拔线刷新失败 / 签名已过期',
        'USB 拔掉后刷新失败、剩余天数没变化，或 SideStore 已经打不开。',
        ('还可打开 SideStore 时，保持 Wi-Fi 和 LocalDevVPN，进入 My Apps，点天数或 Refresh All。',
         '成功后同时核对游戏和 SideStore 的天数，并实际打开游戏；免费账户的签名通常为 7 天。',
         'SideStore 已过期打不开时，用 USB 接回电脑，沿用原 Apple 账户和应用标识覆盖安装，保留原游戏。'),
        '回到拔线步骤，看到刷新和游戏启动都成功，再确认完成。', (STORE,)),
}


STAGES = {
    'intro': 'files', 'components': 'components', 'connect': 'usb', 'choose': 'usb',
    'sign': 'apple_login', 'init': 'sign', 'resources': 'resources', 'game_ready': 'lobby',
    'manual_finish': 'renew', 'renew_options': 'renew', 'pc_verified': 'renew', 'store_install': 'apple_login', 'store_pair': 'pair',
    'vpn': 'vpn', 'store_login': 'store_account', 'store_import': 'store_import',
    'unplug': 'renew', 'finish': 'renew',
    'external_finish': 'external_resources',
}
DEVICE_ERRORS = {'nodeviceconnectederror', 'notpairederror', 'passwordrequirederror'}
HTTP_503 = re.compile(r'\bhttp(?:\s+status(?:\s+server\s+error)?\s*)?\s*\(?503\b|\b503\s+service\b', re.I)
FAILED_URL = re.compile(r'''[^:;()<>\r\n]{0,70}\)?\s*for\s+url\s*[:=]?\s*\(?\s*(https?://[^\s()<>"']+)''', re.I)
CODES = {'1004': 'store_account', '1006': 'pair', '1412': 'store_account', '1414': 'vpn'}


def topic_for_stage(stage: str, kind: str = '') -> str:
    if kind.casefold() in DEVICE_ERRORS:
        return 'usb'
    return STAGES.get(stage, 'files')


def identify_error(text: str) -> str | None:
    """Return a fixed article ID; keep pasted error text out of workflow and reports."""
    text = text[:MAX_ERROR].strip()
    if re.search(r'(?:Apple|苹果|账户|账号|account)',text,re.I) and re.search(
            r'临时锁定|暂时锁定|冷却期|temporarily\s+locked',text,re.I):
        return 'apple_locked'
    if re.search(r'文件共享|文件访问|找不到.{0,16}(?:文件夹|游戏目录)|(?:没有|看不到).{0,12}文件夹|UIFileSharingEnabled',text,re.I):
        return 'file_access'
    if re.search(r'smc_login|账号文件|账号位置|登录文件|备份账号|账号备份',text,re.I):
        return 'account_location'
    if re.search(r'扩展(?:资源)?包.*下载失败|全能签',text):
        return 'external_resources'
    status = HTTP_503.search(text)
    if text == '503' or status:
        failed = FAILED_URL.match(text, status.end()) if status else None
        if failed:
            try:
                target = urlsplit(failed[1].rstrip('.,'))
                if target.scheme == 'https' and target.netloc.casefold() in {'gsa.apple.com', 'gsa.apple.com:443'}:
                    return 'apple_503'
            except ValueError:
                pass
        return 'server_503'
    if text == '112' or re.search(r'(?:winerror\s*|错误\s*)112\b|\bWindows\b[^\r\n]*磁盘空间不足', text, re.I):
        return 'disk_pc'
    if text in CODES:
        return CODES[text]
    match = re.search(r'\bSideStore\.OperationError\s*\(?\s*(1004|1006|1412|1414)\b', text, re.I)
    return CODES[match[1]] if match else None


NAVY = '#102a43'
BG = '#edf3f7'
CARD = '#ffffff'
BORDER = '#d5e2eb'
INK = '#16324a'
BODY = '#3f5d76'
TEAL = '#0b7a73'
TEAL_DARK = '#065e59'


class DiagnosticsWindow:
    def __init__(self, parent, topic):
        self.window = tk.Toplevel(parent)
        self.window.title('安装诊断 · ' + core.CREDITS)
        self.window.transient(parent)
        self.window.configure(bg=BG)
        self.window.geometry('960x690')
        self.window.minsize(760, 540)
        style = ttk.Style(self.window)
        style.configure('Diag.TFrame', background=BG)
        style.configure('Diag.TLabel', background=BG, foreground=INK, font=('Microsoft YaHei UI', 10))
        style.configure('Diag.TButton', padding=(11, 6), background=CARD, foreground=INK,
                        bordercolor=BORDER, lightcolor=CARD, darkcolor=CARD, font=('Microsoft YaHei UI', 9))
        style.map('Diag.TButton', background=[('active', '#e2f1ef')], bordercolor=[('active', '#9cc9c5')])
        style.configure('DiagPrimary.TButton', padding=(14, 7), background=TEAL, foreground='white',
                        bordercolor=TEAL, lightcolor=TEAL, darkcolor=TEAL, font=('Microsoft YaHei UI', 10, 'bold'))
        style.map('DiagPrimary.TButton', background=[('active', TEAL_DARK)])
        style.configure('Diag.Treeview', background=CARD, fieldbackground=CARD, foreground=INK,
                        rowheight=31, font=('Microsoft YaHei UI', 10), borderwidth=0)
        style.map('Diag.Treeview', background=[('selected', TEAL)], foreground=[('selected', 'white')])
        header = tk.Frame(self.window, bg=NAVY, padx=20, pady=12)
        header.pack(fill='x')
        tk.Label(header, text='安装诊断', bg=NAVY, fg='white',
                 font=('Microsoft YaHei UI', 17, 'bold')).pack(side='left')
        tk.Label(header, text=f'{core.CREDITS}   ·   iLoader {core.current_loader_version()}', bg=NAVY, fg='#a9d6d3',
                 font=('Microsoft YaHei UI', 9)).pack(side='right')
        frame = ttk.Frame(self.window, padding=(18, 14, 18, 14), style='Diag.TFrame')
        frame.pack(fill='both', expand=True)
        ttk.Label(frame, text='按步骤选遇到的问题，或粘贴报错的第一行查找。', style='Diag.TLabel').pack(anchor='w', pady=(0, 10))
        search = ttk.Frame(frame, style='Diag.TFrame')
        search.pack(fill='x', pady=(0, 4))
        limit = self.window.register(lambda proposed: len(proposed) <= MAX_ERROR)
        self.entry = ttk.Entry(search, validate='key', validatecommand=(limit, '%P'), font=('Microsoft YaHei UI', 10))
        self.entry.pack(side='left', fill='x', expand=True, ipady=3)
        self.entry.bind('<Return>', lambda _: self.search())
        ttk.Button(search, text='查找错误', command=self.search, style='DiagPrimary.TButton').pack(side='left', padx=(8, 0))
        self.hint = tk.StringVar(value='可直接输入 503、112、1004、1006、1412 或 1414；完整错误行可区分 Apple 503。')
        tk.Label(frame, textvariable=self.hint, bg='#e7f1f5', fg='#36546d', anchor='w', justify='left',
                 padx=10, pady=5, wraplength=680, font=('Microsoft YaHei UI', 9)).pack(fill='x', pady=(6, 10))
        panes = ttk.Panedwindow(frame, orient='horizontal')
        panes.pack(fill='both', expand=True)
        left = tk.Frame(panes, bg=CARD, highlightthickness=1, highlightbackground=BORDER)
        panes.add(left, weight=0)
        self.tree = ttk.Treeview(left, show='tree', selectmode='browse', height=18, style='Diag.Treeview')
        self.tree.column('#0', width=300, minwidth=210, stretch=True)
        bar = ttk.Scrollbar(left, orient='vertical', command=self.tree.yview)
        self.tree.configure(yscrollcommand=bar.set)
        bar.pack(side='right', fill='y')
        self.tree.pack(side='left', fill='both', expand=True)
        right = tk.Frame(panes, bg=CARD, highlightthickness=1, highlightbackground=BORDER, padx=16, pady=12)
        panes.add(right, weight=1)
        self.title = tk.StringVar()
        tk.Label(right, textvariable=self.title, wraplength=430, bg=CARD, fg=INK, justify='left', anchor='w',
                 font=('Microsoft YaHei UI', 14, 'bold')).pack(anchor='w', pady=(0, 6))
        self.links = ttk.Frame(right)
        self.links.pack(side='bottom', fill='x', pady=(8, 0))
        content = tk.Frame(right, bg=CARD)
        content.pack(fill='both', expand=True)
        self.article = tk.Text(content, wrap='char', font=('Microsoft YaHei UI', 10),
                               relief='flat', padx=4, pady=4, state='disabled', width=24, height=8,
                               bg=CARD, fg=BODY, spacing1=2, spacing3=4, cursor='arrow')
        scrollbar = ttk.Scrollbar(content, command=self.article.yview)
        self.article.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side='right', fill='y')
        self.article.pack(side='left', fill='both', expand=True)
        self.article.tag_configure('heading', font=('Microsoft YaHei UI', 10, 'bold'), foreground=TEAL_DARK,
                                   spacing1=8, spacing3=2)
        self.tree.tag_configure('group', font=('Microsoft YaHei UI', 10, 'bold'), foreground=TEAL_DARK)
        groups = {}
        for key, row in TOPICS.items():
            if row.group not in groups:
                groups[row.group] = self.tree.insert('', 'end', text='  ' + row.group, open=True, tags=('group',))
            self.tree.insert(groups[row.group], 'end', iid=key, text='   ' + row.title)
        self.tree.bind('<<TreeviewSelect>>', self.selection_changed)
        self.choose(topic)
        self.window.focus_set()

    def search(self):
        key = identify_error(self.entry.get())
        self.entry.delete(0, 'end')
        if key:
            self.choose(key)
            self.hint.set('已定位。若现象不同，可在左边换一个问题。')
        else:
            self.hint.set('没有对应的错误码。请按发生问题的步骤，在左边选择现象。')

    def selection_changed(self, _event):
        selected = self.tree.selection()
        if selected and selected[0] in TOPICS:
            self.display(selected[0])

    def choose(self, key):
        self.tree.selection_set(key)
        self.tree.focus(key)
        self.tree.see(key)
        self.display(key)

    def display(self, key):
        row = TOPICS[key]
        self.title.set(row.title)
        self.article.configure(state='normal')
        self.article.delete('1.0', 'end')
        self.article.insert('end', '你看到的现象\n', 'heading')
        self.article.insert('end', row.symptom + '\n\n')
        self.article.insert('end', '按顺序检查\n', 'heading')
        self.article.insert('end', '\n\n'.join(f'{i}. {step}' for i, step in enumerate(row.steps, 1)))
        self.article.insert('end', '\n\n回到哪一步\n', 'heading')
        self.article.insert('end', row.retry)
        self.article.configure(state='disabled')
        self.article.yview_moveto(0)
        for child in self.links.winfo_children():
            child.destroy()
        for i, (label, url) in enumerate(row.links):
            ttk.Button(self.links, text=label, command=lambda target=url: webbrowser.open(target), style='Diag.TButton').grid(
                row=i // 2, column=i % 2, sticky='w', padx=(0, 6), pady=2)
