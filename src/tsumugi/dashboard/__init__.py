"""Local read-only dashboard; no external requests or write endpoints."""
import hmac
import json
import secrets
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs

from .. import paths
from ..service import ProjectIndex, ReadService, UnknownProposal

STATIC = Path(__file__).parent / 'static'
ASSETS = {'/': ('index.html','text/html; charset=utf-8'), '/app.js': ('app.js','text/javascript; charset=utf-8'), '/style.css': ('style.css','text/css; charset=utf-8')}


def create_server(repo, port=0, *, all_projects=False):
    if not 0 <= port <= 65535:
        raise ValueError('port must be between 0 and 65535')
    index = ProjectIndex() if all_projects else None
    if index is None:
        repo = Path(repo).resolve()
        root = paths.git_root(repo)
        if not repo.is_dir() or root is None or (root != repo and str(repo) not in paths.load_registry()):
            raise ValueError("dashboard requires a Git repository root or a registered Git subproject")
        single = ReadService(repo)
    token = secrets.token_urlsafe(32)

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(10)

        def log_message(self, *_):
            pass  # do not log paths or authorization tokens

        def respond(self, status, body, mime='application/json; charset=utf-8'):
            self.send_response(status)
            self.send_header('Content-Type', mime)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('X-Frame-Options', 'DENY')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.send_header('Cross-Origin-Resource-Policy', 'same-origin')
            self.send_header('Content-Security-Policy', "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
            self.end_headers()
            self.wfile.write(body)

        def json(self, status, value):
            self.respond(status, json.dumps(value, ensure_ascii=False).encode('utf-8'))

        def do_GET(self):
            host = f'127.0.0.1:{self.server.server_port}'
            if self.headers.get_all('Host') != [host] or self.headers.get('Origin') not in (None, 'http://'+host) or self.headers.get('Sec-Fetch-Site') == 'cross-site':
                return self.json(403, {'error':'invalid host or origin'})
            try:
                parsed = urlsplit(self.path)
            except ValueError:
                return self.json(400, {'error':'invalid request target'})
            if parsed.scheme or parsed.netloc:
                return self.json(400, {'error':'invalid request target'})
            if parsed.path in ASSETS and not parsed.query:
                filename, mime = ASSETS[parsed.path]
                return self.respond(200, (STATIC/filename).read_bytes(), mime)
            if not hmac.compare_digest(self.headers.get('Authorization','').encode(), ('Bearer '+token).encode()):
                return self.json(401, {'error':'dashboard token required'})
            try:
                if parsed.path == '/api/projects' and not parsed.query:
                    return self.json(200, index.overview() if index else {'single': True})
                args = parse_qs(parsed.query, max_num_fields=2, keep_blank_values=True)
                if index:
                    keys = args.pop('project', [])
                    if len(keys) != 1 or keys[0] not in index.roots:
                        return self.json(404, {'error': 'unknown project'})
                    service = index.service(keys[0])
                else:
                    service = single
                if parsed.path == '/api/dashboard' and not args:
                    data = service.dashboard()
                elif parsed.path == '/api/overview' and not args:
                    data = service.overview()
                elif parsed.path == '/api/proposals' and not args:
                    data = service.list()
                elif parsed.path == '/api/history' and not args:
                    data = service.history()
                elif parsed.path == '/api/proposal':
                    if set(args) != {'id'} or len(args['id']) != 1:
                        return self.json(400, {'error':'one proposal ID required'})
                    data = service.show(args['id'][0])
                else:
                    return self.json(404, {'error':'not found'})
                return self.json(200, data)
            except UnknownProposal:
                return self.json(404, {'error':'proposal no longer exists; refresh'})
            except (ValueError, OSError, RuntimeError):
                return self.json(409, {'error':'cannot read repository data; run tsumugi doctor and list in CLI'})
            except Exception:
                return self.json(500, {'error':'local data access failed; check CLI'})

        def do_POST(self):
            self.json(405, {'error':'read-only dashboard'})

        do_PUT = do_PATCH = do_DELETE = do_POST

    server = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    return server, token


def serve(repo, port=0, open_browser=True, *, all_projects=False):
    server, token = create_server(repo, port, all_projects=all_projects)
    url = f'http://127.0.0.1:{server.server_port}/#{token}'
    print('閲覧専用 dashboard（URLは共有しないでください）:', url, flush=True)
    print('終了: Ctrl+C', flush=True)
    try:
        if open_browser:
            webbrowser.open(url)
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0
