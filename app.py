"""Local demo web server. Run: python app.py --seed"""
import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs
import core

ROOT = Path(__file__).resolve().parent
DB = ROOT / 'bank.db'

class Handler(BaseHTTPRequestHandler):
    def reply(self, status, body, mime='application/json'):
        if mime == 'application/json':
            body = json.dumps(body).encode()
        self.send_response(status)
        self.send_header('Content-Type', mime + '; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Cache-Control','no-store')
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        url = urlparse(self.path)
        assets = {'/': ('index.html','text/html'), '/style.css': ('style.css','text/css'), '/app.js': ('app.js','application/javascript')}
        if url.path in assets:
            name,mime = assets[url.path]
            return self.reply(200,(ROOT/'static'/name).read_bytes(),mime)
        if url.path == '/api/analytics':
            return self.reply(200,core.analytics(DB))
        if url.path == '/api/records':
            status = parse_qs(url.query).get('status',['pending'])[0]
            if status not in ('all','pending','accepted','resolved'):
                return self.reply(400,{'error':'Invalid status'})
            return self.reply(200,core.records(DB,status))
        if url.path.startswith('/api/audit/'):
            try:
                return self.reply(200,core.audit_log(DB,int(url.path.split('/')[-1])))
            except ValueError:
                return self.reply(400,{'error':'Invalid ID'})
        self.reply(404,{'error':'Not found'})

    def do_POST(self):
        try:
            # Restrict browser-originated writes to the local app.
            origin = self.headers.get('Origin')
            if origin and origin != 'http://' + self.headers.get('Host',''):
                return self.reply(403,{'error':'Origin denied'})
            size = int(self.headers.get('Content-Length','0'))
            if size <= 0 or size > 5*1024*1024:
                return self.reply(413,{'error':'Invalid request size (max 5 MB)'})
            body = self.rfile.read(size)
            if self.path == '/api/ingest':
                if self.headers.get_content_type() != 'text/csv':
                    return self.reply(415,{'error':'Expected text/csv'})
                return self.reply(200,core.ingest(DB,self.headers.get('X-Filename','upload.csv'),body))
            if self.path.startswith('/api/resolve/'):
                if self.headers.get_content_type() != 'application/json':
                    return self.reply(415,{'error':'Expected application/json'})
                data = json.loads(body)
                if not isinstance(data,dict) or not isinstance(data.get('version'),int):
                    raise ValueError('Expected record data and version')
                return self.reply(200,core.resolve(DB,int(self.path.split('/')[-1]),data.get('data'),data['version']))
            self.reply(404,{'error':'Not found'})
        except (ValueError, KeyError, TypeError) as exc:
            self.reply(400,{'error':str(exc)})
        except LookupError as exc:
            self.reply(404,{'error':str(exc)})
        except RuntimeError as exc:
            self.reply(409,{'error':str(exc)})

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--seed',action='store_true',help='Load synthetic sample CSVs')
    parser.add_argument('--port',type=int,default=8000)
    args = parser.parse_args()
    core.initialize(DB)
    if args.seed:
        for path in sorted((ROOT/'sample_data').glob('*.csv')):
            print(path.name,core.ingest(DB,path.name,path.read_bytes()))
    print(f'Dashboard: http://127.0.0.1:{args.port}',flush=True)
    ThreadingHTTPServer(('127.0.0.1',args.port),Handler).serve_forever()
