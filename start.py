"""Local video player. Run "python start.py" (--lan: same Wi-Fi, --online: anywhere)."""
import hashlib, hmac, json, secrets, os, re, shutil, socket, subprocess, sys, tempfile, threading, traceback, webbrowser
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import parse_qs, quote, unquote, urlsplit

APP = os.path.dirname(os.path.abspath(__file__))
ROOT = APP  # replaced by the folder you type

def find_ffmpeg():
    found = shutil.which('ffmpeg')
    if found:
        return found
    try:
        import imageio_ffmpeg  # pip install imageio-ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except (ImportError, RuntimeError):
        return None

FFMPEG = find_ffmpeg()
THUMBS = os.path.join(tempfile.gettempdir(), 'video-player-thumbs')
SLOTS = threading.Semaphore(2)  # at most 2 ffmpeg jobs at once
VIDEOS = set()
SESSION = secrets.token_urlsafe(16)  # login cookie, not the password
PASSWORD = ''  # set from the terminal at startup
MAX_BAD = 5                      # wrong keys before shutting down
LOGIN = '''<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light dark"><title>Enter key</title>
<style>body{font:18px system-ui;max-width:320px;margin:15vh auto;padding:16px}input,button{font:inherit;width:100%;box-sizing:border-box;padding:12px;margin-top:10px}</style>
<form method="post" action="/login"><label>Your access key
<input name="password" type="password" maxlength="64" required autofocus></label>
<button>Open player</button></form><p>%s</p>'''
ATTACK = re.compile(r'(^|/)(\.\.|\.env|\.git|wp-admin|wp-login\.php|phpmyadmin|cgi-bin)(/|$)|\x00', re.I)
bad = 0
LOCK = threading.Lock()
tunnel = None

def emergency_stop(reason):
    print(f'\n!!! SECURITY STOP: {reason}\nThe player and tunnel are now closed.', flush=True)
    if tunnel:
        tunnel.kill()
    os._exit(1)

def start_tunnel(port):
    global tunnel
    exe = shutil.which('cloudflared')
    if not exe:
        sys.exit('cloudflared not found. Install it, reopen the terminal and try again.')
    tunnel = subprocess.Popen([exe, 'tunnel', '--url', f'http://127.0.0.1:{port}'],
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors='replace')
    def watch():
        shown = False
        for line in tunnel.stdout:
            m = re.search(r'https://(?!api\.)[a-z0-9-]+\.trycloudflare\.com', line)
            if m and not shown:
                shown = True
                print(f'\nFrom anywhere (wait a few seconds): {m[0]}\n', flush=True)
            elif not shown and ' ERR ' in line:
                print(line.strip())
        print('Cloudflare tunnel closed.')
    threading.Thread(target=watch, daemon=True).start()
EXT = ('.mp4', '.m4v', '.webm', '.ogv', '.mov', '.mkv', '.ts', '.m2ts', '.mts', '.flv', '.3gp', '.avi', '.wmv',
       '.jpg', '.jpeg', '.png', '.gif', '.webp', '.bmp')
TYPES = {'.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.png': 'image/png', '.gif': 'image/gif',
         '.webp': 'image/webp', '.bmp': 'image/bmp', '.mp4': 'video/mp4', '.m4v': 'video/mp4', '.webm': 'video/webm', '.ogv': 'video/ogg',
         '.mov': 'video/quicktime', '.mkv': 'video/x-matroska', '.ts': 'video/mp2t', '.3gp': 'video/3gpp'}

def scan():
    found = []
    for folder, _, files in os.walk(ROOT):
        for f in files:
            real = os.path.realpath(os.path.join(folder, f))
            if f.lower().endswith(EXT) and real.startswith(os.path.join(os.path.realpath(ROOT), '')):
                found.append(os.path.relpath(os.path.join(folder, f), ROOT).replace(os.sep, '/'))
    return sorted(found, key=lambda p: [int(x) if x.isdigit() else x.lower() for x in re.split(r'(\d+)', p)])

def ask_folder():
    while True:
        text = input('Video folder path: ').strip().strip('&').strip().strip('"\'')
        if os.path.isdir(text):
            return os.path.abspath(text)
        print('Folder not found. Try again.')

def ask_key():
    print('Set an access key: 8 to 64 characters, with letters and numbers.')
    while True:
        key = input('New key: ').strip()
        missing = []
        if len(key) < 8:
            missing.append(f'at least 8 characters (you entered {len(key)})')
        if len(key) > 64:
            missing.append('at most 64 characters')
        if not any(c.isalpha() for c in key):
            missing.append('a letter')
        if not any(c.isdigit() for c in key):
            missing.append('a number')
        if not missing:
            return key
        print('The key needs ' + ', '.join(missing) + '.')

def thumbnail(full):
    if not FFMPEG:
        return None
    key = hashlib.sha1(f'{full}|{os.path.getmtime(full)}'.encode('utf-8', 'replace')).hexdigest()
    out = os.path.join(THUMBS, key + '.jpg')
    with SLOTS:
        for second in ('5', '0'):  # short videos have no frame at 5s
            if os.path.isfile(out):
                break
            try:
                subprocess.run([FFMPEG, '-y', '-loglevel', 'quiet', '-ss', second, '-i', full,
                                '-frames:v', '1', '-vf', 'scale=320:-2', out], timeout=30)
            except subprocess.TimeoutExpired:
                break
    if not os.path.isfile(out):
        return None
    with open(out, 'rb') as f:
        return f.read()

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send_bytes(self, data, kind):
        self.send_response(200)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def end_headers(self):
        self.send_header('X-Robots-Tag', 'noindex, nofollow')  # never list the player in search engines
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        super().end_headers()

    def block_method(self):
        emergency_stop(f'unexpected {self.command} request')

    do_PUT = do_DELETE = do_PATCH = block_method

    def sign_in(self):
        self.send_response(303)
        self.send_header('Set-Cookie', f'session={SESSION}; HttpOnly; SameSite=Lax; Path=/')
        self.send_header('Location', '/')
        self.send_header('Content-Length', '0')
        self.end_headers()

    def do_POST(self):
        global bad
        if urlsplit(self.path).path != '/login':
            return self.block_method()
        try:
            size = int(self.headers.get('Content-Length', 0))
        except ValueError:
            return self.block_method()
        if not 0 < size <= 1000:
            return self.block_method()
        typed = parse_qs(self.rfile.read(size).decode('ascii', 'replace')).get('password', [''])[0]
        with LOCK:
            if hmac.compare_digest(typed.encode('utf-8', 'replace'), PASSWORD.encode('utf-8', 'replace')):
                bad = 0
                return self.sign_in()
            bad += 1
            print(f'Wrong key ({bad}/{MAX_BAD})')
            if bad >= MAX_BAD:
                emergency_stop('too many wrong keys')
        self.send_bytes(LOGIN.replace('%s', 'Wrong key. Try again.').encode(), 'text/html; charset=utf-8')

    def allowed(self):
        url = urlsplit(self.path)
        path = unquote(url.path).replace('\\', '/')
        if ATTACK.search(path):
            emergency_stop(f'attack pattern requested: {path!r}')
        cookies = self.headers.get('Cookie', '').split('; ')
        if f'session={SESSION}' in cookies:
            return True
        if path == '/':
            self.send_bytes(LOGIN.replace('%s', '').encode(), 'text/html; charset=utf-8')
        else:
            self.send_error(403)
        return False

    def do_GET(self):
        try:
            if self.allowed():
                self.route()
        except ConnectionError:
            pass
        except Exception:
            report = traceback.format_exc()
            print(report)
            try:
                self.send_bytes(b'Server error. See the terminal.', 'text/plain')
            except OSError:
                pass

    def route(self):
        path = unquote(urlsplit(self.path).path).lstrip('/')
        if path in ('', 'index.html'):
            page = os.path.join(APP, 'index.html')
            if not os.path.isfile(page):
                msg = f'index.html is missing. Put it in this folder, then refresh: {APP}'
                print(msg)
                return self.send_bytes(msg.encode(), 'text/plain; charset=utf-8')
            with open(page, 'rb') as f:
                return self.send_bytes(f.read(), 'text/html; charset=utf-8')
        if path == 'videos.json':
            videos = scan()
            VIDEOS.clear()
            VIDEOS.update(videos)
            data = [{'name': v, 'url': '/' + quote(v)} for v in videos]
            return self.send_bytes(json.dumps(data).encode(), 'application/json')
        if path.startswith('thumb/') and path[6:] in VIDEOS:
            data = thumbnail(os.path.join(ROOT, path[6:]))
            return self.send_bytes(data, 'image/jpeg') if data else self.send_error(404)
        if path not in VIDEOS:  # only scanned videos are ever served
            return self.send_error(404)

        full = os.path.join(ROOT, path)
        size = os.path.getsize(full)
        start, end = 0, size - 1
        m = re.match(r'bytes=(\d*)-(\d*)$', self.headers.get('Range', ''))
        if m and any(m.groups()):
            if m[1]:
                start = int(m[1])
                end = min(int(m[2]), end) if m[2] else end
            else:
                start = max(size - int(m[2]), 0)
            if start > end:
                return self.send_error(416)
            self.send_response(206)
            self.send_header('Content-Range', f'bytes {start}-{end}/{size}')
        else:
            self.send_response(200)
        self.send_header('Content-Type', TYPES.get(os.path.splitext(path)[1].lower(), 'application/octet-stream'))
        self.send_header('Accept-Ranges', 'bytes')
        self.send_header('Content-Length', str(end - start + 1))
        self.end_headers()
        try:
            with open(full, 'rb') as f:
                f.seek(start)
                left = end - start + 1
                while left > 0:
                    chunk = f.read(min(262144, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
        except (ConnectionError, BrokenPipeError):
            pass  # browser stopped or seeked

if __name__ == '__main__':
    lan = '--lan' in sys.argv
    ROOT = ask_folder()
    PASSWORD = ask_key()
    os.makedirs(THUMBS, exist_ok=True)
    if not FFMPEG:
        print('For thumbnails of all formats, run: pip install imageio-ffmpeg')
    server = ThreadingHTTPServer(('0.0.0.0' if lan else '127.0.0.1', 0), Handler)
    port = server.server_address[1]
    print(f'Player v10 (Ctrl+C to stop)\nThis computer: http://127.0.0.1:{port}')
    if lan:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.connect(('10.255.255.255', 1))
                print(f'Same Wi-Fi: http://{sock.getsockname()[0]}:{port}')
        except OSError:
            print('No network found. Check ipconfig for your IP address.')
    if '--online' in sys.argv:
        start_tunnel(port)
    elif not lan:
        webbrowser.open(f'http://127.0.0.1:{port}')
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if tunnel:
            tunnel.kill()
