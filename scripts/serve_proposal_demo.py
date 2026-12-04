"""Run the saved-notebook demo locally using Python's standard library."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import subprocess
import sys
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8000)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error('--port must be between 1 and 65535')
    subprocess.run([sys.executable, str(ROOT / 'scripts/build_proposal_demo.py')], check=True)
    page = (ROOT / 'mockup/proposal-demo.html').read_bytes()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if urlsplit(self.path).path not in ('/', '/proposal-demo.html'):
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(page)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(page)

    try:
        server = ThreadingHTTPServer(('127.0.0.1', args.port), Handler)
    except OSError as exc:
        parser.exit(1, f'Cannot start localhost:{args.port}: {exc}\nTry --port 8001.\n')
    print(f'Notebook-data demo: http://localhost:{args.port}\n'
          'Saved outputs only; no SEC downloads or paid AI calls.\n'
          'Restart after updating the notebook export. Press Ctrl+C to stop.', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print('\nDemo stopped.')
    finally:
        server.server_close()


if __name__ == '__main__':
    main()
