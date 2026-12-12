import importlib.util
import io
import json
from pathlib import Path
import unittest
from unittest.mock import Mock, patch
import http.client
import http.server
import queue
import threading
import time


class TranslationTest(unittest.TestCase):
    def test_copy_does_not_clear_clipboard_before_translation(self):
        import translate as app

        window = app.Translator.__new__(app.Translator)
        window.root = Mock()
        window.output = Mock()
        for empty in ('', ' \n'):
            window.output.get.return_value = empty
            window.copy()
        window.root.clipboard_clear.assert_not_called()
        window.root.clipboard_append.assert_not_called()

        window.output.get.return_value = '译文\n第二行'
        window.copy()
        window.root.clipboard_clear.assert_called_once_with()
        window.root.clipboard_append.assert_called_once_with('译文\n第二行')

    def test_copy_button_enables_only_after_visible_translation(self):
        import translate as app

        window = app.Translator('example')
        try:
            self.assertTrue(window.copy_button.instate(['disabled']))
            window.events.put(('text', ' '))
            window.poll()
            self.assertTrue(window.copy_button.instate(['disabled']))
            window.events.put(('text', '译文'))
            window.poll()
            self.assertFalse(window.copy_button.instate(['disabled']))
            with patch.object(window, 'load_key', return_value='test-key'), patch.object(app.threading, 'Thread'):
                window.start()
            self.assertTrue(window.copy_button.instate(['disabled']))
        finally:
            window.close()

    def test_popup_closes_after_focus_moves_outside(self):
        import tkinter as tk
        import translate as app
        window = app.Translator('hello')
        other = tk.Toplevel(window.root)
        other.withdraw()
        try:
            window.events.put(('text', '译文'))
            window.events.put(('done', '测试完成'))
            window.poll()
            window.root.update()
            window.root.focus_force()
            window.root.update()
            window.output.focus_set()
            window.root.update()
            window.root.after(150, window.root.quit)
            window.root.mainloop()
            self.assertTrue(window.root.winfo_exists(), 'Focus within the popup must not close it')
            other.deiconify()
            other.focus_force()
            window.root.update()
            window.root.after(250, window.root.quit)
            window.root.mainloop()
            self.assertTrue(window.closed.is_set(), 'Focus outside the popup must close it')
        finally:
            if not window.closed.is_set():
                window.close()

    def test_stream_and_encrypted_key(self):
        path = Path(__file__).with_name('translate.py')
        self.assertTrue(path.exists(), 'DeepSeek translation helper is not implemented')
        spec = importlib.util.spec_from_file_location('translate', path)
        app = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(app)
        event = lambda obj: ('data: ' + json.dumps(obj, ensure_ascii=False) + '\n\n').encode('utf-8')
        wire = event({'choices': [{'delta': {'content': '实验'}}]})
        wire += event({'choices': [{'delta': {'content': '成功。'}, 'finish_reason': 'stop'}]})
        wire += b'data: [DONE]\n\n'
        self.assertEqual(''.join(app.read_stream(io.BytesIO(wire))), '实验成功。')
        with self.assertRaisesRegex(RuntimeError, '截断'):
            list(app.read_stream(io.BytesIO(event({'choices': [{'delta': {}, 'finish_reason': 'length'}]}))))
        with self.assertRaisesRegex(RuntimeError, '中断'):
            list(app.read_stream(io.BytesIO(wire.split(b'data: [DONE]')[0].split(b'\n\n')[0] + b'\n\n')))
        secret = b'test-key-not-a-real-secret'
        encrypted = app.protect(secret)
        self.assertNotIn(secret, encrypted)
        self.assertEqual(app.protect(encrypted, decrypt=True), secret)
        body = app.request_body('"quoted"\n中文')
        self.assertEqual(body['model'], 'deepseek-flash')
        self.assertEqual(body['thinking']['type'], 'disabled')
        self.assertTrue(body['stream'])
        self.assertEqual(body['messages'][1]['content'], '"quoted"\n中文')

    def test_http_stream_and_authentication_error(self):
        import translate as app

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                if self.headers['Authorization'] != 'Bearer local-test-key':
                    self.send_error(401)
                    return
                assert body['model'] == 'deepseek-flash'
                assert body['thinking'] == {'type': 'disabled'}
                self.send_response(200)
                self.send_header('Content-Type', 'text/event-stream')
                if body['messages'][1]['content'] == 'truncate connection':
                    self.send_header('Transfer-Encoding', 'chunked')
                    self.end_headers()
                    packet = b'data: {"choices": [{"delta": {"content": "partial"}}]}\n\n'
                    self.wfile.write(f'{len(packet):x}\r\n'.encode() + packet + b'\r\n')
                    self.close_connection = True
                    return  # Deliberately omit the terminating HTTP chunk.
                self.end_headers()
                self.wfile.write(('data: ' + json.dumps({'choices': [{'delta': {'content': '译文。'}}]}, ensure_ascii=False) + '\n\ndata: [DONE]\n\n').encode())

            def log_message(self, *_):
                pass

        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        original = app.ENDPOINT
        app.ENDPOINT = f'http://127.0.0.1:{server.server_port}/chat/completions'
        try:
            client = app.Translator.__new__(app.Translator)
            client.text = 'source text'
            client.events = queue.Queue()
            client.closed = threading.Event()
            client.started = time.monotonic()
            client.worker('local-test-key')
            self.assertEqual(client.events.get_nowait(), ('text', '译文。'))
            self.assertIn('翻译完成', client.events.get_nowait()[1])
            client.worker('incorrect-local-key')
            self.assertIn('Key 无效', client.events.get_nowait()[1])
            client.text = 'truncate connection'
            client.worker('local-test-key')
            self.assertEqual(client.events.get_nowait(), ('text', 'partial'))
            kind, message = client.events.get_nowait()
            self.assertEqual(kind, 'done')
            self.assertIn('中断', message)
            # urllib's iteration can also raise IncompleteRead instead of returning EOF.
            class BrokenResponse:
                def __enter__(self):
                    return self
                def __exit__(self, *_):
                    pass
                def __iter__(self):
                    yield b'data: {"choices": [{"delta": {"content": "partial"}}]}\n'
                    raise http.client.IncompleteRead(b'broken')
            with patch.object(app.urllib.request, 'urlopen', return_value=BrokenResponse()):
                client.worker('local-test-key')
            self.assertEqual(client.events.get_nowait(), ('text', 'partial'))
            self.assertIn('网络连接失败', client.events.get_nowait()[1])
        finally:
            app.ENDPOINT = original
            server.shutdown()
            server.server_close()

    def test_window_receives_stream(self):
        import translate as app
        window = app.Translator('hello')
        try:
            window.started = time.monotonic()
            window.events.put(('text', '中文译文'))
            window.events.put(('done', '测试完成'))
            window.poll()
            window.root.update()
            self.assertEqual(window.output.get('1.0', 'end-1c'), '中文译文')
            self.assertEqual(window.status.get(), '测试完成')
            short_size = (window.root.winfo_width(), window.root.winfo_height())
            self.assertLess(short_size[0], 400)
            self.assertLess(short_size[1], 200)
            window.events.put(('text', '\n' + '这是一个用于验证长段落自动展开的译文。' * 35))
            window.poll()
            window.root.update()
            self.assertGreater(window.root.winfo_height(), short_size[1])
            self.assertLessEqual(window.root.winfo_width(), 650)
            self.assertLessEqual(window.root.winfo_height(), 650)
        finally:
            window.close()


if __name__ == '__main__':
    unittest.main()
