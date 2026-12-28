"""Breaks one thing, then records when the outside check fails and when each default alert fires."""
import concurrent.futures, json, os, subprocess, sys, threading, time, urllib.parse, urllib.request
S = os.environ["SCENARIO"]; OBSERVE = float(os.environ["OBSERVE"]) * 60; SETTLE = float(os.environ["SETTLE"]) * 60
def sh(c, check=True):
    r = subprocess.run(c, shell=True, capture_output=True, text=True, timeout=180)
    print("$", c, "\n ", (r.stdout + r.stderr).strip()[-600:], flush=True)
    if check and r.returncode: raise SystemExit("command failed")
    return r
def env(v): sh(f"kubectl set env -n shop deployment/shop {v}")
def etcd_full():
    open("/tmp/fill", "w").write("x" * 900_000)
    full = threading.Event(); when = []
    def add(i):
        if full.is_set(): return
        r = subprocess.run(f"kubectl create configmap fill-{i} -n default --from-file=/tmp/fill --request-timeout=30s", shell=True, capture_output=True, text=True)
        if "space exceeded" in r.stderr:
            when.append(time.time()); full.set(); print("etcd is full:", r.stderr.strip()[:200])
    with concurrent.futures.ThreadPoolExecutor(6) as pool: list(pool.map(add, range(400)))
    if not when: raise SystemExit("etcd never filled up")
    return min(when)
BREAK = {
    "nothing": lambda: None,
    "app-crash": lambda: env("CRASH=1"),
    "wrong-health-check": lambda: sh("""kubectl patch deployment shop -n shop --type=json -p '[{"op":"replace","path":"/spec/template/spec/containers/0/readinessProbe/httpGet/path","value":"/wrong"}]'"""),
    "app-errors": lambda: env("ERRORS=1"),
    "memory-leak": lambda: env("LEAK=1"),
    "cpu-limit": lambda: env("BURN=1"),
    "missing-image": lambda: sh("kubectl set image -n shop deployment/shop shop=python:this-tag-does-not-exist"),
    "node-down": lambda: sh("docker stop -t 1 kind-worker2"),
    "pod-network": lambda: sh("docker exec kind-worker2 iptables -I FORWARD -j DROP"),
    "dns-down": lambda: sh("kubectl scale -n kube-system deployment/coredns --replicas=0"),
    "api-server-down": lambda: sh("docker exec kind-control-plane mv /etc/kubernetes/manifests/kube-apiserver.yaml /root/"),
    "etcd-full": etcd_full,
}
def get(u):
    with urllib.request.urlopen(u, timeout=5) as r: return r.status, r.read()
def alerts():
    d = json.loads(get("http://localhost:30090/api/v1/alerts")[1])["data"]["alerts"]
    return {(a["labels"]["alertname"], a["labels"].get("severity", ""), a["labels"].get("namespace", ""), a["labels"].get("job", ""), a["state"]) for a in d}
def notified():
    return {a["labels"]["alertname"] for a in json.loads(get("http://localhost:30093/api/v2/alerts")[1])}
probe = []; stop = threading.Event()
def outside():
    while not stop.is_set():
        t = time.time()
        try: ok = get("http://localhost:30080/")[0] == 200
        except Exception: ok = False
        probe.append((t, ok)); stop.wait(max(0, 2 - (time.time() - t)))
for _ in range(60):
    try: alerts(); notified(); break
    except Exception: time.sleep(5)
else: raise SystemExit("Prometheus or Alertmanager can't be reached")
print("Waiting for the cluster to settle", flush=True); time.sleep(SETTLE)
before = alerts(); print("Already active before the break:", sorted(before), flush=True)
threading.Thread(target=outside, daemon=True).start(); time.sleep(30)
healthy = sum(o for _, o in probe) / len(probe)
if healthy < 0.95: raise SystemExit(f"The application wasn't healthy before the break ({healthy:.0%})")
BETTER = os.environ.get("BETTER") == "true"
if BETTER:
    # Make sure the added alerts have data to work with before anything is broken.
    for q in ('probe_success{job="shop-probe"} == 1', 'http_requests_total{namespace="shop",code="200"}', 'kube_deployment_status_replicas_available{namespace="kube-system",deployment="coredns"} > 0'):
        if not json.loads(get("http://localhost:30090/api/v1/query?query=" + urllib.parse.quote(q))[1])["data"]["result"]: raise SystemExit("No data for " + q)
start = time.time(); filled = BREAK[S](); t0 = filled if S == "etcd-full" else start
print("Broken at", time.strftime("%H:%M:%S", time.gmtime(t0)), flush=True)
pending, firing, sent, errors, shown = {}, {}, {}, 0, False
while time.time() - t0 < OBSERVE:
    try:
        now = time.time() - t0
        for n, sev, ns, job, st in alerts() - before:
            k = "|".join((n, sev, ns, job)); d = pending if st == "pending" else firing
            if k not in d: d[k] = round(now); print(f"{now:6.0f}s {st:8} {k}", flush=True)
        for n in notified():
            sent.setdefault(n, round(now))
    except Exception: errors += 1
    if not shown and time.time() - t0 > 120:
        shown = True; sh("kubectl get pods -A -o wide --request-timeout=10s", False); sh("kubectl get nodes --request-timeout=10s", False)
    time.sleep(5)
stop.set()
after = [(t - t0, ok) for t, ok in probe if t >= t0]
bad = [t for t, ok in after if not ok]
# Three failed checks in a row count as noticed, so one slow answer isn't counted.
noticed = next((after[i][0] for i in range(2, len(after)) if not any(ok for _, ok in after[i-2:i+1])), None)
res = dict(scenario=S, better_alerts=BETTER, run=os.environ.get("RUN", "1"), observed_minutes=OBSERVE / 60, baseline=sorted(map(list, before)), pending=pending, firing=firing,
    in_alertmanager=sent, outside_first_failure=bad and round(bad[0], 1) or None, outside_noticed=noticed and round(noticed, 1),
    outside_failed_share=round(len(bad) / max(1, len(after)), 3), monitoring_read_errors=errors)
json.dump(res, open("result.json", "w"), indent=1); print(json.dumps(res, indent=1))
