"""Per-user installation; no administrator permissions or bundled credentials."""
import csv
import ctypes
from ctypes import wintypes
from datetime import datetime
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import winreg

from translate import KEY_FILE, protect

APP_DIR = Path(os.environ['LOCALAPPDATA']) / 'SumatraDeepSeekTranslator'


def integrate_settings(text, executable):
    newline = '\r\n' if '\r\n' in text else '\n'
    lines = text.splitlines(keepends=True)
    opening = next((i for i, line in enumerate(lines)
                    if re.fullmatch(r'\s*SelectionHandlers\s*\[\s*', line)), None)
    entry = newline.join([
        '\t[', '\t\tName = DeepSeek 翻译',
        f'\t\tExe = "{executable}" --translate "${{selectionfile}}"',
        '\t\tKey = Ctrl + Shift + D', '\t\tSelectToolbarNameOrSvg = DeepSeek', '\t]', ''])
    if opening is None:
        return text.rstrip('\r\n') + newline + 'SelectionHandlers [' + newline + entry + ']' + newline
    depth = 1
    entry_start = None
    entries = []
    ending = None
    for i in range(opening + 1, len(lines)):
        stripped = lines[i].strip()
        if stripped == '[' or (stripped.endswith('[') and '=' not in stripped and not stripped.startswith(('#', ';'))):
            if depth == 1:
                entry_start = i
            depth += 1
        elif stripped == ']':
            depth -= 1
            if depth == 1 and entry_start is not None:
                entries.append((entry_start, i + 1))
                entry_start = None
            if depth == 0:
                ending = i
                break
    if ending is None:
        raise ValueError('SelectionHandlers 括号不完整，请先修复 SumatraPDF 设置文件。')
    removals = set()
    for begin, end in entries:
        block = ''.join(lines[begin:end])
        if re.search(r'^\s*Name\s*=\s*DeepSeek 翻译\s*$', block, re.MULTILINE):
            removals.update(range(begin, end))
    kept = ''.join(lines[i] for i in range(opening + 1, ending) if i not in removals)
    return ''.join(lines[:opening + 1]) + kept + entry + ''.join(lines[ending:])


def write_settings(path, executable):
    path = Path(path)
    original = path.read_bytes() if path.exists() else b''
    text = original.decode('utf-8-sig')
    updated = integrate_settings(text, executable)
    data = (b'\xef\xbb\xbf' if original.startswith(b'\xef\xbb\xbf') else b'') + updated.encode('utf-8')
    if data == original:
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    backup = path.with_name(path.name + '.before-deepseek-' + datetime.now().strftime('%Y%m%d-%H%M%S-%f') + '.bak')
    backup.write_bytes(original)
    descriptor, temp_path = tempfile.mkstemp(dir=path.parent, prefix='deepseek-settings-', suffix='.tmp')
    try:
        with os.fdopen(descriptor, 'wb') as output:
            output.write(data)
        if (path.read_bytes() if path.exists() else b'') != original:
            raise RuntimeError('SumatraPDF 正在写入设置，请关闭 SumatraPDF 后重新安装。')
        os.replace(temp_path, path)
    finally:
        if os.path.exists(temp_path):
            os.unlink(temp_path)
    return backup


def settings_for_executable(executable):
    executable = Path(executable).resolve()
    portable = executable.parent / 'SumatraPDF-settings.txt'
    if portable.exists():
        return portable
    installed = False
    for variable in ('ProgramFiles', 'ProgramFiles(x86)'):
        if os.environ.get(variable) and executable.is_relative_to(Path(os.environ[variable]).resolve()):
            installed = True
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(hive, r'Software\Microsoft\Windows\CurrentVersion\Uninstall\SumatraPDF',
                                    0, winreg.KEY_READ | view) as key:
                    location = Path(winreg.QueryValueEx(key, 'InstallLocation')[0].strip('"')).resolve()
                    installed = installed or executable == (location if location.suffix.lower() == '.exe' else location / executable.name)
            except OSError:
                pass
    return Path(os.environ['LOCALAPPDATA']) / 'SumatraPDF' / 'SumatraPDF-settings.txt' if installed else portable


def discover_sumatra():
    candidates = [Path(sys.executable).parent / 'SumatraPDF.exe']
    # Detect a running portable copy without searching the user's disks.
    try:
        rows = csv.reader(subprocess.check_output(
            ['tasklist', '/FI', 'IMAGENAME eq SumatraPDF*', '/FO', 'CSV', '/NH'],
            creationflags=subprocess.CREATE_NO_WINDOW, timeout=5).decode('mbcs', errors='replace').splitlines())
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        for row in rows:
            if len(row) < 2 or not row[0].lower().startswith('sumatrapdf') or 'install' in row[0].lower():
                continue
            handle = kernel.OpenProcess(0x1000, False, int(row[1]))
            if handle:
                try:
                    buffer = ctypes.create_unicode_buffer(32768)
                    size = wintypes.DWORD(len(buffer))
                    if kernel.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
                        candidates.insert(0, Path(buffer.value))
                finally:
                    kernel.CloseHandle(handle)
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            for subkey, value in (
                (r'Software\Microsoft\Windows\CurrentVersion\App Paths\SumatraPDF.exe', ''),
                (r'Software\Microsoft\Windows\CurrentVersion\Uninstall\SumatraPDF', 'InstallLocation')):
                try:
                    with winreg.OpenKey(hive, subkey, 0, winreg.KEY_READ | view) as key:
                        result = Path(winreg.QueryValueEx(key, value)[0].strip('"'))
                        candidates.append(result / 'SumatraPDF.exe' if value else result)
                except OSError:
                    pass
    for variable in ('LOCALAPPDATA', 'ProgramFiles', 'ProgramFiles(x86)'):
        if os.environ.get(variable):
            candidates.append(Path(os.environ[variable]) / 'SumatraPDF' / 'SumatraPDF.exe')
    return next((path for path in candidates if path.is_file()), None)


def validate_sumatra(path):
    path = Path(path)
    if path.suffix.lower() != '.exe' or not path.is_file():
        raise ValueError('请选择有效的 SumatraPDF.exe。')
    if 'install' in path.name.lower():
        raise ValueError('请选择阅读器程序或便携版 EXE，不要选择 SumatraPDF 安装包。')
    binary = path.read_bytes()
    if not binary.startswith(b'MZ') or b'${selectionfile}' not in binary or b'SelectToolbarNameOrSvg' not in binary:
        raise ValueError('此 SumatraPDF 版本不支持划词文件接口，请先升级到支持该功能的 3.7 预发布版或更新版本。')


def install_program(executable, settings):
    validate_sumatra(executable)
    if not getattr(sys, 'frozen', False):
        raise RuntimeError('请运行打包后的安装 EXE。开发测试请使用单元测试。')
    APP_DIR.mkdir(parents=True, exist_ok=True)
    target = APP_DIR / 'translator.exe'
    source = Path(sys.executable)
    if source.resolve() != target.resolve():
        temporary = APP_DIR / 'translator-new.exe'
        try:
            shutil.copy2(source, temporary)
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)
    return target, write_settings(settings, target)


def show_installer():
    root = tk.Tk()
    root.title('SumatraPDF · DeepSeek 翻译安装')
    root.resizable(False, False)
    frame = ttk.Frame(root, padding=16)
    frame.pack(fill='both', expand=True)
    detected = discover_sumatra()
    executable = tk.StringVar(value=str(detected) if detected else '')
    settings = tk.StringVar(value=str(settings_for_executable(detected)) if detected else '')
    key = tk.StringVar()

    def browse_executable():
        selected = filedialog.askopenfilename(parent=root, title='选择 SumatraPDF.exe',
                                              filetypes=[('SumatraPDF / 便携版', 'SumatraPDF*.exe'), ('程序', '*.exe')])
        if selected:
            executable.set(selected)
            settings.set(str(settings_for_executable(selected)))

    def browse_settings():
        selected = filedialog.askopenfilename(parent=root, title='选择 SumatraPDF 设置文件',
                                              filetypes=[('SumatraPDF 设置', 'SumatraPDF-settings.txt')])
        if selected:
            settings.set(selected)

    ttk.Label(frame, text='安装后：选中文字 → DeepSeek → 自适应小译文窗', font=('Microsoft YaHei UI', 10)).grid(row=0, column=0, columnspan=2, sticky='w', pady=(0, 12))
    ttk.Label(frame, text='SumatraPDF 程序').grid(row=1, column=0, sticky='w')
    ttk.Entry(frame, textvariable=executable, width=56).grid(row=2, column=0, sticky='we')
    ttk.Button(frame, text='浏览…', command=browse_executable).grid(row=2, column=1, padx=(8, 0))
    ttk.Label(frame, text='设置文件（安装版 / 便携版自动识别，可手动指定）').grid(row=3, column=0, sticky='w', pady=(10, 0))
    ttk.Entry(frame, textvariable=settings, width=56).grid(row=4, column=0, sticky='we')
    ttk.Button(frame, text='浏览…', command=browse_settings).grid(row=4, column=1, padx=(8, 0))
    ttk.Label(frame, text='你自己的 DeepSeek API Key').grid(row=5, column=0, sticky='w', pady=(10, 0))
    key_entry = ttk.Entry(frame, textvariable=key, show='*', width=56)
    key_entry.grid(row=6, column=0, columnspan=2, sticky='we')
    ttk.Label(frame, text='安装包不含任何 Key。Key 只在本机加密保存。\n翻译将选中文字发送至 DeepSeek，API 按用量计费。', wraplength=460).grid(row=7, column=0, columnspan=2, sticky='w', pady=10)
    status = tk.StringVar(value='已找到 SumatraPDF。' if detected else '未找到 SumatraPDF，请点击浏览手动选择。')
    ttk.Label(frame, textvariable=status, wraplength=460).grid(row=8, column=0, columnspan=2, sticky='w')

    def install():
        try:
            if not executable.get().strip() or not settings.get().strip():
                raise ValueError('请先选择 SumatraPDF 程序和设置文件。')
            own_key = key.get().strip()
            if not own_key and not KEY_FILE.exists():
                raise ValueError('请输入你自己的 DeepSeek API Key。')
            if own_key and any(c.isspace() for c in own_key):
                raise ValueError('API Key 不能含有空白字符。')
            validate_sumatra(executable.get())
            if own_key:
                KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
                KEY_FILE.write_bytes(protect(own_key.encode('utf-8')))
                key.set('')
            target, backup = install_program(executable.get(), Path(settings.get()))
        except (OSError, ValueError, RuntimeError) as error:
            messagebox.showerror('安装失败', str(error), parent=root)
            return
        status.set('安装完成。请重新打开 SumatraPDF 后选中文字。')
        messagebox.showinfo('安装完成', '重新打开 SumatraPDF，选中文字后点击 DeepSeek。\n也可按 Ctrl+Shift+D。\n\n程序已复制到本机，可以删除下载的安装包。\n原设置已备份，API Key 不会随安装包分享。', parent=root)
        root.destroy()

    ttk.Button(frame, text='安装 / 更新到 SumatraPDF', command=install).grid(row=9, column=0, columnspan=2, pady=(12, 0))
    if not detected:
        root.after(200, browse_executable)
    key_entry.focus_set()
    root.mainloop()
