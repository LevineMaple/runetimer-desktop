# SPDX-License-Identifier: GPL-3.0-or-later
"""Windows tray icon. Tk dispatches messages for a separate, hidden HWND."""
import ctypes as C
from collections import deque
from ctypes import wintypes as W
import tkinter as tk


class _Icon(C.Structure):
    _fields_ = [
        ('cbSize', W.DWORD), ('hWnd', W.HWND), ('uID', W.UINT),
        ('uFlags', W.UINT), ('uCallbackMessage', W.UINT), ('hIcon', W.HICON),
        ('szTip', W.WCHAR * 128), ('dwState', W.DWORD), ('dwStateMask', W.DWORD),
        ('szInfo', W.WCHAR * 256), ('uVersion', W.UINT), ('szInfoTitle', W.WCHAR * 64),
        ('dwInfoFlags', W.DWORD), ('guidItem', C.c_uint32 * 4), ('hBalloonIcon', W.HICON),
    ]


_callback = C.WINFUNCTYPE(C.c_ssize_t, W.HWND, W.UINT, W.WPARAM, W.LPARAM,
                          C.c_size_t, C.c_size_t)
_user = C.WinDLL('user32')
_common = C.WinDLL('comctl32')
_notify = C.WinDLL('shell32').Shell_NotifyIconW
_notify.argtypes = [W.DWORD, C.POINTER(_Icon)]
_user.CreateWindowExW.restype = W.HWND
_user.CreateWindowExW.argtypes = [W.DWORD, W.LPCWSTR, W.LPCWSTR, W.DWORD,
                                  C.c_int, C.c_int, C.c_int, C.c_int,
                                  W.HWND, W.HMENU, W.HINSTANCE, C.c_void_p]
_user.LoadImageW.restype = W.HANDLE
_user.LoadImageW.argtypes = [W.HINSTANCE, W.LPCWSTR, W.UINT, C.c_int, C.c_int, W.UINT]
_user.DestroyWindow.argtypes = [W.HWND]
_user.DestroyIcon.argtypes = [W.HICON]
_user.SetForegroundWindow.argtypes = [W.HWND]
_user.SetWindowPos.argtypes = [W.HWND, W.HWND, C.c_int, C.c_int, C.c_int, C.c_int, W.UINT]
_user.MonitorFromPoint.argtypes = [W.POINT, W.DWORD]
_user.MonitorFromPoint.restype = W.HANDLE
_user.GetMonitorInfoW.argtypes = [W.HANDLE, C.c_void_p]
_user.RegisterWindowMessageW.argtypes = [W.LPCWSTR]
_common.SetWindowSubclass.argtypes = [W.HWND, _callback, C.c_size_t, C.c_size_t]
_common.RemoveWindowSubclass.argtypes = [W.HWND, _callback, C.c_size_t]
_common.DefSubclassProc.argtypes = [W.HWND, W.UINT, W.WPARAM, W.LPARAM]
_common.DefSubclassProc.restype = C.c_ssize_t
_TRAY = 0x8001
_TASKBAR_CREATED = _user.RegisterWindowMessageW('TaskbarCreated')


class Tray:
    def __init__(self, root, icon_path, on_open, on_exit):
        self.root = root
        self.icon_path = str(icon_path)
        self.on_open = on_open
        self.on_exit = on_exit
        self.hwnd = self.icon = self.menu = None
        self._proc = _callback(self._dispatch)
        self._pending = deque()
        self._poll = None

    def _notify(self, action):
        # Legacy callback layout gives us the mouse message in lParam.
        data = _Icon(C.sizeof(_Icon), self.hwnd, 1, 7, _TRAY, self.icon, '룬타이머')
        return bool(_notify(action, C.byref(data)))

    def show(self):
        if self.hwnd:
            return self._notify(1) or self._notify(0)
        # Top-level, never shown. A message-only HWND misses TaskbarCreated.
        self.hwnd = _user.CreateWindowExW(0x80, 'STATIC', 'RuneTimer Tray', 0x80000000,
                                          0, 0, 0, 0, None, None, None, None)
        if not self.hwnd:
            return False
        self.icon = _user.LoadImageW(None, self.icon_path, 1, 0, 0, 0x10 | 0x40)
        if (not self.icon or not _common.SetWindowSubclass(self.hwnd, self._proc, 1, 0)
                or not self._notify(0)):
            self.close()
            return False
        self._poll = self.root.after(30, self._drain)
        return True

    def _dispatch(self, hwnd, msg, wp, lp, subclass, data):
        # Never re-enter Tcl from a native window callback, even via after_idle.
        if msg == _TRAY and wp == 1:
            if lp in (0x0202, 0x0203):  # WM_LBUTTONUP / WM_LBUTTONDBLCLK
                self._pending.append(self.on_open)
            elif lp == 0x0205:  # WM_RBUTTONUP
                self._pending.append(self._popup)
            return 0
        if _TASKBAR_CREATED and msg == _TASKBAR_CREATED:
            self._pending.append(self._recover)
            return 0
        return _common.DefSubclassProc(hwnd, msg, wp, lp)

    def _drain(self):
        self._poll = None
        try:
            while self.hwnd and self._pending:
                self._pending.popleft()()
        finally:
            if self.hwnd:
                self._poll = self.root.after(30, self._drain)

    def _recover(self):
        if self.hwnd and not self.show():
            self.on_open()

    def _popup(self):
        if not self.hwnd:
            return
        # Windows native menus run a modal message loop. Use an ordinary Tk
        # window so that an open menu cannot delay Tk timers or capture.
        if self.menu is None:
            menu = self.menu = tk.Toplevel(self.root)
            menu.withdraw()
            menu.overrideredirect(True)
            menu.attributes('-topmost', True)
            menu.configure(bg='#343b40', padx=1, pady=1)
            for label, callback in [('열기', self.on_open), ('완전 종료', self.on_exit)]:
                button = tk.Button(menu, text=label, width=15, anchor='w', relief='flat',
                                   bg='#141b20', fg='white', activebackground='#176B5B',
                                   activeforeground='white', padx=12, pady=5,
                                   command=lambda fn=callback: self._choose(fn))
                button.pack(fill='x')
                button.bind('<Return>', lambda e: e.widget.invoke())
            menu.bind('<Escape>', lambda e: menu.withdraw())
            menu.bind('<FocusOut>', lambda e: menu.after_idle(self._dismiss))
        menu = self.menu
        menu.update_idletasks()
        x, y = self.root.winfo_pointerxy()
        width, height = menu.winfo_reqwidth(), menu.winfo_reqheight()
        monitor = _user.MonitorFromPoint(W.POINT(x, y), 2)
        info = (W.LONG * 10)(40)  # MONITORINFO: size, monitor rect, work rect, flags
        if _user.GetMonitorInfoW(monitor, C.byref(info)):
            x = max(info[5], min(x, info[7] - width))
            y = max(info[6], min(y, info[8] - height))
        menu.deiconify()
        menu.update_idletasks()
        handle = int(menu.wm_frame(), 0)
        _user.SetWindowPos(handle, -1, x, y, width, height, 0x0040)
        _user.SetForegroundWindow(handle)
        menu.focus_force()

    def _dismiss(self):
        if self.menu and self.menu.focus_displayof() is None:
            self.menu.withdraw()

    def _choose(self, callback):
        self.menu.withdraw()
        self.root.after_idle(callback)

    def close(self):
        if self._poll is not None:
            self.root.after_cancel(self._poll)
            self._poll = None
        self._pending.clear()
        if self.hwnd:
            self._notify(2)
            _common.RemoveWindowSubclass(self.hwnd, self._proc, 1)
            _user.DestroyWindow(self.hwnd)
            self.hwnd = None
        if self.icon:
            _user.DestroyIcon(self.icon)
            self.icon = None
        if self.menu:
            self.menu.destroy()
            self.menu = None
