"""Serve only signed release metadata and content-addressed packages."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import ip_address, ip_network
from pathlib import Path
import re
import shutil

PUBLIC = Path(__file__).resolve().parent / "public"
NETWORK = ip_network("192.168.110.0/24")


class ReleaseServer(ThreadingHTTPServer):
    def verify_request(self, request, client_address):
        return ip_address(client_address[0]) in NETWORK


class Handler(BaseHTTPRequestHandler):
    timeout = 20

    def do_HEAD(self):
        self.serve(False)

    def do_GET(self):
        self.serve(True)

    def serve(self, body):
        if not re.fullmatch(r"/(latest\.json|[0-9a-f]{64}\.zip)", self.path):
            return self.send_error(404)
        path = PUBLIC / self.path[1:]
        if not path.is_file() or path.resolve().parent != PUBLIC:
            return self.send_error(404)
        with path.open("rb") as f:
            self.send_response(200)
            self.send_header("Content-Type", "application/json" if path.suffix == ".json" else "application/zip")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(path.stat().st_size))
            self.end_headers()
            if body:
                shutil.copyfileobj(f, self.wfile, 1024**2)


if __name__ == "__main__":
    with ReleaseServer(("192.168.110.57", 8797), Handler) as server:
        server.serve_forever()
