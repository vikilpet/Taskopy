
import time
import sys
import os
import importlib
import traceback
import threading
import inspect
import types
import wx.adv
import wx
import schedule
import keyboard
import win32api
import win32gui
import win32con
from win32con import VK_MENU, VK_SHIFT, VK_CONTROL, WM_KEYDOWN, WM_KEYUP \
, WM_SYSKEYDOWN, WM_SYSKEYUP
import win32file
import win32evtlog
import gc
import argparse
import msvcrt
import queue
import pythoncom
import plugins.winapi as winapi
import atexit
import subprocess
from plugins.constants import *
from plugins.tools import *
from plugins.tools import _tlog, _thread_pop
from plugins.plugin_filesystem import *
from plugins.plugin_system import *
from plugins.plugin_system import _idle_millis
from plugins.plugin_process import *
from plugins.plugin_http_server import http_server_start
from plugins.plugin_hotkey import GlobalHotKeys
from resources.languages import Language

# Docs:
# https://docs.python.org/3/library/threading.html
# https://github.com/boppreh/keyboard
# https://schedule.readthedocs.io/en/stable/
APP_SETTINGS = (
	('dev', False)
	, ('language', 'en')
	, ('menu_hotkey', None)
	, ('editor', 'notepad.exe')
	, ('server_ip', '127.0.0.1')
	, ('server_port', 8275)
	, ('white_list', '127.0.0.1')
	, ('server_silent', True)
	, ('hide_console', False)
	, ('kiosk', False)
	, ('kiosk_key', 'shift')
	, ('log_file_name', tcon.DATE_STR_FILE_SHORT)
)
TASK_OPTIONS = (
	('task_name', None)
	, ('task_name_full', None)
	, ('task_func_name', None)
	, ('task', True)
	, ('menu', True)
	, ('hotkey', None)
	, ('hotkey_suppress', True)
	, ('hotkey_nb', None)
	, ('schedule', None)
	, ('active', True)
	, ('startup', False)
	, ('sys_startup', False)
	, ('left_click', False)
	, ('log', True)
	, ('single', True)
	, ('running', False)
	, ('submenu', None)
	, ('result', False)
	, ('http', False)
	, ('timeout', 60)
	, ('http_dir', None)
	, ('http_re', ())
	, ('http_white_list', None)
	, ('err_threshold', 0)
	, ('err_counter', False)
	, ('idle', None)
	, ('on_load', False)
	, ('rule', None)
	, ('last_start', None)
	, ('date', None)
	, ('event_log', None)
	, ('event_xpath', '*')
	, ('on_exit', False)
	, ('hyperactive', False)
	, ('on_file_change', None)
	, ('on_dir_change', None)
	, (
		'on_dir_change_flags'
		, (
			win32con.FILE_NOTIFY_CHANGE_FILE_NAME
			| win32con.FILE_NOTIFY_CHANGE_DIR_NAME
			| win32con.FILE_NOTIFY_CHANGE_ATTRIBUTES
			| win32con.FILE_NOTIFY_CHANGE_SIZE
			| win32con.FILE_NOTIFY_CHANGE_LAST_WRITE
			| win32con.FILE_NOTIFY_CHANGE_SECURITY
		)
	)
	, ('on_file_change_flags', tcon.FILE_NOTIFY_CHANGE_LAST_WRITE)
	, ('every', ())
	, ('_call_count', 0)
	, ('_last_err', '')
	, ('_params', {})
	, ('on_any_key', False)
	, ('_tid', False)
	, ('_caller', '')
	, ('menu_hint', '')
)
_WEEKDAY_HUMAN = {
	'day': 'day'
	, 'sun': 'sunday'
	, 'sunday': 'sunday'
	, 'mon': 'monday'
	, 'monday': 'monday'
	, 'tue': 'tuesday'
	, 'tuesday': 'tuesday'
	, 'wed': 'wednesday'
	, 'wednesday': 'wednesday'
	, 'thu': 'thursday'
	, 'thursday': 'thursday'
	, 'fri': 'friday'
	, 'friday': 'friday'
	, 'sat': 'saturday'
	, 'saturday': 'saturday'
}
_TIME_UNIT_HUMAN = {
	's': 'seconds'
	, 'sec': 'seconds'
	, 'second': 'seconds'
	, 'seconds': 'seconds'
	, 'm': 'minutes'
	, 'min': 'minutes'
	, 'minute': 'minutes'
	, 'minutes': 'minutes'
	, 'h': 'hours'
	, 'hr': 'hours'
	, 'hour': 'hours'
	, 'hours': 'hours'
}
_EVERY_PATTERNS = {
	re.compile(rf'^(\d+)\s*({"|".join(_TIME_UNIT_HUMAN)})$'): 'time_int'
	, re.compile(rf'^(\d+)\s*(to|-)\s*(\d+)\s*({"|".join(_TIME_UNIT_HUMAN)})$'): 'time_int_rnd'
	, re.compile(rf'^({"|".join(_WEEKDAY_HUMAN)})\s+(\d{{2}}:\d{{2}})$'): 'day'
	, re.compile(r'^(m|min|minute|h|hr|hour)\s*(\:\d+)$'): 'time_day'
}
crontab:types.ModuleType|None = None
sett:Settings = Settings(ini_file='')
lang:Language = None

PLUGIN_SOURCE = 'plugins\\*.py'



class HookKB:

	def __init__(self):
		self.hook_id = None
		self.hook_proc_ref = None
		self.tid:int = 0
		self.shift_is_pressed:bool = False
		self.ctrl_is_pressed:bool = False
		self.alt_is_pressed:bool = False
		self.last_input_time:dtime = dtime.min
	
	def install_hook(self):
		r'''
		Installs a `WH_KEYBOARD_LL` hook that watches for hotkeys.
		'''

		def _low_level_keyboard_proc(nCode, wParam, lParam):
			if nCode == win32con.HC_ACTION:
				kb = ctypes.cast(lParam,
					ctypes.POINTER(winapi.KBDLLHOOKSTRUCT)).contents
				app.que_hook.put((
					wParam
					, kb.vkCode
					, kb.scanCode
					, kb.flags
				))
			return winapi.user32.CallNextHookEx(0, nCode
			, wParam, lParam)

		self.hook_proc_ref = winapi.HOOKPROC(_low_level_keyboard_proc)
		module_handle = winapi.kernel32.GetModuleHandleW(None)
		self.hook_id = winapi.user32.SetWindowsHookExW(
			win32con.WH_KEYBOARD_LL
			, self.hook_proc_ref
			, module_handle
			, 0
		)
		if not self.hook_id:
			raise Exception('Hook error: ' + winapi.get_last_error())
WM_EVENTS = {WM_KEYDOWN, WM_KEYUP, WM_SYSKEYDOWN, WM_SYSKEYUP}
CTRL_KEYS = {win32con.VK_LCONTROL, win32con.VK_RCONTROL}
SHIFT_KEYS = {win32con.VK_LSHIFT, win32con.VK_RSHIFT}
ALT_KEYS = {win32con.VK_LMENU, win32con.VK_RMENU}
KEY_DOWN = {win32con.WM_KEYDOWN, win32con.WM_SYSKEYDOWN}

def key_name(vkCode, scanCode, flags)->str:
	r'''
	Returns nice name: 'shift', 'ctrl', 'alt', 'a', 'enter', ...
	The difference between the right and left keys is ignored.  
	*key* - `winapi.KBDLLHOOKSTRUCT` instance.  
	'''
	extended = bool(flags & 0x01)
	if vkCode in (win32con.VK_RSHIFT, win32con.VK_RCONTROL, win32con.VK_RMENU):
		extended = False
	if 0x41 <= vkCode <= 0x5A:
		return chr(vkCode).lower()
	if 0x30 <= vkCode <= 0x39:
		return chr(vkCode)
	oem_map = {
		tcon.VK_OEM_1:      ';',
		tcon.VK_OEM_2:      '/',
		tcon.VK_OEM_3:      '`',
		tcon.VK_OEM_4:      '[',
		tcon.VK_OEM_5:      '\\',
		tcon.VK_OEM_6:      ']',
		tcon.VK_OEM_7:      "'",
		tcon.VK_OEM_PLUS:   '=',
		tcon.VK_OEM_MINUS:  '-',
		tcon.VK_OEM_PERIOD: '.',
		tcon.VK_OEM_COMMA:  ',',
		tcon.VK_OEM_102:    '<',
	}
	if vkCode in oem_map: return oem_map[vkCode]
	lparam_raw = ((scanCode << 16) | (int(extended) << 24)) & 0xFFFFFFFF
	if lparam_raw & 0x80000000:
		lparam = lparam_raw - 0x100000000
	else:
		lparam = lparam_raw
	buf = ctypes.create_unicode_buffer(64)
	length = winapi.user32.GetKeyNameTextW(
			ctypes.c_long(lparam),
			buf,
			len(buf)
		)
	if length > 0:
		name = buf.value.strip()
		if len(name) == 1:
			name = name.lower()
		else:
			name = (
				name.lower()
				.replace('control', 'ctrl')
				.replace('right ', '')
				.replace('left ', '')
			)
		return name
	return f'VK_{vkCode:02X}'

def hook_consumer(data:tuple):

	def run_any_key_task():
		for task in tasks.on_any_key:
			tasks.run_task(
				task
				, caller=CALLER_HOTKEY
				, data=(
					key_name(vkCode, scanCode, flags)
					, 'down' if wParam in KEY_DOWN else 'up'
				)
			)

	try:
		wParam, vkCode, scanCode, flags = data
		if not wParam in WM_EVENTS: return
		if flags & (win32con.LLKHF_INJECTED | win32con.LLKHF_LOWER_IL_INJECTED):
			return
		hook_kb = tasks.hook_kb
		hook_kb.last_input_time = dtime.now()
		is_down = wParam in KEY_DOWN
		if vkCode in CTRL_KEYS:
			hook_kb.ctrl_is_pressed = is_down
			run_any_key_task()
			return
		if vkCode in SHIFT_KEYS:
			hook_kb.shift_is_pressed = is_down
			run_any_key_task()
			return
		if vkCode in ALT_KEYS:
			hook_kb.alt_is_pressed = is_down
			run_any_key_task()
			return
		if not is_down:
			run_any_key_task()
			return
		candidates = tasks.hotkeys_nb.get(vkCode, ())
		for modifiers, task in candidates:
			if not modifiers:
				if hook_kb.shift_is_pressed or hook_kb.ctrl_is_pressed \
				or hook_kb.alt_is_pressed:
					continue
				tasks.run_task(task, caller=CALLER_HOTKEY)
				break
			if VK_CONTROL in modifiers:
				if not hook_kb.ctrl_is_pressed: continue
			else:
				if hook_kb.ctrl_is_pressed: continue
			if VK_SHIFT in modifiers:
				if not hook_kb.shift_is_pressed: continue
			else:
				if hook_kb.shift_is_pressed: continue
			if VK_MENU in modifiers:
				if not hook_kb.alt_is_pressed: continue
			else:
				if hook_kb.alt_is_pressed: continue
			tasks.run_task(task, caller=CALLER_HOTKEY)
			break
		run_any_key_task()
	except:
		dev_print('hook_consumer exception:' + str_indent(exc_text(0)))

def msg_listener(tasks):
	r'''
	Runs a simple GetMessage/Translate/Dispatch loop.
	'''
	tasks.hook_kb = HookKB()
	tasks.hook_kb.tid = win32api.GetCurrentThreadId()
	tasks.hook_kb.install_hook()
	msg = ctypes.wintypes.MSG()
	while winapi.user32.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
		winapi.user32.TranslateMessage(ctypes.byref(msg))
		winapi.user32.DispatchMessageW(ctypes.byref(msg))

def ttprint(*msgs, **kwargs):
	r'''
	Just add `tname='app'`
	'''
	tprint(*msgs, tname='app', with_parent=True)


class Tasks:
	''' Tasks from the crontab and their properties '''
	REGEX_DATE = re.compile(r'^(\d\d\d\d|\*)\.(\d\d|\*)\.(\d\d|\*)\s+(\d\d|\*)\:(\d\d|\*)$')

	def __init__(self):
		self.enabled = True
		self.task_dict = {}
		self.task_list_menu = []
		self.task_list_submenus = []
		self.task_list_startup = []
		self.task_list_left_click = []
		self.task_list_sys_startup = []
		self.task_list_http = []
		self.task_list_idle = []
		self.task_list_crontab_load = []
		self.task_list_exit = []
		self.dir_change_stop = {}
		self.event_handlers:list = []
		self.idle_min:int = 0
		self.http_server = None
		self.global_hk:GlobalHotKeys = None
		self.hotkeys_nb:dict = {}
		self.hook_kb:HookKB = None
		self.version:str = dtime.now().strftime('%Y.%m.%d %H:%M:%S.%f')
		self.on_any_key:list = []
		self._is_alive:bool = True
		for task_func_name in dir(crontab):
			if task_func_name.startswith('_'): continue
			task_func = getattr(crontab, task_func_name)
			if not isinstance(task_func, types.FunctionType): continue
			if (
				(not getattr(task_func, TASK_ATTR, False))
				and (task_func.__module__ != 'crontab')
			): continue
			task:dict = dict()
			params:dict = inspect.signature(task_func).parameters
			for opt, opt_def in TASK_OPTIONS:
				param = params.get(opt)
				if param is None:
					task[opt] = opt_def
				else:
					task[opt] = param.default
			if not task['task']: continue
			if not task['active']: continue
			task['_params'] = tuple(p.lower() for p in params.keys())
			self.task_dict[task_func_name] = task
			task['task_func'] = task_func
			task['task_func_name'] = task_func_name
			if task['task_name']:
				task['task_name_full'] = f'{task_func_name} ({task["task_name"]})'
			else:
				task['task_name'] = func_name_human(task_func_name)
				task['task_name_full'] = task['task_name']
	
	def start_listeners(self):
		if app.is_cmd_task: return
		for task in self.task_dict.values():
			if task['startup']:
				self.task_list_startup.append(task)
			if task['sys_startup']:
				self.task_list_sys_startup.append(task)
			if task['on_load']:
				self.task_list_crontab_load.append(task)
			if task['on_exit']:
				self.task_list_exit.append(task)
			if task['schedule']: self.add_schedule(task)
			if task['on_file_change']:
				self.add_dir_change_watch(task, is_file=True
				, path=task['on_file_change'])
			if task['on_dir_change']:
				self.add_dir_change_watch(task, is_file=False
				, path=task['on_dir_change'])
			if task['event_log']: self.add_event_handler(task)
			if task['left_click']:
				self.task_list_left_click.append(task)
				app.taskbaricon.Bind(
					wx.adv.EVT_TASKBAR_LEFT_DOWN
					, lambda evt, t=task['task_func_name']:
						self.run_task(task_func_name=t, caller=CALLER_LEFT_CLICK)
				)
			if task['every']: self.add_every(task)
			if task['date']: self.add_schedule_date(task)
			if task['hotkey']: self.add_hotkey(task)
			if task['hotkey_nb']: self.add_hotkey_nb(task)
			if task['menu']:
				submenu = None
				submenu = task['submenu']
				if submenu:
					task['task_name_submenu'] = task['task_name']
				elif '__' in task['task_func_name']:
					submenu, sm_name = task['task_func_name'].split('__', maxsplit=1)
					sm_name = sm_name.replace('_', ' ')
					if not sm_name[0].isupper(): sm_name = sm_name.capitalize()
					task['task_name_submenu'] = sm_name
				if submenu:
					submenu = submenu.replace('_', ' ')
					if not submenu[0].isupper(): submenu = submenu.capitalize()
					for m in self.task_list_submenus:
						if m[0] == submenu:
							m[1].append(task)
							break
					else:
						self.task_list_submenus.append((submenu, [task]))
				else:
					self.task_list_menu.append(task)
			if task['http'] != False:
				if task['http'] == True:
					http_re = (
						''.join(('^', task['task_func_name'], '$')),
					)
				else:
					http_re = task['http']
					if not is_iter(http_re): http_re = (task['http'],)
				task['http_re'] = tuple(re.compile(p) for p in http_re)
				if not task['http_dir']:
					task['http_dir'] = temp_dir()
				self.task_list_http.append(task)
				if (wl := task['http_white_list']):
					if isinstance(wl, str):
						task['http_white_list'] = []
						for ip in wl.split(','):
							task['http_white_list'].append(ip.strip())
			if task['idle']: self.add_idle_task(task)
			if task['rule'] != None:
				if not is_iter(task['rule']):
					task['rule'] = (task['rule'], )
				for rule in task['rule']:
					if not isinstance(rule, Callable):
						msg_warn(lang.warn_rule_type.format(
							task['task_name_full']
						))
			if task['on_any_key']:
				self.on_any_key.append(task['task_func_name'])

		thread_start(self.run_scheduler, err_msg=True
		, ident='app: scheduler')
		self.task_list_menu.sort( key=lambda k: k['task_name'].lower() )
		self.task_list_submenus.sort( key=lambda k: k[0].lower() )
		for subm in self.task_list_submenus:
			subm[1].sort( key=lambda k: k['task_name_submenu'].lower() )
		left_click_tasks_count = len(self.task_list_left_click)
		if left_click_tasks_count > 1:
			msg_warn(
				lang.warn_left_click.format(
					', '.join(tuple(
						t['task_name'] for t in self.task_list_left_click
					))
				)
			)
		elif left_click_tasks_count == 0:
			app.taskbaricon.Bind(
				wx.adv.EVT_TASKBAR_LEFT_DOWN
				, app.taskbaricon.on_left_down
			)
		if self.global_hk:
			thread_start(self.global_hk.listen
			, err_msg=True, ident='app: global hotkey listener')
		if self.task_list_http:
			thread_start(http_server_start, err_msg=True
			, ident='app: http server')
		if self.hotkeys_nb:
			thread_start(
				msg_listener
				, args=(self,)
				, err_msg=True
				, ident='app: msg listener'
				, priority=win32con.THREAD_PRIORITY_ABOVE_NORMAL
			)
		if is_dev():
			ttprint(f'total number of tasks: {len(self.task_dict)}')

	
	def add_hotkey(self, task:dict):
		if self.global_hk is None: self.global_hk = GlobalHotKeys()
		try:
			self.global_hk.register(
				task['hotkey']
				, func=self.run_task
				, func_args=(task['task_func_name'], CALLER_HOTKEY)
			)
		except Exception as err:
			msg_warn( lang.warn_hotkey.format(
				task['task_name_full'], task['hotkey'], repr(err)
			))

	def add_hotkey_nb(self, task:dict):
		MODIFIERS = {
			'ALT': win32con.VK_MENU
			, 'CTRL': win32con.VK_CONTROL
			, 'SHIFT': win32con.VK_SHIFT
		}
		try:
			key_code = None
			main_key = ''
			modifiers = set()
			key_lst = ''.join( task['hotkey_nb'].split() ).upper().split('+')
			if len(key_lst) == 1:
				main_key = key_lst[0]
			else:
				for key in key_lst:
					if key in MODIFIERS:
						modifiers.add(MODIFIERS[key])
					else:
						main_key = key
			if main_key.isdigit():
				key_code = int(main_key)
			else:
				key_code = win32con.__dict__.get('VK_' + main_key)
				if not key_code: key_code = ord(main_key)
			self.hotkeys_nb.setdefault(key_code, []).append(
				(modifiers, task['task_func_name'])
			)
		except Exception as err:
			msg_warn( lang.warn_hotkey.format(
				task['task_name_full'], task['hotkey_nb'], str(err)
			))

	def add_dir_change_watch(self, task:dict, path:str, is_file:bool):
		' Watch for changes in directory '
		WAIT_SEC = .1
		FILE_LIST_DIRECTORY = 0x0001
		BUFFER_SIZE = 65536
		RECONNECT_TIMEOUT = 13.0

		def get_dir_handle(dir_path:str)->tuple:
			' Returns (status:bool, handle) or (False, pywintypes.error) '
			try:
				hDir = win32file.CreateFile (
					dir_path
					, FILE_LIST_DIRECTORY
					, (win32con.FILE_SHARE_READ
						| win32con.FILE_SHARE_WRITE
						| win32con.FILE_SHARE_DELETE)
					, None
					, win32con.OPEN_EXISTING
					, win32con.FILE_FLAG_BACKUP_SEMANTICS
					, None
				)
				return True, hDir
			except pywintypes.error as err:
				return False, err
			except Exception as err:
				return False, err

		def dir_watch(task:dict, path:str, is_file:bool=False):
			dir_path:str = file_dir(path) if is_file else path
			fname = file_name(path)
			prev_file = ('', time.time())
			if is_file:
				flags = task['on_file_change_flags']
			else:
				flags = task['on_dir_change_flags']
			tasks_ver = tasks.version
			while True:
				status:bool = False
				while not status:
					if tasks_ver != tasks.version:
						return
					status, data = get_dir_handle(dir_path)
					if status: break
					if data.winerror == 2:
						msg_warn(lang.warn_path_not_exist.format(path))
						return
					else:
						pass
					time.sleep(RECONNECT_TIMEOUT)
				hDir = data
				self.dir_change_stop[hDir] = dir_path
				while True:
					if hDir.handle == 0:
						if is_dev():
							ttprint('the handle was closed ' + dir_path)
							tlog('the handle was closed ' + dir_path)
						return
					if tasks_ver != tasks.version:
						if is_dev():
							msg = (
								task['task_func_name']
								+ f' stop RDC {tasks_ver} != {tasks.version}'
							)
							ttprint(msg)
							tlog(msg)
						return
					try:
						results = win32file.ReadDirectoryChangesW(
							hDir
							, BUFFER_SIZE
							, not is_file
							, flags
							, None
							, None
						)
					except pywintypes.error as errp:
						if errp.winerror == 995:
							return
						elif errp.winerror in (6, 53, 64):
							self.dir_change_stop.pop(hDir, None)
							try:
								hDir.Close()
							except Exception as err_cl:
								if is_dev():
									dev_print(f'hDir close exception: {err_cl}')
									msg_err(f'hDir close exception: {err_cl}'
									+ f'\n {hDir.handle=}, {dir_path=}')
							break
						else:
							dev_print(f'pywintypes error: {errp.args}')
							raise errp
					except Exception as errg:
						if is_dev():
							con_log(f'RDC general error: {errg}', tname='app')
						raise errg
					if prev_file[0]:
						pfile, ptime = prev_file
						try:
							cfile, ctime = results[-1][1], time.time()
						except:
							if is_dev():
								msg_err(f'Exception in «dir_watch» ({fname})'
								, timeout='5 min', source='dir_watch')
						if cfile == pfile and ( (ctime - ptime) < WAIT_SEC ):
							prev_file = (cfile, ctime)
							continue
					prev_file = (results[-1][1], time.time())
					for res_action, res_relname in results[:1]:
						if is_file and (
							res_relname != fname
							or res_action != 3
						):
							continue
						caller = CALLER_FILE_CHANGE if is_file else CALLER_DIR_CHANGE
						action = FILE_ACTIONS.get(res_action, 'unknown')
						if is_file:
							fullpath = path
						else:
							fullpath = os.path.join(path, res_relname)
						self.run_task(
							task_func_name=task['task_func_name']
							, caller=caller
							, data=(fullpath, action)
						)
					
		thread_start(
			dir_watch
			, kwargs={
				'task': task
				, 'path': path
				, 'is_file': is_file
			}
			, err_msg=True
			, ident='app: dir_watch ' + path
		)

	def add_every(self, task:dict):

		def exc_rep(e):
			msg_warn(
				lang.warn_schedule.format(task['task_name_full'])
			)
			
		status, data = every_parse(task['every'])
		if not status:
			msg_warn(lang.warn_every.format(
				task['task_name'], task['every']
			))
			return
		for ev_type, ev_items in data:
			if ev_type == 'time_int':
				sched_unit = _TIME_UNIT_HUMAN[ev_items[1]]
				try:
					sched = schedule.every( int(ev_items[0]) )
					getattr(sched, sched_unit).do(
						self.run_task
						, task_func_name=task['task_func_name']
						, caller=CALLER_SCHEDULER
					)
				except Exception as e:
					exc_rep(e)
			elif ev_type == 'time_int_rnd':
				sched_unit = _TIME_UNIT_HUMAN[ev_items[3]]
				try:
					sched = schedule.every(
						int(ev_items[0])
					).to( int(ev_items[2]) )
					getattr(sched, sched_unit).do(
						self.run_task
						, task_func_name=task['task_func_name']
						, caller=CALLER_SCHEDULER
					)
				except Exception as e:
					exc_rep(e)
			elif ev_type == 'day':
				sched_unit = _WEEKDAY_HUMAN[ev_items[0]]
				try:
					sched = schedule.every()
					getattr(sched, sched_unit).at(ev_items[1]).do(
						self.run_task
						, task_func_name=task['task_func_name']
						, caller=CALLER_SCHEDULER
					)
				except Exception as e:
					exc_rep(e)
			elif ev_type == 'time_day':
				sched_unit = 'hour' if ev_items[0].startswith('h') else 'minute'
				try:
					sched = schedule.every()
					getattr(sched, sched_unit).at(ev_items[1]).do(
						self.run_task
						, task_func_name=task['task_func_name']
						, caller=CALLER_SCHEDULER
					)
				except Exception as e:
					exc_rep(e)
			else:
				msg_warn(lang.warn_schedule.format(task['task_name_full']))

	def add_schedule(self, task):
		r'''
		*task* - dictionary with task parameters.  
		'''
		intervals = task['schedule']
		if isinstance(intervals, str): intervals = (intervals,)
		for inter in intervals:
			try:
				sched_rule = (
					'schedule.' + inter
					+ f".do(self.run_task, task_func_name=task['task_func_name']"
					+ f', caller="{CALLER_SCHEDULER}")'
				)
				eval(sched_rule)
			except Exception as e:
				msg_warn(
					lang.warn_schedule.format(task['task_name_full'])
					+ ':\n' + inter
				)

	def add_schedule_date(self, task):
		''' task - dict with task options '''
		
		def run_task_date(date_dic:dict, task:dict):
			dt_now = datetime.datetime.now().replace(second=0, microsecond=0)
			if dt_now != date_fill(date_dic):
				return
			self.run_task(task_func_name=task['task_func_name']
			, caller=CALLER_SCHEDULER)
		DATE_PARTS = ('year', 'month', 'day', 'hour', 'minute')
		dates = task['date']
		if isinstance(dates, str): dates = [dates]
		for date in dates:
			if not (matches := self.REGEX_DATE.findall(date)):
				msg_warn(
					lang.warn_date_format.format(
						task['task_name_full']
						, date
					)
				)
				continue
			dt_dic = {}
			for num, part in enumerate(matches[0]):
				dt_dic[ DATE_PARTS[num] ] = None if part == '*' else int(part)
			schedule.every().minute.do(
				run_task_date, date_dic=dt_dic, task=task)

	def run_at_startup(self):
		if sett.hide_console:
			win32gui.ShowWindow(app.app_hwnd, win32con.SW_HIDE)
		for task in self.task_list_startup:
			self.run_task(task['task_func_name'], caller=CALLER_STARTUP)
			
	def run_at_sys_startup(self):
		if win32api.GetTickCount() < 120_000:
			for task in self.task_list_sys_startup:
				self.run_task(task['task_func_name'], caller=CALLER_SYS_STARTUP)
	
	def run_at_crontab_load(self):
		for task in self.task_list_crontab_load:
			self.run_task(task['task_func_name'], caller=CALLER_LOAD)

	def run_task(self, task_func_name:str, caller:str=None, data=None
	, result:list=None, wait_event:threading.Event=None):
		r'''
		Logging, threading, error catching and other stuff.
		*task* - dict with task options
		*caller* - who actually launched the task.
			It can be 'hotkey', 'menu', 'scheduler', 'http' etc.,
			so you can find out inside the task function who
			started function this time.
		*data* - pass some data to task
		*result* - list in which we will place result of task. It is
			passed through all inner fuctions (`run_task_inner` and
			`catcher`).
		*wait_event* - for signaling somewhere that the task has finished  
		'''

		def run_task_inner(result:list=None):

			def catcher(task:dict, result_storage:list|None=None):

				def get_task():
					' Get current task dictionary '
					try:
						return tasks.task_dict.get(task_func_name)
					except:
						if is_dev():
							msg = f'exception after execution: {exc_text()}'
							ttprint(msg)
							msg_warn(msg)
						return None
				cur_task = task
				start_time = dtime.now()
				app.app_threads[thread.native_id] = {
					'func': 'task: ' + task_func_name
					, 'stime': start_time
					, 'thread': thread
					, 'task_func_name': task_func_name
				}
				cur_task['running'] = True
				cur_task['_tid'] = thread.native_id
				cur_task['_call_count'] += 1
				cur_task['_caller'] = caller
				task_kwargs = {}
				if 'caller' in cur_task['_params']:
					task_kwargs['caller'] = caller
				if 'data' in cur_task['_params']:
					task_kwargs['data'] = data
				cur_task['last_start'] = start_time
				try:
					task_result = cur_task['task_func'](**task_kwargs)
				except Exception:
					exc_str = exc_text()
					new_task = get_task()
					if new_task:
						new_task['running'] = False
						err_counter = new_task['err_counter'] + 1
						if result_storage is not None:
							result_storage.append('<task error>')
						new_task['_last_err'] = exc_str
						if err_counter <= new_task['err_threshold']:
							new_task['err_counter'] = err_counter
							if is_dev():
								tprint(f'exception suppressed: {exc_str}'
								, tname=task_func_name, short=True)
						else:
							new_task['err_counter'] = 0
							msg_err(lang.warn_task_error.format(
								new_task['task_name_full']) )
					else:
						if is_dev():
							msg_err('task not found after execution (e): '
							+ task_func_name)
				else:
					if result_storage is not None:
						result_storage.append(task_result)
					new_task = get_task()
					if new_task:
						new_task['running'] = False
						new_task['err_counter'] = 0
					else:
						if is_dev():
							msg_err('task not found after execution (s): '
							+ task_func_name)
				if wait_event: wait_event.set()
				_thread_pop('task', tid=thread.native_id)
			if task['rule'] and (caller != tcon.CALLER_MENU):
				task['running'] = True
				for rule in task['rule']:
					try:
						if not rule():
							task['running'] = False
							return
					except:
						task['running'] = False
						msg_err(lang.warn_rule_exc.format(task["task_name"]))
						return
				task['running'] = False
			if task['log'] and caller != CALLER_CMDLINE:
				cs = f' ({caller})' if caller else ''
				con_log(f'task{cs}: {task["task_name_full"]}', tname='')
			if task['result']:
				args = (task, result)
			else:
				args = (task, result)
			thread = threading.Thread(target=catcher, daemon=daemon
			, name=task['task_name'], args=args )
			thread.start()
			if task['result']: thread.join()
		if app.is_cmd_task and (caller != CALLER_CMDLINE): return
		task:dict = self.task_dict.get(task_func_name)
		if task is None:
			ttprint(f'task not found: {task_func_name}')
			return
		if (
			(not self.enabled)
			and ( not task['hyperactive'])
			and caller != CALLER_MENU
		): return
		if task['single']:
			if task['running']:
				return
		daemon = (not caller in (CALLER_EXIT, CALLER_CMDLINE)) 
		if task['result'] and not (result is None):
			thread_start(run_task_inner, is_daemon=daemon, args=(result,)
			, err_msg=True, ident='app: run_task_inner: ' + task['task_name'])
		else:
			run_task_inner()

	def add_idle_task(self, task):
		dur = value_to_unit(task['idle'], 'ms')
		task['idle_dur'] = int(dur)
		task['idle_done'] = False
		self.task_list_idle.append(task)
	
	def add_event_handler(self, task):
		
		def event_handler(evt_handle):
			r'''
			We do all the work here since the handle is no longer valid after the callback completes.  

			See also #event notes
			'''
			context_sys = win32evtlog.EvtCreateRenderContext(
				win32evtlog.EvtRenderContextSystem
			)
			context_data = win32evtlog.EvtCreateRenderContext(
				win32evtlog.EvtRenderContextUser
			)
			event = win32evtlog.EvtRender(evt_handle
			, win32evtlog.EvtRenderEventValues, Context=context_sys)
			evt_data = win32evtlog.EvtRender(evt_handle
			, win32evtlog.EvtRenderEventValues, Context=context_data)
			prov_name, prov_name_type = event[win32evtlog.EvtSystemProviderName]
			msg = ''
			if prov_name_type == win32evtlog.EvtVarTypeNull:
				msg = '<null provider>'
				if is_dev():
					tprint('provider name null?', str_indent(event)
					, tname='event_handler')
			else:
				try:
					metadata = win32evtlog.EvtOpenPublisherMetadata(prov_name)
				except:
					msg = '<metadata exception>'
				else:
					try:
						msg = win32evtlog.EvtFormatMessage(
							metadata
							, evt_handle
							, win32evtlog.EvtFormatMessageEvent
						)
					except:
						msg = '<message exception>'
			self.run_task(task['task_func_name'], caller=CALLER_EVENT
			, data=DataEvent(event, msg, evt_data))
			context_sys.close()
			context_data.close()
		
		def event_wait():
			while True:
				while True:
					try:
						events = win32evtlog.EvtNext(sub, Count=128)
					except pywintypes.error as err:
						if err.winerror in (6, 4317):
							return
						else:
							raise
					if len(events) == 0: break
					for evt in events: event_handler(evt)
				while True:
					wait = win32event.WaitForSingleObjectEx(signal, 1000, True)
					if wait == win32con.WAIT_OBJECT_0: break

		signal = win32event.CreateEvent(None, 0, 0, None)
		try:
			sub = win32evtlog.EvtSubscribe(
				ChannelPath=task['event_log']
				, SignalEvent=signal
				, Flags=win32evtlog.EvtSubscribeToFutureEvents
				, Query=task['event_xpath']
			)
		except pywintypes.error as err:
			dev_print('EvtSubscribe exception:' + str_indent(exc_text(6)) )
			msg_warn(lang.warn_event_format.format(
				task['task_name_full'], err.strerror
			) )
			win32event.SetEvent(signal)
			return
		self.event_handlers.append((sub, signal))
		thread_start(
			event_wait
			, ident=f'app: event_wait ({task["task_func_name"]})'
		)

	def run_scheduler(self):
		tasks_ver = tasks.version
		afk = True
		if self.task_list_idle:
			afk = False
			self.idle_min = min((t['idle_dur'] for t in self.task_list_idle))
		while (tasks_ver == tasks.version):
			schedule.run_pending()
			if self.task_list_idle:
				msec = _idle_millis()
				if msec < self.idle_min:
					if afk:
						afk = False
						for task in self.task_list_idle:
							task['idle_done'] = False
				else:
					afk = True
					for task in self.task_list_idle:
						if task['idle_done']: continue
						if msec >= task['idle_dur']:
							self.run_task(task['task_func_name']
							, caller=CALLER_IDLE)
							task['idle_done'] = True
			time.sleep(1.0)

	def close(self):
		r'''
		Destructor.  
		Remove scheduler jobs, hotkey bindings, stop http server
		, close event handlers.  
		'''
		start = dtime.now()
		self._is_alive = False
		if self.http_server:
			self.http_server.shutdown()
			self.http_server.socket.close()
			self.http_server = None
		if self.global_hk:
			self.global_hk.unregister()
			self.global_hk.stop_listener()
			self.global_hk = None
		if self.hook_kb:
			win32api.PostThreadMessage(self.hook_kb.tid
			, win32con.WM_QUIT, 0, 0)
			winapi.user32.UnhookWindowsHookEx(self.hook_kb.hook_id)
			self.hook_kb.hook_id = None
		schedule.clear()
		for eh, signal in self.event_handlers:
			try:
				win32event.SetEvent(signal)
				eh.close()
			except Exception as err:
				dev_print(f'event close error: {err}')
		app.taskbaricon.Unbind(wx.adv.EVT_TASKBAR_LEFT_DOWN)
		for hDir, dir_path in tuple(self.dir_change_stop.items()):
			msg = [dir_path]
			try:
				winapi.CancelIoEx(hDir.handle, None)
			except OSError as err:
				if err.winerror == 1168:
					msg.append(f'{err.strerror} ({err.winerror})')
				elif err.winerror == 22:
					pass
				else:
					msg.append(f'CancelIoEx OSError: {repr(err)}')
			except Exception as err:
				msg.append(f'CancelIoEx general: {repr(err)}')
			try:
				hDir.Close()
			except Exception as err:
				msg.append(f'hDir.Close exception: {repr(err)}')
			if is_dev() and len(msg) > 1:
				dev_print(str_indent(', '.join(msg)))
				tlog('[app] dir_change exception: ' + ', '.join(msg))
		if is_dev():
			dev_print('done in ' + time_diff_human(start, with_ms=True))

	def tasks_print(self):
		r'''
		Print a table with all tasks.
		'''

		@dataclass
		class Task:
			func:str = ''
			call_count:int = 0
			err_count:int = 0
			last_start:str = ''
			last_err:str = ''

		table = []
		for func_name, task_dic in self.task_dict.items():
			task = Task()
			table.append(task)
			task.func = func_name
			lstart = task_dic['last_start']
			if lstart is None:
				lstart = ''
			else:
				lstart = time_diff_human(lstart)
			task.last_start = lstart
			task.call_count = task_dic['_call_count']
			task.err_count = task_dic['err_counter']
			task.last_err = task_dic['_last_err']
		table_print(table, use_headers=True)
tasks:Tasks = None

def load_crontab(event=None, with_cache:bool=False)->bool:
	global tasks
	global crontab
	app._reloaded.wait()
	app._reloaded.clear()
	start = dtime.now()
	con_log(f'{lang.load_crontab} {APP_PATH}', tname='app')
	try:
		running_before_reload:list = []
		if sys.modules.get('crontab') is None:
			crontab = importlib.import_module('crontab')
		else:
			prev_crontab = sys.modules.pop('crontab')
			for attempt in range(100):
				try:
					tmp_crontab = importlib.import_module('crontab')
					break
				except PermissionError:
					if is_dev(): qprint(f'permission error {attempt=}')
					time.sleep(.01)
				except Exception:
					sys.modules['crontab'] = prev_crontab
					msg_err(lang.warn_crontab_reload, title=lang.menu_reload
					, source='load_crontab')
					return False
			else:
				raise Exception('No more attempts to reload crontab')
			for cur_task in tasks.task_dict.values():
				if not cur_task['running']: continue
				running_before_reload.append(cur_task)
			dev_print('running tasks: '
			+ ', '.join(t['task_name'] for t in running_before_reload))
			tasks.close()
			del tmp_crontab
			del prev_crontab
			del sys.modules['crontab']
			del crontab
			crontab = importlib.import_module('crontab')
		load_modules(with_cache=with_cache)
		if is_dev():
			exec("from plugins.tools import *", globals())
		tasks = Tasks()
		app.tasks = tasks
		tasks.start_listeners()
		for prev_task in running_before_reload:
			new_task = tasks.task_dict.get(prev_task['task_func_name'])
			if not new_task: continue
			app_thread = app.app_threads.get(prev_task['_tid'])
			if app_thread:
				if not app_thread['thread'].is_alive(): continue
			else:
				continue
			new_task['last_start'] = prev_task['last_start']
			new_task['running'] = prev_task['running']
			new_task['_tid'] = prev_task['_tid']
			new_task['_caller'] = prev_task['_caller']
		tasks.enabled = app.enabled
		thread_start(tasks.run_at_crontab_load, err_msg=True
		, ident='app: run_at_crontab_load')
		if is_dev():
			ttprint('load time: ' + time_diff_human(start, with_ms=True))
		gc.collect()
		return True
	except:
		msg_err(lang.warn_crontab_reload, title=lang.menu_reload)
		return False
	finally:
		app._reloaded.set()

def load_modules(with_cache:bool=False):
	r'''
	(Re)Loads all application plugins and crontab extensions if any.  
	*with_cache* - with *static* modules.  
	'''

	global crontab
	DO_NOT_RELOAD = {'winapi', 'cache'}
	start = dtime.now()
	own_modules = {'plugins.constants'}
	for obj_name, obj in crontab.__dict__.items():
		if not (
			hasattr(obj, '__module__')
			and obj.__module__ != 'crontab'
			and not obj.__module__.startswith('pyimod')
			and hasattr(sys.modules[obj.__module__], '__file__')
		): continue
		try:
			if os.path.relpath(
				inspect.getfile(sys.modules[obj.__module__])
			).startswith('.'):
				continue
			own_modules.add(obj.__module__)
		except ValueError:
			continue
	if with_cache:
		rel_mod = own_modules
	else:
		rel_mod = own_modules - DO_NOT_RELOAD
	for mdl_name in rel_mod:
		if with_cache: dev_print(f'reload module: {mdl_name}')
		mdl_time = time.perf_counter_ns()
		prev_mdl = sys.modules.pop(mdl_name)
		try:
			tmp_mdl = importlib.import_module(mdl_name)
		except PermissionError:
			con_log(f'permission error: {mdl_name}', tname='app')
		except ModuleNotFoundError:
			if traceback.format_exc().rstrip().endswith("_patch'"):
				con_log(f'patch removed: {mdl_name}', tname='app')
			else:
				sys.modules[mdl_name] = prev_mdl
				msg_err(lang.warn_mod_reload.format(mdl_name)
				, title=lang.menu_reload, source='load_modules')
				continue
		except:
			sys.modules[mdl_name] = prev_mdl
			msg_err(lang.warn_mod_reload.format(mdl_name)
			, title=lang.menu_reload, source='load_modules')
			continue
		del tmp_mdl
		del prev_mdl
		del sys.modules[mdl_name]
		mdl = importlib.import_module(mdl_name)
		for obj_name, obj in mdl.__dict__.items():
			if (
				obj_name.startswith('_')
				or ( isinstance(object, types.ModuleType) )
				or (mdl_name != getattr(obj, '__module__', mdl_name) )
			):
				continue
			if not isinstance(obj, types.FunctionType):
				if not hasattr(crontab, obj_name):
					continue
				setattr(crontab, obj_name, obj)
				continue
			for mdl_name_own in own_modules:
				mdl_own = sys.modules.get(mdl_name_own)
				if hasattr(mdl_own, obj_name):
					setattr(mdl_own, obj_name, obj)
			if hasattr(crontab, obj_name):
				setattr(crontab, obj_name, obj)
		sys.modules[mdl_name] = mdl
	if is_dev():
		tprint('done in ' + time_diff_human(start, with_ms=True)
		, with_parent=True)


class Task:
	def __init__(self):
		self.name:str = ''
		self.every:str|tuple|list = ''
		self.func = None
		self.menu:bool = True
		self.submenu:str = ''
		self.status

def create_menu_item(menu, task, func=None, parent_menu=None):
	r'''
	*task* - task dict or menu item label  
	If *task* is a dictionary then *func* is *tasks.run_task*  
	*parent_menu* - for submenu items only.  
	'''
	if isinstance(task, dict):
		tname = task['task_name']
		info = task['menu_hint'] or task['hotkey']
		if info: tname = f'{tname}\t{info}'
		func = lambda evt, t=task['task_func_name']: tasks.run_task(
			task_func_name=t
			, caller=CALLER_MENU
		)
	else:
		tname = task
	if parent_menu:
		tname = task.get('task_name_submenu', tname)
		item = wx.MenuItem(menu, -1, tname)
	else:
		item = wx.MenuItem(menu, -1, tname)
	if parent_menu:
		parent_menu.Bind(wx.EVT_MENU, func, id=item.GetId())
	else:
		menu.Bind(wx.EVT_MENU, func, id=item.GetId())
	menu.Append(item)


class TaskBarIcon(wx.adv.TaskBarIcon):
	def __init__(self, frame):
		self.text_dic = {}
		super(TaskBarIcon, self).__init__()
		self.icon = wx.Icon(APP_ICON)
		self.icon_dis = wx.Icon(APP_ICON_DIS)
		self.set_icon()
		self.Bind(wx.adv.EVT_TASKBAR_LEFT_DOWN, self.on_left_down)

	def CreatePopupMenu(self)->wx.Menu:
		menu = wx.Menu()
		if not sys.modules.get('crontab') is None:
			if keyboard.is_pressed('shift'):
				for task in tasks.task_dict.values():
					if not task['submenu']: create_menu_item(menu, task)
			else:
				for task in tasks.task_list_menu: create_menu_item(menu, task)
			for subm in tasks.task_list_submenus:
				submenu = wx.Menu()
				for task in subm[1]:
					create_menu_item(submenu, task, parent_menu=menu)
				menu.AppendSubMenu(submenu, subm[0])
		if sett.kiosk and not keyboard.is_pressed(sett.kiosk_key): return menu
		menu.AppendSeparator()
		create_menu_item(menu, lang.menu_edit_crontab, self.on_edit_crontab)
		create_menu_item(menu, lang.menu_reload, load_crontab)
		create_menu_item(menu
			, lang.menu_disable if tasks.enabled else lang.menu_enable
			, self.on_disable
		)
		create_menu_item(menu, lang.menu_list_run_tasks, self.running_tasks)
		create_menu_item(menu, lang.menu_restart, self.on_restart)
		if sett.dev:
			create_menu_item(menu, lang.menu_edit_settings, self.on_edit_settings)
		if sett.dev or keyboard.is_pressed('shift'):
			create_menu_item(menu, lang.menu_command, self.run_command)
		create_menu_item(menu, lang.menu_exit, self.on_exit)
		return menu

	def run_command(self, event=None):
		show_app_window()
		print(f'{lang.menu_command_con}:')
		with SuppressPrint(): cmd = input()
		if not cmd: return
		try:
			val = eval(cmd)
		except:
			qprint('eval exception:', exc_name())
			return
		qprint(val)

	def set_icon(self, dis:bool=False, text=APP_FULLNAME
	, del_text_key=None):
		'''
		Change icon text.
		Provide a string to just replace icon text or provide
		a dictionary to update line made of `self.text_dic_key`
		items.
		*del_text_key* - delete the specified key from
		the `self.text_dic_key`
		'''
		if isinstance(text, str):
			icon_text = text
		elif isinstance(text, dict):
			self.text_dic.update(text)
			if del_text_key: self.text_dic.pop(del_text_key, None)
			icon_text = '\n'.join((
				f'{k}{v}' for k, v in self.text_dic.items()
			))
		self.SetIcon(self.icon_dis if dis else self.icon, icon_text)
	

	def on_left_down(self, event=None):
		r'''
		Default action when left-clicking on the tray icon.
		'''
		if sett.kiosk and not keyboard.is_pressed(sett.kiosk_key): return
		if app.app_hwnd:
			if sett.hide_console:
				if win32gui.IsWindowVisible(app.app_hwnd):
					win32gui.ShowWindow(app.app_hwnd, win32con.SW_HIDE)
				else:
					show_app_window()
			else:
				show_app_window()

	def on_exit(self, event=None, force:bool=False
	, is_end_session:bool=False)->bool:
		r'''
		Returns `False` if user canceled exit.  
		*force* - do not display a warning dialog about running tasks.  
		*is_end_session* - logoff or shutdown.  
		'''
		TASKS_MSG_MAX = 10
		if is_end_session:
			force = True
			if is_dev():
				ttprint(f'end of session')
				tlog(f'end of session')
		running_tasks:list[str] = []
		if (not force) and (not app.is_cmd_task):
			running_tasks = self.running_tasks(show_msg=False)
			if running_tasks:
				tasks_str = '\n'.join(running_tasks[:TASKS_MSG_MAX])
				if len(running_tasks) > TASKS_MSG_MAX:
					tasks_str += '\n...'
				if not force:
					if dialog(
						lang.warn_runn_tasks_msg.format( len(running_tasks) )
						+ '\n\n' + tasks_str
						, title=lang.menu_exit
						, buttons=(lang.button_close, lang.button_cancel)
						, return_button=True
					)[1] != lang.button_close:
						return False
		if not app.is_cmd_task and tasks.task_list_exit:
			ttprint(
				lang.warn_on_exit + ': '
				+ ', '.join(
					t['task_name'] for t
					in tasks.task_list_exit
				)
			)
			for task in tasks.task_list_exit:
				tasks.run_task(task['task_func_name'], caller=CALLER_EXIT)
		con_log(lang.menu_exit, tname='app')
		app._reloaded.wait()
		try:
			tasks.close()
		except Exception as exc:
			dev_print(f'tasks.close exception: {exc}')
		finally:
			app.tasks = None
		app.que_log.stop(timeout=1.0)
		app.que_hook.stop()
		app.que_wxdialog.stop()
		app.que_speech.put((None, None))
		try:
			app.log_file[1].close()
		except Exception as exc:
			ttprint('error closing log file: ' + repr(exc))
		app.que_print.stop(timeout=0.1)
		self.RemoveIcon()
		wx.CallAfter(self.Destroy)
		app.frame.Close(True)
		return True
	
	def on_query_end_session(self, event:wx.CloseEvent):
		if app.tasks:
			tlog('[app] query end of session: exit')
			self.on_exit(is_end_session=True)
		event.Skip()

	def on_end_session(self, event:wx.CloseEvent):
		if app.tasks: self.on_exit(is_end_session=True)
		event.Skip(False)

	def running_tasks(self, show_msg:bool= True
	, event=None)->list[str]:
		r'''
		Prints running tasks and shows dialog
		(if show_msg == True).  
		Returns a list of names of running tasks.  
		'''
		TASKS_MSG_MAX = 10
		os_threads:dict[int|None, str] = {}
		for thr in threading.enumerate():
			if thr._target is None: continue
			os_threads[thr.native_id] = thr.name
		running_tasks:list[tuple[int, dict]] = []
		running_tasks_names:list[str] = []
		for tid, info in app.app_threads.items():
			thread_task_func_name = info.get('task_func_name')
			if not thread_task_func_name: continue
			for task_func_name, task in tasks.task_dict.items():
				if task_func_name == thread_task_func_name:
					running_tasks.append((tid, task))
					running_tasks_names.append(task_func_name)
		if is_dev():
			app_threads_print()
			app_win_show()
		if not running_tasks:
			if show_msg:
				dialog(lang.warn_no_run_tasks, title=lang.menu_list_run_tasks
				, timeout=3, wait=False)
			else:
				ttprint('no running tasks')
			return []
		table = [('Task function', 'Exist', 'TID', 'Start time'
		, 'Running time', 'Caller')]
		nx_tasks:list = []
		for tid, running_task in running_tasks:
			exist:str = 'Y'
			if not tid in os_threads:
				exist = 'N'
				nx_tasks.append(running_task)
			last_start = None
			duration = None
			if running_task['last_start']:
				last_start = running_task['last_start'].strftime('%Y.%m.%d %H:%M:%S')
				duration = time_diff_human(running_task['last_start'])
			module = running_task['task_func'].__module__
			module = '' if module == 'crontab' else module + '.' 
			table.append((
				module + running_task['task_func_name']
				, exist
				, tid
				, last_start
				, duration
				, running_task['_caller']
			))
		if len(table) > 1:
			qprint(lang.warn_runn_tasks_con + ':')
			table_print(table, use_headers=True)
		if (not show_msg) or is_dev(): return running_tasks_names
		tasks_str = '\n'.join( running_tasks_names[:TASKS_MSG_MAX] )
		if len(running_tasks_names) > TASKS_MSG_MAX:
			tasks_str += '\r\n...'
		buttons = (lang.dlg_nx_tasks,) if nx_tasks else None
		choice = dialog(tasks_str, buttons=buttons, timeout='10 sec'
		, wait=(True if nx_tasks else False))
		if choice != 1000: return []
		for task in nx_tasks:
			tasks.task_dict.pop(task['task_func_name'], None)
		return []

	def on_edit_crontab(self, event=None):
		proc_start(sett.editor, os.path.join(APP_PATH, 'crontab.py'))

	def on_edit_settings(self, event=None):
		proc_start(sett.editor, os.path.join(APP_PATH, r'settings.ini'))

	def on_disable(self, event=None, state:bool|None=None):
		if state == None: state = not tasks.enabled
		tasks.enabled = state
		app.enabled = state
		tname = task_name() or '?'
		if state:
			win32api.SetConsoleTitle(APP_NAME)
			con_log(f'{APP_NAME} enabled', tname=f'{tname}>app')
		else:
			win32api.SetConsoleTitle(f'{APP_NAME} (disabled)')
			con_log(f'{APP_NAME} disabled', tname=f'{tname}>app')
		self.set_icon(dis=not state)

	def _restart_env(self)->dict:
		r'''
		Environment for the new instance. In PyInstaller *onefile* mode
		the child must start as a new top-level instance, or it reuses
		the parent's `_MEIxxxx` folder, which the parent deletes on exit.
		'''
		env = os.environ.copy()
		if getattr(sys, 'frozen', False):
			env['PYINSTALLER_RESET_ENVIRONMENT'] = '1'
		return env

	def _restart_cmdline(self)->list[str]:
		r'''
		Returns the command line of the current process as a list
		so the new instance starts exactly the same way.
		'''
		if getattr(sys, 'frozen', False):
			return [sys.executable] + sys.argv[1:]
		return [sys.executable, os.path.abspath(sys.argv[0])] + sys.argv[1:]

	def on_restart(self, event=None, force:bool=False):
		r'''
		Restarts the application with the same command line.  
		*force* - do not ask about running tasks.  
		'''
		cmd = self._restart_cmdline()
		env = self._restart_env()

		def start_new_instance():
			try:
				subprocess.Popen(
					cmd
					, cwd=APP_PATH
					, env=env
					, creationflags=subprocess.CREATE_NEW_CONSOLE
					, close_fds=True
				)
			except Exception as exc:
				print(f'restart failed: {repr(exc)}')

		if is_dev(): ttprint('restart: ' + subprocess.list2cmdline(cmd))
		if not self.on_exit(force=force): return
		atexit.register(start_new_instance)

class App(wx.App):

	def OnInit(self):
		self.enabled = True
		self.app_threads:dict[int, dict] = {}
		self.frame=wx.Frame(None, style=wx.DEFAULT_FRAME_STYLE
			| wx.STAY_ON_TOP)
		self.taskbaricon = TaskBarIcon(self.frame)
		self.show_window = self.taskbaricon.on_left_down
		self.app_pid = win32process.GetCurrentProcessId()
		self.app_hwnd:int = 0
		self.Bind(wx.EVT_QUERY_END_SESSION
		, self.taskbaricon.on_query_end_session)
		self.Bind(wx.EVT_END_SESSION
		, self.taskbaricon.on_end_session)
		self.cmd_args:argparse.Namespace = argparse.Namespace()
		self.is_cmd_task:bool = False
		self.load_crontab = load_crontab
		self.dir = APP_PATH
		self.que_hook:TQueue = None
		self.que_log:TQueue = None
		self.que_print:TQueue = None
		self.que_wxdialog:TQueue = None
		self.que_speech:queue.Queue = None
		self.tasks:Tasks = None
		self._reloaded:threading.Event = threading.Event()
		self._reloaded.set()
		self.log_memory:list[tuple[str, str]] = list()
		self.log_file:tuple[str, object] = tuple()
		self.icons:tuple[winapi.HICON, winapi.HICON] = tuple()
		return True
	
	def _win_save(self):
		' Find and save handle of console window'
		show_warn:int = (not sett.dev) \
		and (getattr(self.cmd_args, 'task', None) == None)
		self.app_hwnd = winapi.kernel32.GetConsoleWindow()
		app_win_icon_set(self.app_hwnd)
		hwnd_list = win_find(APP_NAME)
		if len(hwnd_list) > 1:
			self.app_hwnd = hwnd_list[0]
			if not show_warn: return
			msg_warn(lang.warn_too_many_win.format(APP_NAME, len(hwnd_list) ) )

	def InitLocale(self):
		' Override with nothing (or impliment local if actually needed)'
		pass
	
	def exit(self, force:bool=False):
		self.taskbaricon.on_exit(force=force)

def show_app_window():
	try:
		win_activate(app.app_hwnd)
	except Exception as e:
		dev_print(f'show window exception: {e}')

def every_parse(every:str|list|tuple)->tuple[bool, list]:
	r'''
	Examples:

		from taskopy import every_parse
		for es in ('5m', '5M', '5 m', '5 min', '5min'
		, '5 minutes', 'mon 05:45', 'Mon 05:45'
		, 'day 17:45', 'hour :30', 'h:30', ('5m', '5s')
		, '5 to 6 min', '5to6min'):
			asrt( every_parse(es)[0], True )
		for es in ('5y', '5', '5 mins', '5mins', 5
		, 'mon 5:45', 'hour 0:30', ('5m', 'hour')):
			asrt( every_parse(es)[0], False )
		
	'''
	if isinstance(every, str):
		every = (every, )
	elif not is_iter(every):
		return False, []
	result = []
	for ev_str in every:
		ev_str = ev_str.strip().lower()
		for pat, pat_type in _EVERY_PATTERNS.items():
			if (match := pat.findall(ev_str)):
				result.append((pat_type, match[0]))
				break
		else:
			return False, []
	return True, result

def con_key_listener():
	r'''
	Poll the console input for keystrokes.
	'''
	while True:
		if msvcrt.kbhit():
			key = msvcrt.getch()
			match key:
				case b'\x11':
					app.exit()
				case b'\x12':
					app.load_crontab()
				case b'\x14':
					app.taskbaricon.running_tasks(show_msg=False)
				case b'\x05':
					app.taskbaricon.run_command()
		time.sleep(.1)

def _dialog_consumer(task):
	r'''
	This runs in the TQueue worker thread, but immediately marshals
	to main GUI thread
	'''
	wx.CallAfter(task)

def _speech_worker():
	speak_fun = lambda t: qprint(f'<speak> «{t}»')
	try:
		pythoncom.CoInitializeEx(pythoncom.COINIT_APARTMENTTHREADED)
		speaker = win32com.client.Dispatch('SAPI.SpVoice')
		speak_fun = speaker.Speak
	except Exception as exc:
		dev_print('CoInitializeEx exception:' + str_indent(exc))
	try:
		while True:
			event:threading.Event
			text, event = app.que_speech.get()
			if text == None:
				break
			try:
				speak_fun(text)
			except Exception as e:
				dev_print(f'exception: {repr(e)}')
			finally:
				app.que_speech.task_done()
				if event: event.set()
	finally:
		try:
			pythoncom.CoUninitialize()
		except Exception as exc:
			print(f'_speech_worker CoUninitialize exception: {exc}')

def _console_ctrl_handler(ctrl_type:int)->bool:
	if ctrl_type in (win32con.CTRL_CLOSE_EVENT,):
		if app.tasks: app.exit(force=True)
		return True
	return False

def main():

	def wait_exit(event, timeout=60.0):
		event.wait(timeout)
		app.exit(force=True)

	global app
	global tasks
	global sett
	global lang
	win32api.SetConsoleTitle(APP_NAME)
	cmd_parser = argparse.ArgumentParser()
	cmd_parser.add_argument('-dev', action='store_true'
	, help='Enable debug output')
	cmd_parser.add_argument('-task', type=str
	, help='A task to run and quit')
	cmd_parser.add_argument('-data', type=str
	, help='Any data for a task started with *-task* option')
	try:
		cmd_args = cmd_parser.parse_args()
	except SystemExit:
		if '-h' in sys.argv or '--help' in sys.argv:
			sys.exit(0)
		print('\nERROR: invalid command-line arguments. Quit.\n')
		sys.exit(2)
	try:
		sett = Settings(def_sett=APP_SETTINGS)
	except Exception as e:
		print(f'Settings load error: {e}')
		msg_err('Cannot load settings')
		sys.exit(1)
	__builtins__.sett = sett
	lang = Language(sett.language)
	__builtins__.lang = lang
	if cmd_args.dev:
		import faulthandler
		fh_file = 'log\\faulthandler.log'
		if file_exists(fh_file) and file_size(fh_file) > 0:
			file_name_add(fh_file
			, suffix='_' + time_str(template=DATE_STR_FILE))
		faulthandler.enable(
			file=open(fh_file, 'w', buffering=1)
			, all_threads=True
		)
	if cmd_args.task: sett.kiosk = True
	if sett.kiosk:
		sett.dev = False
		cmd_args.dev = False
		sett.hide_console = True
	print(f'{APP_NAME} {APP_VERSION} | Python {sys.version}')
	print(lang.load_homepage)
	print(lang.load_donate + '\n\n')
	try:
		app = App(False)
		__builtins__.app = app
		app.que_print = TQueue(consumer=print, max_size=8192)
		app.que_log = TQueue(consumer=_tlog, max_size=8192)
		app.que_hook = TQueue(consumer=hook_consumer, max_size=8192
		, priority=win32con.THREAD_PRIORITY_ABOVE_NORMAL)
		app.que_wxdialog = TQueue(consumer=_dialog_consumer)
		app.que_speech = Queue(maxsize=16)
		thread_start(_speech_worker, ident='app: _speech_worker')
		app.is_cmd_task = not cmd_args.task is None
		app.cmd_args = cmd_args
		app.icons = icon_file_load('resources\\icon.ico')
		app._win_save()
		win32api.SetConsoleCtrlHandler(_console_ctrl_handler, True)
		if load_crontab():
			if cmd_args.task:
				event = threading.Event()
				thread_start(wait_exit, args=(event,), ident='app: wait_exit')
				task_start(cmd_args.task, caller=CALLER_CMDLINE
				, data=cmd_args.data, wait_event=event)
				app.MainLoop()
				return
			tasks.run_at_startup()
			tasks.run_at_sys_startup()
		thread_start(con_key_listener, ident='app: console key listener')
		app.MainLoop()
	except Exception as exc:
		msg_err(f'General exception: {repr(exc)}')
		input('Press Enter to exit...')


if __name__ == '__main__': main()
