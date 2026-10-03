from pathlib import Path
import tempfile
import unittest


class InstallerTest(unittest.TestCase):
    def test_configuration_preserves_other_handlers_and_updates_once(self):
        self.assertTrue(Path(__file__).with_name('installer.py').exists(), 'Installer is not implemented')
        from installer import integrate_settings
        old = '# settings\r\nSelectionHandlers [\r\n  [\r\n    Name = Existing search\r\n    URL = https://example.com/?q=${selection}\r\n  ]\r\n]\r\nTheme = Dark\r\n'
        exe = Path(r'C:\Users\Other User\AppData\Local\SumatraDeepSeekTranslator\translator.exe')
        new = integrate_settings(old, exe)
        self.assertIn('Name = Existing search', new)
        self.assertIn('Theme = Dark', new)
        self.assertIn('"${selectionfile}"', new)
        self.assertIn('--translate', new)
        self.assertEqual(integrate_settings(new, exe), new)
        self.assertEqual(new.count('Name = DeepSeek 翻译'), 1)
        moved = integrate_settings(new, Path(r'D:\Other App\translator.exe'))
        self.assertEqual(moved.count('Name = DeepSeek 翻译'), 1)
        self.assertNotIn(str(exe), moved)
        with self.assertRaisesRegex(ValueError, '括号'):
            integrate_settings('SelectionHandlers [\n  [\n', exe)

    def test_file_update_backup_and_portable_settings(self):
        self.assertTrue(Path(__file__).with_name('installer.py').exists(), 'Installer is not implemented')
        from installer import write_settings, settings_for_executable
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            exe = root / 'SumatraPDF.exe'
            exe.write_bytes(b'not an executable')
            portable = root / 'SumatraPDF-settings.txt'
            original = b'\xef\xbb\xbfTheme = Dark\r\nSelectionHandlers [\r\n]\r\n'
            portable.write_bytes(original)
            self.assertEqual(settings_for_executable(exe), portable)
            backup = write_settings(portable, root / 'translator.exe')
            self.assertEqual(backup.read_bytes(), original)
            self.assertTrue(portable.read_bytes().startswith(b'\xef\xbb\xbf'))
            self.assertIn('DeepSeek', portable.read_text(encoding='utf-8-sig'))
            self.assertIsNone(write_settings(portable, root / 'translator.exe'))
            fresh = root / 'fresh-portable'
            fresh.mkdir()
            renamed = fresh / 'SumatraPDF-3.7.exe'
            renamed.write_bytes(b'MZ ${selectionfile} SelectToolbarNameOrSvg')
            from installer import validate_sumatra
            validate_sumatra(renamed)
            self.assertEqual(settings_for_executable(renamed), fresh / 'SumatraPDF-settings.txt')


if __name__ == '__main__':
    unittest.main()
