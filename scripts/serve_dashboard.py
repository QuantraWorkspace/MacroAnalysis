"""Local-only dashboard server. Keys stay in the backend, outside the served folder."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit
from pathlib import Path
import argparse
import json
import secrets
import threading
from live_data import OUT, refresh
from forecast import config, generate, context

TOKEN=secrets.token_urlsafe(32)
LOCK=threading.Lock()

def current():
    try:
        from database import get_macro_snapshot
        data = get_macro_snapshot('current')
        if data:
            return data
    except Exception:
        pass
    path=OUT/'current.json'
    return json.loads(path.read_text()) if path.exists() else json.loads((OUT/'data.json').read_text())

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass  # Never log key-bearing requests or provider response bodies.

    def allowed(self):
        host=self.headers.get('Host','')
        return host in (f'127.0.0.1:{self.server.server_port}',f'localhost:{self.server.server_port}')

    def reply(self,payload,status=200,mime='application/json'):
        body=json.dumps(payload,allow_nan=False).encode() if mime=='application/json' else payload
        self.send_response(status)
        self.send_header('Content-Type',mime)
        self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self.allowed():
            return self.reply({'error':'Invalid host'},403)
        path=urlsplit(self.path).path
        if path in ('/','/index.html'):
            return self.reply((OUT/'index.html').read_bytes(),mime='text/html; charset=utf-8')
        if path=='/api/status':
            try:
                c=config()
            except ValueError as e:
                return self.reply({'error':str(e)},400)
            data=current()
            return self.reply({'csrf':TOKEN,'keyConfigured':bool(c['key']),'model':c['model'],
                               'refreshedAt':data.get('refreshedAt'),'mode':data.get('mode'),
                               'busy':LOCK.locked()})
        if path=='/api/data':
            return self.reply(current())
        if path=='/api/forecast':
            result = None
            try:
                from database import get_latest_forecast_run
                result = get_latest_forecast_run()
            except Exception:
                pass
            if not result:
                f=OUT/'forecast.json'
                result=json.loads(f.read_text()) if f.exists() else None
            # Prompt inputs are public macro data, but the browser only needs results.
            if result:
                result.pop('input',None)
            return self.reply({'forecast':result})
        if path=='/api/forecast-context':
            try:
                ctx=context(current())
                return self.reply({'targets':len(ctx['targets']),'excluded':ctx['excluded']})
            except ValueError as e:
                return self.reply({'error':str(e)},400)
        if path=='/archive.html':
            f=OUT/'archive.html'
            if f.exists():
                return self.reply(f.read_bytes(),mime='text/html; charset=utf-8')
        return self.reply({'error':'Not found'},404)

    def do_POST(self):
        origin=self.headers.get('Origin')
        expected=f'http://{self.headers.get("Host","")}'
        if not self.allowed() or origin not in (None,expected) or self.headers.get('X-Macro-Token')!=TOKEN:
            return self.reply({'error':'Request origin or session token rejected'},403)
        try:
            length=int(self.headers.get('Content-Length','0'))
            if not 0<=length<=4096:
                return self.reply({'error':'Request too large'},413)
            body=json.loads(self.rfile.read(length) or b'{}')
            if not isinstance(body,dict):
                raise ValueError('Invalid request')
        except (ValueError,TypeError):
            return self.reply({'error':'Invalid JSON request'},400)
        path=urlsplit(self.path).path
        if path not in ('/api/refresh','/api/forecast'):
            return self.reply({'error':'Not found'},404)
        if not LOCK.acquire(blocking=False):
            return self.reply({'error':'A refresh or forecast is already running. Please wait.'},409)
        try:
            if path=='/api/refresh':
                data=refresh()
                return self.reply({'data':data})
            result=generate(current());result.pop('input',None)
            return self.reply({'forecast':result})
        except ValueError as e:
            return self.reply({'error':str(e)},400)
        except Exception:
            return self.reply({'error':'The operation failed. Previous data was preserved. Retry or check the local server setup.'},500)
        finally:
            LOCK.release()

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--port',type=int,default=8765)
    parser.add_argument('--open',action='store_true')
    args=parser.parse_args()
    if args.open:
        import webbrowser
        from urllib.request import urlopen
        try:
            with urlopen(f'http://127.0.0.1:{args.port}/api/status',timeout=1) as response:
                running=json.load(response)
            if 'csrf' in running and 'keyConfigured' in running:
                webbrowser.open(f'http://127.0.0.1:{args.port}')
                raise SystemExit(0)
        except (OSError,ValueError):
            pass
    server=ThreadingHTTPServer(('127.0.0.1',args.port),Handler)
    print(f'Macro Observatory: http://127.0.0.1:{args.port}',flush=True)
    if args.open:
        import webbrowser
        threading.Timer(.5,lambda:webbrowser.open(f'http://127.0.0.1:{args.port}')).start()
    server.serve_forever()
