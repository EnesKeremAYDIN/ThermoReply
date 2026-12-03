"""Loopback-only ThermoReply panel; no cloud, shell, OTA or file-browser API."""
import argparse
import asyncio
from concurrent.futures import TimeoutError as FutureTimeout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
import threading
import traceback
from urllib.parse import urlsplit

from panel_service import PanelService, PanelError

ROOT=Path(__file__).resolve().parent
ASSETS={'/':('index.html','text/html; charset=utf-8'),
        '/app.js':('app.js','text/javascript; charset=utf-8'),
        '/style.css':('style.css','text/css; charset=utf-8'),
        '/favicon.svg':('icons/thermostat.svg','image/svg+xml')}
ICON_ASSETS={f'/icons/{path.name}':(path,'image/svg+xml') for path in (ROOT/'web/icons').glob('*.svg')}
ASSETS.update(ICON_ASSETS)


class BLEWorker:
    def __init__(self,address=None,settings_file=None,model_header=None):
        self.loop=asyncio.new_event_loop()
        self.ready=threading.Event()
        self.address,self.settings_file,self.model_header=address,settings_file,model_header
        self.thread=threading.Thread(target=self.run,name='ThermoReply-BLE',daemon=True)
        self.thread.start()
        if not self.ready.wait(10): raise RuntimeError('BLE worker did not initialize')

    def run(self):
        asyncio.set_event_loop(self.loop)
        self.service=PanelService(self.address,self.settings_file,model_header=self.model_header)
        self.watcher=self.loop.create_task(self.service.watch_connection())
        self.ready.set()
        self.loop.run_forever()

    def call(self,name,*args):
        future=asyncio.run_coroutine_threadsafe(getattr(self.service,name)(*args),self.loop)
        try: return future.result(timeout=65)
        except FutureTimeout:
            future.cancel()
            raise PanelError('The operation timed out. Refresh the connection status.',504,'timeout')

    def close(self):
        try: self.call('disconnect')
        except Exception: pass
        self.loop.call_soon_threadsafe(self.watcher.cancel)
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(timeout=5)


class PanelHTTPServer(ThreadingHTTPServer):
    daemon_threads=True
    request_queue_size=16

    def __init__(self,port,worker):
        self.worker=worker
        self.token=secrets.token_urlsafe(32)
        super().__init__(('127.0.0.1',port),PanelHandler)
        port=self.server_address[1]
        self.hosts={f'127.0.0.1:{port}',f'localhost:{port}'}
        self.origins={f'http://{host}' for host in self.hosts}


class PanelHandler(BaseHTTPRequestHandler):
    server_version='ThermoReply'
    sys_version=''

    def setup(self):
        super().setup()
        self.connection.settimeout(10)

    def log_message(self,format,*args):
        # Do not log source snippets, session tokens or arbitrary request text.
        pass

    def send_content(self,status,data,mime='application/json; charset=utf-8'):
        if not isinstance(data,bytes): data=json.dumps(data,ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type',mime)
        self.send_header('Content-Length',str(len(data)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.end_headers()
        try: self.wfile.write(data)
        except (BrokenPipeError,ConnectionResetError): pass

    def trusted(self,mutating=False):
        if self.headers.get('Host') not in self.server.hosts:
            raise PanelError('Localhost Host header required.',403,'forbidden_host')
        origin=self.headers.get('Origin')
        if origin and origin not in self.server.origins:
            raise PanelError('Cross-origin access is not allowed.',403,'forbidden_origin')
        if self.headers.get('Sec-Fetch-Site')=='cross-site' and (mutating or urlsplit(self.path).path.startswith('/api/')):
            raise PanelError('Cross-site access is not allowed.',403,'forbidden_origin')
        if mutating and not secrets.compare_digest(self.headers.get('X-ThermoReply-Token',''),self.server.token):
            raise PanelError('Panel session expired. Reload the page.',403,'invalid_session')

    def do_GET(self):
        try:
            self.trusted()
            path=urlsplit(self.path).path
            if path in ASSETS:
                filename,mime=ASSETS[path]
                return self.send_content(200,(ROOT/'web'/filename).read_bytes(),mime)
            if path=='/api/session':
                return self.send_content(200,{'application':'ThermoReply','token':self.server.token,'state':self.server.worker.call('snapshot')})
            if path=='/api/state': return self.send_content(200,self.server.worker.call('snapshot'))
            raise PanelError('Not found.',404,'not_found')
        except PanelError as error: self.send_content(error.status,{'error':str(error),'code':error.code})
        except Exception:
            traceback.print_exc()
            self.send_content(500,{'error':'Internal panel error. Check the server log.','code':'internal_error'})

    def do_POST(self):
        body_consumed=False
        try:
            self.trusted(mutating=True)
            if self.headers.get('Content-Type','').split(';',1)[0]!='application/json':
                raise PanelError('Content-Type must be application/json.',415,'invalid_content_type')
            try: length=int(self.headers.get('Content-Length','0'))
            except ValueError: raise PanelError('Invalid body length.')
            if not 0<length<=16384: raise PanelError('Request body must be 1–16,384 bytes.',413,'body_too_large')
            try:
                raw=self.rfile.read(length)
                body_consumed=True
                body=json.loads(raw)
            except (ValueError,UnicodeDecodeError): raise PanelError('Invalid JSON body.')
            if not isinstance(body,dict): raise PanelError('JSON body must be an object.')
            path=urlsplit(self.path).path
            routes={'/api/connect':('connect',(body.get('address'),body.get('display','auto'),body.get('known_address',True))),
                    '/api/disconnect':('disconnect',()),'/api/scan':('scan',()),
                    '/api/refresh':('refresh',()),'/api/display':('set_display',(body.get('mode'),)),
                    '/api/infer':('infer',(body.get('code'),)), '/api/cancel':('cancel',()),
                    '/api/history/clear':('clear_history',()),
                    '/api/reset':('reset_local_data',(body.get('clear_session',True),body.get('clear_devices',False),body.get('clear_preferences',False),body.get('clear_diagnostics',False))),
                    '/api/devices/save':('save_current_device',(body.get('alias'),)),
                    '/api/devices/forget':('forget_device',(body.get('id'),)),
                    '/api/devices/switch':('switch_device',(body.get('id'),))}
            if path not in routes: raise PanelError('Not found.',404,'not_found')
            name,args=routes[path]
            self.send_content(200,self.server.worker.call(name,*args))
        except PanelError as error:
            # A bounded drain avoids Windows resetting a rejected connection
            # before its JSON error reaches the caller. Never parse this body.
            if not body_consumed:
                try:
                    remaining=int(self.headers.get('Content-Length','0'))
                    if 0<remaining<=65536:
                        self.connection.settimeout(.25)
                        self.rfile.read(remaining)
                except (ValueError,OSError): pass
            self.send_content(error.status,{'error':str(error),'code':error.code})
        except Exception:
            traceback.print_exc()
            self.send_content(500,{'error':'Internal panel error. Check the server log.','code':'internal_error'})


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port',type=int,default=8765)
    parser.add_argument('--address',help='Optional known MAC to prefill the connection form')
    parser.add_argument('--model-header',type=Path,help='INT8 header matching the model installed on the device')
    parser.add_argument('--settings-file',type=Path,help='Private path for saved devices and local panel settings')
    parser.add_argument('--connect',action='store_true',help='Explicitly connect at startup; uses saved devices, then remembered address')
    parser.add_argument('--no-auto-connect',action='store_true',help='Start disconnected even when a saved thermometer is available')
    parser.add_argument('--open-browser',action='store_true',help='Open the local panel after its listening socket is ready')
    args=parser.parse_args()
    settings_file=args.settings_file or ROOT/'.private/panel-settings.json'
    worker=BLEWorker(args.address,settings_file,args.model_header)
    server=PanelHTTPServer(args.port,worker)
    print(f'ThermoReply panel: http://127.0.0.1:{server.server_address[1]}',flush=True)
    print('Local access only. Ctrl+C stops the server. Neural inference runs on the thermometer.',flush=True)
    if args.open_browser:
        import webbrowser
        webbrowser.open(f'http://127.0.0.1:{server.server_address[1]}')
    if args.connect or not args.no_auto_connect:
        saved=worker.service.registry.most_recently_connected()
        address=args.address or (saved.get('address') if saved else None)
        if not address and args.connect:
            address=worker.service.suggested_address
        if args.address is None and saved:
            def connect():
                try: worker.call('connect_most_recent_saved_device',False)
                except Exception as error: print('Startup connection:',str(error),flush=True)
            threading.Thread(target=connect,daemon=True).start()
        elif address:
            def connect_explicit():
                try: worker.call('connect',address,worker.service.preferred_display,True,None,False)
                except Exception as error: print('Startup connection:',str(error),flush=True)
            threading.Thread(target=connect_explicit,daemon=True).start()
    try: server.serve_forever(poll_interval=.25)
    except KeyboardInterrupt: pass
    finally:
        server.server_close()
        worker.close()


if __name__=='__main__': main()
