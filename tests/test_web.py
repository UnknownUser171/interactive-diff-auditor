import asyncio
import json
from pathlib import Path
import re
import tempfile
import unittest

try:
    from diff_auditor.web import create_app
except ModuleNotFoundError as exc:
    if exc.name not in {'fastapi', 'pydantic', 'starlette'}:
        raise
    create_app = None


@unittest.skipIf(create_app is None, 'Wymagane zależności FastAPI')
class WebTests(unittest.TestCase):
    def test_explicit_approval_and_rejection(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            path = root / 'example.py'
            original = 'try:\n    pass\nexcept:\n    pass\n'
            path.write_text(original, encoding='utf-8')
            app = create_app(root, ['example.py'])

            async def call(method, route, body=None, token=None, host='127.0.0.1'):
                headers = [(b'host', host.encode())]
                if token:
                    headers.append((b'x-auditor-token', token.encode()))
                data = json.dumps(body).encode() if body is not None else b''
                if body is not None:
                    headers.append((b'content-type', b'application/json'))
                scope = {'type': 'http', 'asgi': {'version': '3.0'}, 'http_version': '1.1',
                         'method': method, 'scheme': 'http', 'path': route, 'raw_path': route.encode(),
                         'query_string': b'', 'headers': headers, 'client': ('127.0.0.1', 1234),
                         'server': ('127.0.0.1', 8765)}
                sent = []
                received = False
                async def receive():
                    nonlocal received
                    if not received:
                        received = True
                        return {'type': 'http.request', 'body': data, 'more_body': False}
                    await asyncio.Event().wait()
                async def send(message):
                    sent.append(message)
                await asyncio.wait_for(app(scope, receive, send), 10)
                status = next(m['status'] for m in sent if m['type'] == 'http.response.start')
                payload = b''.join(m.get('body', b'') for m in sent if m['type'] == 'http.response.body')
                return status, payload

            async def scenario():
                status, page = await call('GET', '/')
                self.assertEqual(status, 200)
                token = re.search(rb"const sessionKey = '([^']+)'", page).group(1).decode()
                _, data = await call('GET', '/api/findings')
                finding = json.loads(data)[0]
                route = '/api/findings/' + finding['id']
                status, _ = await call('POST', route + '/approve', {'replacement': finding['replacement']})
                self.assertEqual(status, 403)
                status, _ = await call('GET', '/', host='example.com')
                self.assertEqual(status, 403)
                self.assertEqual(path.read_text(encoding='utf-8'), original)
                status, _ = await call('POST', route + '/reject', {}, token)
                self.assertEqual(status, 200)
                self.assertEqual(path.read_text(encoding='utf-8'), original)
                await call('POST', '/api/refresh', {}, token)
                status, _ = await call('POST', route + '/approve', {'replacement': finding['replacement']}, token)
                self.assertEqual(status, 200)
                self.assertIn('except Exception:', path.read_text(encoding='utf-8'))
            asyncio.run(scenario())
