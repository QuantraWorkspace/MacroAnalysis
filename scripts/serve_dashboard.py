"""Local-only dashboard server. Keys stay in the backend, outside the served folder."""
from config import LOOPBACK_NAMES, SERVER_HOST, SERVER_PORT
from log_util import warn
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs
from pathlib import Path
import argparse
import json
from config import FEED_MAX_INPUT_BYTES
import re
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
    except Exception as error:
        warn('serve_dashboard', error)
    path=OUT/'current.json'
    return json.loads(path.read_text()) if path.exists() else json.loads((OUT/'data.json').read_text())

def loopback_hosts(port):
    return tuple(f'{name}:{port}' for name in LOOPBACK_NAMES)


def allowed_origins(port):
    return tuple(f'http://{host}' for host in loopback_hosts(port))


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass  # Never log key-bearing requests or provider response bodies.

    def allowed(self):
        return self.headers.get('Host','') in loopback_hosts(self.server.server_port)

    def reply(self,payload,status=200,mime='application/json',filename=None):
        body=json.dumps(payload,allow_nan=False).encode() if mime=='application/json' else payload
        self.send_response(status)
        self.send_header('Content-Type',mime)
        self.send_header('Content-Length',str(len(body)))
        if filename is not None:
            safe_name=re.sub(r'[^a-zA-Z0-9._-]','_',Path(filename).name)
            self.send_header('Content-Disposition',f'attachment; filename="{safe_name}"')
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
        if path.startswith('/vendor/'):
            vendor=(OUT/'vendor').resolve(); f=(OUT/path.lstrip('/')).resolve()
            if f.is_file() and vendor in f.parents:
                mime={'.css':'text/css','.js':'text/javascript'}.get(f.suffix,'application/octet-stream')
                return self.reply(f.read_bytes(),mime=mime)
            return self.reply({'error':'Not found'},404)
        if path=='/api/heartbeat':
            import io, contextlib, heartbeat
            buf=io.StringIO()
            with contextlib.redirect_stdout(buf):
                heartbeat.main()
            return self.reply(json.loads(buf.getvalue().strip().splitlines()[-1]))
        if path=='/api/workspace':
            from workspace import read
            try: return self.reply(read())
            except (ValueError, OSError): return self.reply({'error':'Workspace could not be read.'}, 503)
        if path=='/api/calendar':
            from economic_calendar import calendar
            try:
                return self.reply(calendar())
            except ValueError as error:
                return self.reply({'error': str(error)}, 503)
        if path=='/api/event-reactions':
            import subprocess, sys as _sys
            try:
                out=subprocess.run([_sys.executable,str(Path(__file__).with_name('event_reaction.py'))],capture_output=True,timeout=60,text=True).stdout
                return self.reply(json.loads(out))
            except (subprocess.TimeoutExpired, ValueError, OSError):
                return self.reply({'error':'Event reaction data is unavailable or timed out.'}, 503)
        if path=='/api/fx-scorecards':
            import subprocess, sys as _sys
            args=[_sys.executable,str(Path(__file__).with_name('fx_scorecards.py'))]
            if parse_qs(urlsplit(self.path).query).get('refresh'):
                args.append('--refresh')
            try:
                out=subprocess.run(args,capture_output=True,timeout=240,text=True).stdout
                return self.reply(json.loads(out))
            except (subprocess.TimeoutExpired, ValueError, OSError):
                return self.reply({'error':'FX scorecard data is unavailable or timed out.'}, 503)
        if path=='/api/event-research':
            from economic_calendar import saved_report
            event_id=parse_qs(urlsplit(self.path).query).get('eventId',[''])[0]
            try:
                return self.reply({'research':saved_report(event_id)})
            except ValueError as error:
                return self.reply({'error':str(error)},400)
            except OSError:
                return self.reply({'error':'Saved analysis could not be read.'},503)
        if path=='/api/analytics':
            from app_accuracy import report
            try:
                return self.reply(report(current()))
            except (ValueError, OSError):
                return self.reply({'error': 'Accuracy dashboard could not read saved outcomes.'}, 503)
        if path=='/api/accuracy':
            from accuracy import report
            return self.reply(report())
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
            except Exception as error:
                warn('serve_dashboard', error)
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
        # Fixed allow-list built from our own port, never echoed from the request's Host header.
        if not self.allowed() or (origin is not None and origin not in allowed_origins(self.server.server_port)) or self.headers.get('X-Macro-Token')!=TOKEN:
            return self.reply({'error':'Request origin or session token rejected'},403)
        try:
            length=int(self.headers.get('Content-Length','0'))
            if not 0<=length<=(200000 if urlsplit(self.path).path == '/api/technical-analysis' else FEED_MAX_INPUT_BYTES if urlsplit(self.path).path == '/api/feed' else 20000 if urlsplit(self.path).path == '/api/workspace' else 4096):
                return self.reply({'error':'Request too large'},413)
            body=json.loads(self.rfile.read(length) or b'{}')
            if not isinstance(body,dict):
                raise ValueError('Invalid request')
        except (ValueError,TypeError):
            return self.reply({'error':'Invalid JSON request'},400)
        path=urlsplit(self.path).path
        if path=='/api/event-analysis/export':
            from analysis_export import export_analysis
            event_id=body.get('eventId')
            export_format=body.get('format')
            if not isinstance(event_id,str) or not re.fullmatch(r'[a-f0-9]{24}',event_id):
                return self.reply({'error':'Invalid calendar event.'},400)
            if export_format not in ('xlsx','pdf'):
                return self.reply({'error':'Choose Excel or PDF for the export.'},400)
            try:
                result=export_analysis(event_id,export_format)
                return self.reply(result['data'],mime=result['mime'],filename=result['filename'])
            except ValueError as error:
                return self.reply({'error':str(error)},400)
            except Exception as error:
                warn('serve_dashboard', error)
                return self.reply({'error':'The analysis could not be exported. Please try again.'},503)
        if path=='/api/feed':
            import subprocess
            from feed_runner import run
            try:
                return self.reply(run(body.get('name'), body.get('args'), body.get('input')))
            except ValueError as error:
                return self.reply({'error':str(error)},400)
            except (subprocess.TimeoutExpired, OSError) as error:
                warn('serve_dashboard feed', error)
                return self.reply({'error':'Feed is unavailable or timed out.'},503)
        if path=='/api/workspace':
            from workspace import write
            try: return self.reply(write(body, [s['id'] for s in current()['series']]))
            except ValueError as error: return self.reply({'error':str(error)}, 400)
            except OSError: return self.reply({'error':'Workspace could not be saved.'}, 503)
        if path=='/api/gold-market-data':
            from gold_market_data import fetch_gold
            try:
                return self.reply({'market': fetch_gold(body.get('timeframe'))})
            except ValueError as error:
                return self.reply({'error': str(error)}, 400)
        if path=='/api/technical-analysis':
            from technical_analysis import analyze
            if not LOCK.acquire(blocking=False):
                return self.reply({'error': 'Another analysis or refresh is running.'}, 409)
            try:
                return self.reply({'analysis': analyze(body)})
            except ValueError as error:
                return self.reply({'error': str(error)}, 400)
            finally:
                LOCK.release()
        if path=='/api/accuracy/actual':
            from accuracy import record_actual, report
            try:
                record_actual(body.get('eventId'), body.get('actual', ''), body.get('sourceUrl', ''))
                return self.reply(report())
            except (ValueError, TypeError) as error:
                return self.reply({'error': str(error)}, 400)
        if path=='/api/gold-bias/freeze':
            from app_accuracy import freeze_gold_bias
            try:
                row = freeze_gold_bias(payload=body)
                return self.reply({'success': True, 'row': row})
            except ValueError as error:
                return self.reply({'error': str(error)}, 400)
            except Exception as error:
                warn('serve_dashboard', error)
                return self.reply({'error': 'Gold bias could not be frozen.'}, 503)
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
        except Exception as error:
            warn('serve_dashboard', error)
            return self.reply({'error':'The operation failed. Previous data was preserved. Retry or check the local server setup.'},500)
        finally:
            LOCK.release()

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--port',type=int,default=SERVER_PORT)
    parser.add_argument('--open',action='store_true')
    args=parser.parse_args()
    if args.open:
        import webbrowser
        from urllib.request import urlopen
        try:
            with urlopen(f'http://{SERVER_HOST}:{args.port}/api/status',timeout=1) as response:
                running=json.load(response)
            if 'csrf' in running and 'keyConfigured' in running:
                webbrowser.open(f'http://{SERVER_HOST}:{args.port}')
                raise SystemExit(0)
        except (OSError,ValueError):
            pass
    server=ThreadingHTTPServer((SERVER_HOST,args.port),Handler)
    print(f'Macro Observatory: http://127.0.0.1:{args.port}',flush=True)
    if args.open:
        import webbrowser
        threading.Timer(.5,lambda:webbrowser.open(f'http://{SERVER_HOST}:{args.port}')).start()
    server.serve_forever()
