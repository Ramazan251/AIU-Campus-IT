"""Bring the local lock owner's existing Windows window back to the user."""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import os
import socket
import time


def activate_existing_instance(lock) -> bool:
    """Return true only after the local instance's window reaches the foreground.

    A database lock may live in a shared folder. Never use a remote machine's
    process ID to select a local window, and never activate this new process.
    """
    if os.name != 'nt':
        return False
    try:
        pid, hostname, _application = lock.getLockInfo()
        local_names = {socket.gethostname().casefold(),
                       os.environ.get('COMPUTERNAME', '').casefold()}
        local_names.discard('')
        if str(hostname).casefold() not in local_names:
            return False
        pid = int(pid)
        if pid <= 0 or pid == os.getpid():
            return False
        return activate_process_window(pid)
    except (OSError, TypeError, ValueError):
        return False


def _windows_api():
    api = ctypes.WinDLL('user32', use_last_error=True)
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    signatures = {
        'EnumWindows': ([callback_type, wintypes.LPARAM], wintypes.BOOL),
        'GetWindowThreadProcessId': ([wintypes.HWND, ctypes.POINTER(wintypes.DWORD)], wintypes.DWORD),
        'GetWindowTextW': ([wintypes.HWND, wintypes.LPWSTR, ctypes.c_int], ctypes.c_int),
        'GetWindow': ([wintypes.HWND, wintypes.UINT], wintypes.HWND),
        'GetLastActivePopup': ([wintypes.HWND], wintypes.HWND),
        'IsWindowVisible': ([wintypes.HWND], wintypes.BOOL),
        'IsIconic': ([wintypes.HWND], wintypes.BOOL),
        'ShowWindow': ([wintypes.HWND, ctypes.c_int], wintypes.BOOL),
        'BringWindowToTop': ([wintypes.HWND], wintypes.BOOL),
        'SetForegroundWindow': ([wintypes.HWND], wintypes.BOOL),
        'GetForegroundWindow': ([], wintypes.HWND),
        'AttachThreadInput': ([wintypes.DWORD, wintypes.DWORD, wintypes.BOOL], wintypes.BOOL),
    }
    for name, (arguments, result) in signatures.items():
        function = getattr(api, name)
        function.argtypes, function.restype = arguments, result
    return api, callback_type


def _process_id(api, window):
    pid = wintypes.DWORD()
    api.GetWindowThreadProcessId(window, ctypes.byref(pid))
    return pid.value


def _wait_for_foreground(api, window, timeout):
    deadline = time.monotonic() + timeout
    while True:
        if api.GetForegroundWindow() == window:
            return True
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        time.sleep(min(0.02, remaining))


def _activate_foreground(api, window):
    api.BringWindowToTop(window)
    api.SetForegroundWindow(window)
    # Cross-thread activation can finish after SetForegroundWindow returns.
    if _wait_for_foreground(api, window, 0.15):
        return True

    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.GetCurrentThreadId.argtypes = []
    kernel.GetCurrentThreadId.restype = wintypes.DWORD
    current_thread = kernel.GetCurrentThreadId()
    foreground = api.GetForegroundWindow()
    foreground_thread = api.GetWindowThreadProcessId(foreground, None) if foreground else 0
    target_thread = api.GetWindowThreadProcessId(window, None)
    attached = []
    try:
        # A shortcut may start a process without its own foreground window.
        # Share input queues only for the activation attempt, then always detach.
        for thread in dict.fromkeys((foreground_thread, target_thread)):
            if thread and thread != current_thread:
                if api.AttachThreadInput(current_thread, thread, True):
                    attached.append(thread)
        api.BringWindowToTop(window)
        api.SetForegroundWindow(window)
    finally:
        for thread in reversed(attached):
            api.AttachThreadInput(current_thread, thread, False)
    return _wait_for_foreground(api, window, 0.15)


def activate_process_window(pid: int) -> bool:
    """Restore and activate this app's window for ``pid`` without restarting it.

    Matching both the PID and application title avoids unrelated process windows.
    Existing modal dialogs are respected, and maximized windows stay maximized.
    Windows may deny foreground activation; false then lets the caller explain
    that the original instance is already open instead of claiming success.
    """
    if os.name != 'nt' or pid <= 0 or pid == os.getpid():
        return False
    try:
        api, callback_type = _windows_api()
        candidates = []

        @callback_type
        def collect(window, _parameter):
            if _process_id(api, window) == pid:
                title = ctypes.create_unicode_buffer(512)
                api.GetWindowTextW(window, title, len(title))
                if title.value.startswith('AIU Campus IT'):
                    candidates.append(window)
            return True

        api.EnumWindows(collect, 0)
        if not candidates:
            return False
        # EnumWindows is in Z order; retain it for otherwise equivalent windows.
        window = max(candidates, key=lambda candidate: (
            bool(api.IsWindowVisible(candidate)),
            not bool(api.GetWindow(candidate, 4)),  # GW_OWNER
        ))
        if api.IsIconic(window):
            api.ShowWindow(window, 9)  # SW_RESTORE, only when minimized
        elif not api.IsWindowVisible(window):
            api.ShowWindow(window, 5)  # SW_SHOW preserves normal/maximized state
        popup = api.GetLastActivePopup(window)
        if popup and api.IsWindowVisible(popup) and _process_id(api, popup) == pid:
            window = popup
        return _activate_foreground(api, window)
    except (OSError, AttributeError, TypeError, ValueError):
        return False
