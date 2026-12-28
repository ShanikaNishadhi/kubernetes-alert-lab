# The test application. Environment variables switch on one kind of failure.
import http.server, os, signal, socket, threading, time
# Stop at once when Kubernetes asks, so replacing the pods doesn't add 30 seconds to every test.
signal.signal(signal.SIGTERM, lambda *a: os._exit(0))
if os.getenv("CRASH"):
    time.sleep(3); raise SystemExit("broken setting")
if os.getenv("LEAK"):
    def leak():
        keep = []
        while True:
            keep.append(bytearray(b"x" * 1024 * 1024)); time.sleep(0.25)
    threading.Thread(target=leak, daemon=True).start()
if os.getenv("BURN"):
    def burn():
        while True: pass
    for _ in range(4): threading.Thread(target=burn, daemon=True).start()
COUNT = {}; LOCK = threading.Lock()
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        code = 200
        if self.path == "/metrics":
            with LOCK: body = "# TYPE http_requests_total counter\n" + "".join(f'http_requests_total{{code="{c}"}} {n}\n' for c, n in COUNT.items())
            self.send_response(200); self.send_header("Content-Type", "text/plain; version=0.0.4"); self.end_headers(); self.wfile.write(body.encode()); return
        if self.path not in ("/", "/healthz"): code = 404
        if self.path == "/":
            if os.getenv("ERRORS"): code = 500
            else:
                # Like most real applications, it looks up another service by name.
                try: socket.getaddrinfo("kubernetes.default.svc.cluster.local", 443)
                except OSError: code = 502
            with LOCK: COUNT[code] = COUNT.get(code, 0) + 1
        self.send_response(code); self.end_headers(); self.wfile.write(str(code).encode())
    def log_message(self, *a): pass
http.server.ThreadingHTTPServer(("", 8080), H).serve_forever()
