"""One EXE: double-click to install; SumatraPDF invokes --translate."""
import argparse
import json
from pathlib import Path
import sys
import tempfile
import installer
import tkinter as tk
from tkinter import messagebox

from installer import show_installer, write_settings
from translate import Translator, protect, request_body


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--translate', metavar='UTF8_SELECTION_FILE')
    parser.add_argument('--self-check', metavar='REPORT_JSON')
    args = parser.parse_args()
    if args.self_check:
        # Checks the actual frozen Python, Tk, encryption and configuration paths without credentials.
        with tempfile.TemporaryDirectory() as directory:
            settings = Path(directory) / 'settings.txt'
            settings.write_text('Theme = Dark\nSelectionHandlers [\n]\n', encoding='utf-8')
            backup = write_settings(settings, Path(directory) / 'translator.exe')
            assert backup.exists() and 'Theme = Dark' in settings.read_text(encoding='utf-8')
            assert write_settings(settings, Path(directory) / 'translator.exe') is None
            if getattr(sys, 'frozen', False):
                sumatra = Path(directory) / 'SumatraPDF.exe'
                sumatra.write_bytes(b'MZ ${selectionfile} SelectToolbarNameOrSvg')
                original_app_dir = installer.APP_DIR
                installer.APP_DIR = Path(directory) / 'InstalledTranslator'
                try:
                    target, _ = installer.install_program(sumatra, settings)
                    assert target.read_bytes() == Path(sys.executable).read_bytes()
                    assert str(target) in settings.read_text(encoding='utf-8')
                    assert installer.install_program(sumatra, settings)[1] is None
                finally:
                    installer.APP_DIR = original_app_dir
        assert protect(protect(b'packaged-test'), decrypt=True) == b'packaged-test'
        window = Translator('test')
        window.root.withdraw()
        window.events.put(('text', '小译文窗'))
        window.events.put(('done', '测试完成'))
        window.poll()
        window.root.update_idletasks()
        window.close()
        Path(args.self_check).write_text(json.dumps({'ok': True, 'frozen': bool(getattr(sys, 'frozen', False)),
                                                    'model': request_body('test')['model'],
                                                    'key_bundled': False}), encoding='utf-8')
        return
    if args.translate:
        try:
            text = Path(args.translate).read_text(encoding='utf-8-sig')
        except (OSError, UnicodeError):
            root = tk.Tk()
            root.withdraw()
            messagebox.showerror('DeepSeek 翻译', '无法读取选中文字，请重新选择后重试。', parent=root)
            root.destroy()
            return
        window = Translator(text)
        window.root.after(100, window.start)
        window.root.mainloop()
    else:
        show_installer()


if __name__ == '__main__':
    main()
