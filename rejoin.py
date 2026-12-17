#!/data/data/com.termux/files/usr/bin/env python
# Roblox Rejoin Panel: multi-instance, auto grid, watchdog, TUI + web panel
# Jalankan: python rejoin.py   |  headless: python rejoin.py --daemon
import json, os, re, shlex, subprocess, sys, time, threading, secrets, socket
import urllib.request, urllib.parse, ipaddress
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DIR = os.path.expanduser("~/.rejoin"); os.makedirs(DIR, exist_ok=True)
CFG_FILE, LOG_FILE, STATS_FILE = DIR + "/config.json", DIR + "/rejoin.log", DIR + "/stats.json"
PKG_RE = re.compile(r"^[A-Za-z0-9_.]+$")
SECRET = ("password", "ngrok_token", "hub_key", "agent_key")
REMOTE_DENY = SECRET + ("tunnel", "tunnel_domain", "hub_url", "device", "port", "web")
DEFAULT = dict(prefix="com.roblox", mode="global", global_link="", links={}, delay=30,
               interval=15, cols=0, disabled=[], webhook="", port=8080, password="", web=True,
               smart=True, min_ram=600, boost_cpu=False,
               tunnel="off", ngrok_token="", tunnel_domain="", hub_url="", hub_key="", device="", agent_key="",
               keywords=["disconnected", "error code: 277", "connection lost"])

def su(cmd, t=25):
    try:
        return subprocess.run(["su", "-c", cmd], capture_output=True, text=True, timeout=t).stdout
    except Exception:
        return ""

def to_url(link):
    l = (link or "").strip()
    if not l or l.startswith("roblox://"): return l
    if l.isdigit(): return "roblox://placeId=" + l
    m = re.search(r"roblox\.com/(?:[a-z\-]+/)?games/(\d+)", l)
    if m:
        q = urllib.parse.parse_qs(urllib.parse.urlparse(l).query)
        code = (q.get("privateServerLinkCode") or [""])[0]
        return "roblox://placeId=" + m.group(1) + ("&linkCode=" + code if code else "")
    return l  # share link / link lain: diteruskan apa adanya

def layout(n, cols=0):
    if n <= 0: return 0, 0
    c = cols or (n if n <= 3 else -(-n // 2))   # 4->2x2, 6->3x2, 8->4x2 ...
    c = max(1, min(c, n))
    return c, -(-n // c)

def cells(n, W, H, cols=0):
    c, r = layout(n, cols)
    if not n: return []
    cw, ch = W // c, H // r
    return [((i % c) * cw, (i // c) * ch, (i % c + 1) * cw, (i // c + 1) * ch) for i in range(n)]

def screen():
    m = re.search(r"cur=(\d+)x(\d+)", su("dumpsys window displays"))
    if not m: m = re.search(r"(\d+)x(\d+)", (su("wm size").strip().splitlines() or [""])[-1])
    return (int(m.group(1)), int(m.group(2))) if m else (1080, 1920)

def ram():
    try:
        d = {l.split(":")[0]: int(l.split()[1]) for l in open("/proc/meminfo")}
        return dict(free=d["MemAvailable"] // 1024, total=d["MemTotal"] // 1024)
    except Exception:
        return dict(free=0, total=0)

def tobool(v):
    return v if isinstance(v, bool) else str(v).strip().lower() in ("1", "true", "on", "y", "ya", "yes")

class Engine:
    def __init__(s):
        s.cfg = dict(DEFAULT)
        try: s.cfg.update(json.load(open(CFG_FILE)))
        except Exception: pass
        s.on = False; s.pkgs = []; s.inst = {}; s.t0 = 0; s.lastlog = time.time()
        s.last_opt = 0; s.gov = ""; s.opening = False; s.lsig = None
        s.samples = deque(maxlen=1440); s.events = deque(maxlen=2000)
        try: s.samples.extend(json.load(open(STATS_FILE)))
        except Exception: pass
        s.logs = deque(maxlen=300); s.ev = threading.Event(); s.lock = threading.RLock()

    # ---------- util ----------
    def save(s): json.dump(s.cfg, open(CFG_FILE, "w"), indent=1)
    def delay(s): return max(30, int(s.cfg["delay"]))
    def sleep(s, sec): return s.ev.wait(sec)
    def log(s, m, lvl="info"):
        line = time.strftime("%H:%M:%S ") + {"warn": "⚠ ", "err": "✖ "}.get(lvl, "• ") + m
        s.logs.append(line)
        try: open(LOG_FILE, "a").write(line + "\n")
        except Exception: pass
    def hook(s, msg):
        u = s.cfg["webhook"]
        if not u.startswith("https://"): return
        def go():
            try:
                rq = urllib.request.Request(u, json.dumps({"content": msg[:1900]}).encode(),
                    {"Content-Type": "application/json", "User-Agent": "rejoin/1.0"})
                urllib.request.urlopen(rq, timeout=10)
            except Exception as e: s.log("webhook gagal: " + str(e)[:60], "warn")
        threading.Thread(target=go, daemon=True).start()

    def setcfg(s, d):
        c = s.cfg
        for k, v in d.items():
            if k in ("prefix", "global_link"): c[k] = str(v).strip()
            elif k == "webhook":
                v = str(v).strip(); c[k] = v if v.startswith("https://") or not v else c[k]
            elif k == "password" and len(str(v).strip()) >= 8: c[k] = str(v).strip(); SEC.tokens.clear()
            elif k == "mode" and v in ("global", "per"): c[k] = v
            elif k == "delay": c[k] = max(30, int(v))
            elif k == "interval": c[k] = max(5, int(v))
            elif k == "cols": c[k] = max(0, min(12, int(v)))
            elif k == "port": c[k] = max(1024, min(65535, int(v)))
            elif k in ("web", "smart", "boost_cpu"): c[k] = tobool(v)
            elif k == "min_ram": c[k] = max(100, min(8000, int(v)))
            elif k == "tunnel" and v in ("off", "cloudflared", "ngrok"): c[k] = v
            elif k in ("ngrok_token", "hub_key") and str(v).strip(): c[k] = str(v).strip()
            elif k == "tunnel_domain": c[k] = re.sub(r"[^A-Za-z0-9.\-]", "", str(v))
            elif k == "hub_url":
                v = str(v).strip().rstrip("/"); c[k] = v if (not v or v.startswith(("http://", "https://"))) else c[k]
            elif k == "device" and re.fullmatch(r"[\w\-. ]{1,24}", str(v).strip()): c[k] = str(v).strip()
            elif k == "links" and isinstance(v, dict):
                for p, l in v.items():
                    if PKG_RE.match(p): c["links"][p] = str(l).strip()
            elif k == "disabled" and isinstance(v, list):
                c["disabled"] = [p for p in v if PKG_RE.match(str(p))]
            elif k == "keywords" and isinstance(v, list): c[k] = [str(x) for x in v]
        s.save()
        if {"tunnel", "ngrok_token", "tunnel_domain"} & set(d): apply_tunnel()

    # ---------- package & link ----------
    def scan(s):
        pre = tuple(x.strip() for x in s.cfg["prefix"].split(",") if x.strip())
        out = su("pm list packages")
        s.pkgs = sorted(p for p in (l[8:].strip() for l in out.splitlines() if l.startswith("package:"))
                        if PKG_RE.match(p) and pre and p.startswith(pre))
        for p in s.pkgs:
            s.inst.setdefault(p, dict(status="idle", pid=None, rejoins=0, last=0))
        return s.pkgs
    def active(s): return [p for p in s.pkgs if p not in s.cfg["disabled"]]
    def link_for(s, p):
        if s.cfg["mode"] == "per": return s.cfg["links"].get(p) or s.cfg["global_link"]
        return s.cfg["global_link"]
    def pid(s, p):
        r = su("pidof " + p).split()
        return r[0] if r else None

    # ---------- aksi ----------
    def launch(s, p):
        i = s.inst.setdefault(p, dict(status="idle", pid=None, rejoins=0, last=0))
        url = to_url(s.link_for(p))
        su("am force-stop " + p); time.sleep(2)
        if url: cmd = f"am start -a android.intent.action.VIEW -d {shlex.quote(url)} -p {p} --windowingMode 5"
        else: cmd = f"am start -a android.intent.action.MAIN -c android.intent.category.LAUNCHER -p {p} --windowingMode 5"
        su(cmd); i["last"] = time.time(); i["status"] = "launching"
        s.log(f"launch {p}" + (f" → {url}" if url else " (tanpa link)"))

    def grid(s, force=True):
        ps = s.active()
        if not ps: return 0
        W, H = screen(); cur = {}
        sig = (tuple(ps), W, H, s.cfg["cols"])
        if sig != s.lsig: force = True; s.lsig = sig   # jumlah/ukuran layar berubah → split ulang
        for ln in su("am stack list").splitlines():
            m = re.search(r"taskId=(\d+): ([\w.]+)/", ln)
            if m:
                b = re.search(r"bounds=\[(\d+),(\d+)\]\[(\d+),(\d+)\]", ln)
                cur[m.group(2)] = (m.group(1), tuple(map(int, b.groups())) if b else None)
        done = 0
        for p, c in zip(ps, cells(len(ps), W, H, s.cfg["cols"])):
            if p not in cur: continue
            tid, b = cur[p]; i = s.inst.setdefault(p, dict(status="idle", pid=None, rejoins=0, last=0))
            drift = b is None or any(abs(x - y) > 24 for x, y in zip(b, c))
            if force or (drift and time.time() - i.get("rz", 0) > 60):
                su(f"am task resize {tid} {c[0]} {c[1]} {c[2]} {c[3]}"); i["rz"] = time.time(); done += 1
        if force:
            cc, rr = layout(len(ps), s.cfg["cols"])
            s.log(f"grid {cc}x{rr} ({done}/{len(ps)} jendela, layar {W}x{H})")
        return done

    def antikill(s, ps):
        try: subprocess.run(["termux-wake-lock"], capture_output=True, timeout=5)
        except Exception: pass
        for p in ps: su("dumpsys deviceidle whitelist +" + p)
        su("settings put global stay_on_while_plugged_in 3")
        s.log("anti-kill aktif (wake-lock + whitelist baterai)")

    # ---------- smart management ----------
    def cpu_gov(s, mode):
        su(f"for f in /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor; do echo {shlex.quote(mode)} > $f; done")

    def optimize(s):
        s.last_opt = time.time(); before = ram()["free"]
        su("am kill-all; sync; echo 3 > /proc/sys/vm/drop_caches")
        time.sleep(1); s.log(f"optimize RAM: {before} → {ram()['free']} MB bebas")

    def tune(s, pids):
        pids = [x for x in pids if x and str(x).isdigit()]
        if pids: su(";".join(f"echo -500 > /proc/{x}/oom_score_adj; renice -n -3 -p {x}" for x in pids))

    def smart_start(s):
        if ram()["free"]: s.optimize()
        if s.cfg["boost_cpu"]:
            s.gov = su("cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor").strip()
            if s.gov: s.cpu_gov("performance"); s.log(f"CPU governor: {s.gov} → performance", "warn")

    def smart_tick(s, ps):
        r = ram()["free"]
        if 0 < r < s.cfg["min_ram"] and time.time() - s.last_opt > 60: s.optimize()
        new = []
        for p in ps:
            i = s.inst[p]
            if i["pid"] and i.get("tuned") != i["pid"]: new.append(i["pid"])
            i["tuned"] = i["pid"]
        s.tune(new)
        fixed = s.grid(False)
        if fixed: s.log(f"smart: {fixed} jendela dirapikan ulang")

    def open_tabs(s, pkgs):
        ps = [p for p in dict.fromkeys(pkgs) if p in s.pkgs]
        if not ps: s.log("tidak ada package valid untuk dibuka", "warn"); return
        if s.opening: s.log("masih membuka tab sebelumnya", "warn"); return
        def go():
            s.opening = True
            try:
                for n, p in enumerate(ps):
                    su(f"am start -a android.intent.action.MAIN -c android.intent.category.LAUNCHER -p {p} --windowingMode 5")
                    i = s.inst.setdefault(p, dict(status="idle", pid=None, rejoins=0, last=0)); i["last"] = time.time()
                    s.log(f"buka tab {p} (tanpa join)" + ("" if p in s.active() else " — nonaktif, tidak ikut grid"))
                    time.sleep(4); s.grid()
                    if n < len(ps) - 1: time.sleep(max(0, s.delay() - 4))
            finally: s.opening = False
        threading.Thread(target=go, daemon=True).start()

    def disc(s, pidmap):
        kws = [k.lower() for k in s.cfg["keywords"] if k]; hits = set(); newest = s.lastlog
        if not kws: return hits
        for ln in su("logcat -d -v epoch -t 600").splitlines():
            f = ln.split(None, 3)
            if len(f) < 4: continue
            try: ts = float(f[0])
            except ValueError: continue
            if ts <= s.lastlog: continue
            newest = max(newest, ts)
            if f[1] in pidmap and any(k in ln.lower() for k in kws): hits.add(pidmap[f[1]])
        s.lastlog = newest
        return hits

    def check(s):
        ps = s.active(); pidmap = {}; bad = {}
        for p in ps:
            i = s.inst[p]; i["pid"] = s.pid(p)
            if i["pid"]: pidmap[i["pid"]] = p
            else: bad[p] = "mati/crash"
        for p in s.disc(pidmap): bad.setdefault(p, "disconnect")
        for p, why in bad.items():
            if s.ev.is_set(): return
            i = s.inst[p]
            if time.time() - i["last"] < s.delay(): continue
            s.log(f"{p}: {why} → rejoin", "warn"); s.hook(f"⚠️ `{p}` {why}, rejoin otomatis")
            s.launch(p); i["rejoins"] += 1; s.events.append((time.time(), p, why))
            if s.sleep(s.delay()): return
            s.grid()
        for p in ps:
            if p not in bad:
                i = s.inst[p]; i["pid"] = s.pid(p)
                i["status"] = "running" if i["pid"] else "down"
        if s.cfg["smart"]: s.smart_tick(ps)

    def _loop(s):
        s.on = True; s.ev.clear(); s.t0 = time.time(); s.lastlog = time.time()
        s.scan(); ps = s.active()
        if not ps:
            s.log("tidak ada package dengan prefix '%s'" % s.cfg["prefix"], "err"); s.on = False; return
        s.antikill(ps); s.log(f"start {len(ps)} instance, delay {s.delay()}s")
        s.hook(f"▶️ Rejoin start: {len(ps)} instance")
        if s.cfg["smart"]: s.smart_start()
        for p in ps:
            if s.ev.is_set(): break
            if s.cfg["smart"] and 0 < ram()["free"] < s.cfg["min_ram"]: s.optimize()
            s.launch(p)
            if s.sleep(s.delay()): break
            s.grid()
        while not s.ev.is_set():
            s.check()
            if s.sleep(max(5, int(s.cfg["interval"]))): break
        if s.gov: s.cpu_gov(s.gov); s.log(f"CPU governor dikembalikan: {s.gov}"); s.gov = ""
        s.on = False; s.log("watchdog berhenti"); s.hook("⏹️ Rejoin berhenti")

    def start(s):
        if s.on: return
        s.on = True; threading.Thread(target=s._loop, daemon=True).start()
    def stop(s): s.ev.set()
    def killall(s):
        for p in s.pkgs: su("am force-stop " + p)
        s.log("semua instance di-force-stop", "warn")

    def act(s, a, p=None, pkgs=None):
        if a == "open": s.open_tabs(pkgs or ([p] if p else s.active()))
        elif a == "start": s.start()
        elif a == "stop": s.stop()
        elif a == "grid": threading.Thread(target=s.grid, daemon=True).start()
        elif a == "rescan": s.scan()
        elif a == "kill": s.killall()
        elif a == "restart" and p in s.pkgs:
            def go():
                s.launch(p); s.inst[p]["rejoins"] += 1; s.events.append((time.time(), p, "manual")); time.sleep(s.delay()); s.grid()
            threading.Thread(target=go, daemon=True).start()

    # ---------- statistik ----------
    def sample(s):
        up = {p: 1 if s.inst.get(p, {}).get("pid") else 0 for p in s.active()} if s.on else {}
        s.samples.append(dict(t=int(time.time()), ram=ram()["free"], run=sum(up.values()), n=len(up), up=up))
    def save_stats(s):
        try: json.dump(list(s.samples), open(STATS_FILE, "w"))
        except Exception: pass
    def stats_pack(s, rng=21600, pts=120):
        now = time.time(); sm = [x for x in s.samples if now - x["t"] <= rng]
        sm2 = sm[::max(1, len(sm) // pts)]
        ev = [e for e in s.events if now - e[0] <= rng]; nb = 12; buckets = [0] * nb
        for t, p, w in ev: buckets[min(nb - 1, int((t - (now - rng)) / (rng / nb)))] += 1
        acc = {}
        for x in sm:
            for p, v in x["up"].items(): a = acc.setdefault(p, [0, 0]); a[0] += v; a[1] += 1
        return dict(rng=rng, t=[x["t"] for x in sm2], ram=[x["ram"] for x in sm2], run=[x["run"] for x in sm2],
                    rejoin=buckets, total=len(ev), upt={p: round(100 * a[0] / a[1]) for p, a in acc.items()},
                    evs=[dict(t=int(t), pkg=p, why=w) for t, p, w in ev[-15:]][::-1])

    def state(s):
        act, dis = s.active(), s.cfg["disabled"]; c, r = layout(len(act), s.cfg["cols"]); ins = []
        for p in s.pkgs:
            i = s.inst.get(p, {})
            ins.append(dict(pkg=p, enabled=p not in dis, status=i.get("status", "idle") if p in act else "disabled",
                pid=i.get("pid"), rejoins=i.get("rejoins", 0),
                up=(time.time() - i["last"]) if i.get("last") and i.get("pid") else 0,
                link=s.cfg["links"].get(p, ""), slot=act.index(p) + 1 if p in act else 0))
        cfg = {k: v for k, v in s.cfg.items() if k not in SECRET}
        return dict(on=s.on, up=(time.time() - s.t0) if s.on else 0, instances=ins, ram=ram(),
                    grid=dict(cols=c, rows=r, n=len(act)), cfg=cfg, logs=list(s.logs)[-80:],
                    tunnel=dict(kind=s.cfg["tunnel"], url=T.url, err=T.err),
                    agent=dict(on=bool(s.cfg["hub_url"] and s.cfg["hub_key"]), ok=AG["ok"]))

E = Engine()
AG = {"ok": False}

def devname():
    return E.cfg["device"] or re.sub(r"[^\w\-. ]", "", socket.gethostname())[:24] or "hp"

class Sec:
    """Sesi token, batas percobaan login, blokir IP, dan log akses."""
    def __init__(s):
        s.tokens = {}; s.fails = {}; s.bans = {}; s.strikes = {}; s.log = deque(maxlen=200)
    def note(s, ip, ev): s.log.append(dict(t=int(time.time()), ip=ip, ev=ev))
    def banned(s, ip): return s.bans.get(ip, 0) > time.time()
    def fail(s, ip, what):
        now = time.time(); f = [x for x in s.fails.get(ip, []) if now - x < 600] + [now]; s.fails[ip] = f
        s.note(ip, what + " gagal")
        if len(f) >= 5:
            n = s.strikes[ip] = s.strikes.get(ip, 0) + 1; dur = min(900 * 2 ** (n - 1), 86400)
            s.bans[ip] = now + dur; s.fails[ip] = []; s.note(ip, f"DIBLOKIR {dur // 60} menit")
    def login(s, ip, pw):
        if s.banned(ip): return None
        if secrets.compare_digest(pw.encode(), E.cfg["password"].encode()):
            tk = secrets.token_urlsafe(24); s.tokens[tk] = time.time() + 12 * 3600
            s.note(ip, "login berhasil"); s.fails.pop(ip, None); return tk
        time.sleep(0.6); s.fail(ip, "login"); return None
    def agent_ok(s, ip, key):
        if s.banned(ip): return False
        if key and secrets.compare_digest(key.encode(), E.cfg["agent_key"].encode()): return True
        time.sleep(0.6); s.fail(ip, "agent"); return False
    def valid(s, tk):
        exp = s.tokens.get(tk)
        if exp and exp > time.time(): return True
        s.tokens.pop(tk, None); return False
    def unban(s, ip):
        s.bans.pop(ip, None); s.fails.pop(ip, None); s.strikes.pop(ip, None); s.note(ip, "dibuka manual")
    def view(s):
        now = time.time(); s.tokens = {k: v for k, v in s.tokens.items() if v > now}
        return dict(log=list(s.log)[-40:][::-1], bans=[dict(ip=i, until=int(t)) for i, t in s.bans.items() if t > now])

SEC = Sec()

class Hub:
    """Menampung laporan dari HP agent dan antrean perintah untuk mereka."""
    def __init__(s): s.dev = {}
    def report(s, name, state, stats):
        if name not in s.dev and len(s.dev) >= 50: return []
        d = s.dev.setdefault(name, dict(state=None, stats=None, cmds=[], seen=0))
        if isinstance(state, dict): d["state"] = state
        if isinstance(stats, dict): d["stats"] = stats
        d["seen"] = time.time(); c, d["cmds"] = d["cmds"], []; return c
    def queue(s, name, cmd):
        if name not in s.dev: raise ValueError("device tidak dikenal")
        s.dev[name]["cmds"] = (s.dev[name]["cmds"] + [cmd])[-50:]
    def listing(s):
        now = time.time(); out = []
        for n, d in s.dev.items():
            st = d["state"] or {}; ins = st.get("instances", [])
            out.append(dict(name=n, online=now - d["seen"] < 15, running=sum(1 for i in ins if i["status"] == "running"),
                            total=sum(1 for i in ins if i["enabled"]), rejoins=sum(i["rejoins"] for i in ins),
                            ram=(st.get("ram") or {}).get("free", 0)))
        return out

HUB = Hub()

class Tunnel:
    def __init__(s): s.p = None; s.url = ""; s.err = ""
    def stop(s):
        p, s.p = s.p, None
        if p:
            try: p.terminate()
            except Exception: pass
        s.url = ""; s.err = ""
    def start(s, kind, port):
        s.stop()
        try:
            if kind == "cloudflared":
                cmd = ["cloudflared", "tunnel", "--url", f"http://127.0.0.1:{port}", "--no-autoupdate"]
                rx = r"https://(?!api\.)[\w\-]+\.trycloudflare\.com"
            else:
                if E.cfg["ngrok_token"]:
                    subprocess.run(["ngrok", "config", "add-authtoken", E.cfg["ngrok_token"]], capture_output=True, timeout=20)
                cmd = ["ngrok", "http", str(port), "--log=stdout"] + (["--domain=" + E.cfg["tunnel_domain"]] if E.cfg["tunnel_domain"] else [])
                rx = r"url=(https://\S+)"
            s.p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        except FileNotFoundError:
            s.err = "cloudflared belum terpasang: pkg install cloudflared" if kind == "cloudflared" else "ngrok belum terpasang"; return
        except Exception as e:
            s.err = str(e)[:80]; return
        pr = s.p
        def rd():
            for ln in pr.stdout:
                m = re.search(rx, ln)
                if m and pr is s.p: s.url = m.group(1) if m.groups() else m.group(0); E.log("tunnel online: " + s.url)
            if pr is s.p:
                s.url = ""; s.err = "tunnel putus, menyambung ulang…"; time.sleep(10)
                if pr is s.p and E.cfg["tunnel"] == kind: s.start(kind, port)
        threading.Thread(target=rd, daemon=True).start()

T = Tunnel()

def apply_tunnel():
    k = E.cfg["tunnel"]
    if k == "off": T.stop()
    else: T.start(k, int(E.cfg["port"]))

def apply_cmd(c):
    if c.get("t") == "action": E.act(c.get("a"), c.get("pkg"), c.get("pkgs"))
    elif c.get("t") == "config" and isinstance(c.get("d"), dict):
        E.setcfg({k: v for k, v in c["d"].items() if k not in REMOTE_DENY})

def agent_loop():
    n = 0
    while True:
        hub, key = E.cfg["hub_url"], E.cfg["hub_key"]
        if not (hub and key): AG["ok"] = False; time.sleep(5); continue
        try:
            n += 1; body = {"name": devname(), "state": E.state()}
            if n % 10 == 1: body["stats"] = E.stats_pack(86400, 240)
            rq = urllib.request.Request(hub + "/api/agent/report", json.dumps(body).encode(),
                 {"Content-Type": "application/json", "X-Agent-Key": key, "User-Agent": "rejoin-agent/1.0"})
            for c in json.loads(urllib.request.urlopen(rq, timeout=10).read()).get("cmds", []): apply_cmd(c)
            AG["ok"] = True
        except Exception: AG["ok"] = False
        time.sleep(3)

def sampler():
    n = 0
    while True:
        E.sample(); n += 1
        if n % 5 == 0: E.save_stats()
        time.sleep(60)

# ===================== WEB =====================
HTML = r"""<!doctype html><html lang="id"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Rejoin Panel</title>
<style>
:root{--bg:#0b0d14;--cd:#141826;--ln:#252c42;--tx:#e8ecf8;--mu:#8791ab;--a:#7c5cff;--b:#22d3ee;--ok:#34d399;--wa:#fbbf24;--er:#f87171}
*{box-sizing:border-box}body{margin:0;color:var(--tx);font:14px/1.5 system-ui,-apple-system,sans-serif;background:radial-gradient(900px 480px at 8% -10%,#1d1546,transparent),radial-gradient(700px 400px at 100% 0,#0b2a3a,transparent),var(--bg);min-height:100vh}
.w{max-width:1100px;margin:auto;padding:16px}.top{display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:14px}
.logo{font-weight:800;font-size:22px;background:linear-gradient(90deg,var(--a),var(--b));-webkit-background-clip:text;background-clip:text;color:transparent;margin-right:auto}
.pill{padding:4px 12px;border-radius:99px;font-size:12px;font-weight:700;border:1px solid var(--ln);background:var(--cd)}.pill.on{color:var(--ok);border-color:#1f6f55}.pill.off{color:var(--er);border-color:#7a2f2f}
button{border:0;border-radius:10px;padding:9px 14px;font:600 13px inherit;color:#fff;cursor:pointer;background:var(--ln)}button:active{transform:scale(.97)}
.p{background:linear-gradient(135deg,var(--a),var(--b))}.d{background:#7a2f2f}.sm{padding:6px 10px;font-size:12px}
.st{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:10px;margin-bottom:14px}
.c{background:linear-gradient(180deg,rgba(255,255,255,.04),transparent),var(--cd);border:1px solid var(--ln);border-radius:16px;padding:14px;backdrop-filter:blur(6px)}
.st .c b{display:block;font-size:22px}.mu{color:var(--mu);font-size:12px}h3{margin:0 0 10px;font-size:13px;letter-spacing:.08em;text-transform:uppercase;color:var(--mu)}
.ins{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:10px}.ic{border:1px solid var(--ln);border-radius:14px;padding:12px;background:#10142099}
.ih{display:flex;align-items:center;gap:8px;margin-bottom:4px}.ih b{font-size:13px;word-break:break-all}.dot{width:10px;height:10px;border-radius:50%;background:var(--mu);flex:none}
.running .dot{background:var(--ok);box-shadow:0 0 8px var(--ok)}.launching .dot,.rejoining .dot{background:var(--wa);animation:pl 1s infinite}.down .dot{background:var(--er)}.disabled{opacity:.45}
@keyframes pl{50%{opacity:.3}}.bd{margin-left:auto;font-size:11px;color:var(--mu)}
.lk,.f input,.f select{width:100%;margin:8px 0 4px;padding:9px 10px;border-radius:10px;border:1px solid var(--ln);background:#0b0e18;color:var(--tx);font:inherit}
.if{display:flex;justify-content:space-between;align-items:center;margin-top:6px}.if label{font-size:12px;color:var(--mu)}
.gp{display:grid;gap:6px;margin-top:10px}.gp div{border:1px dashed #3a4466;border-radius:8px;padding:10px 4px;text-align:center;font-size:11px;color:var(--mu);background:#0d1120}
.f{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:2px 12px}.f label{font-size:12px;color:var(--mu);margin-top:6px;display:block}
pre{margin:0;max-height:260px;overflow:auto;font:12px/1.5 ui-monospace,monospace;color:#b7c0d9;white-space:pre-wrap}.row{display:grid;grid-template-columns:1fr;gap:14px;margin-top:14px}
@media(min-width:800px){.row{grid-template-columns:2fr 1fr}}
#lg{position:fixed;inset:0;background:#0b0d14ee;backdrop-filter:blur(8px);display:none;align-items:center;justify-content:center;z-index:9;padding:16px}#lg .c{width:100%;max-width:340px;text-align:center}
.dv{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:14px}.chip{display:inline-flex;align-items:center;gap:6px;padding:7px 12px;border-radius:99px;background:var(--cd);border:1px solid var(--ln);color:var(--tx);font:600 12px inherit}.chip.sel{border-color:var(--a);box-shadow:0 0 0 1px var(--a) inset}.chip i{width:8px;height:8px;border-radius:50%;background:var(--er)}.chip i.ok{background:var(--ok)}.chip small{color:var(--mu)}
canvas{width:100%;height:120px;display:block}.g2{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:14px;margin-top:10px}
.bars{display:flex;align-items:flex-end;gap:4px;height:100px;padding-top:16px}.bars div{flex:1;background:linear-gradient(var(--a),var(--b));border-radius:4px 4px 0 0;position:relative;min-height:4px}.bars span{position:absolute;top:-16px;left:0;right:0;text-align:center;font-size:10px;color:var(--mu)}
.ub{display:grid;grid-template-columns:1fr 90px 40px;gap:8px;align-items:center;font-size:12px;margin:5px 0}.ub>div{height:8px;background:#0b0e18;border-radius:9px;overflow:hidden}.ub i{display:block;height:100%;background:linear-gradient(90deg,var(--ok),var(--b))}.ub span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.warn{background:#3a2a10;border:1px solid #7a5a1f;color:var(--wa);padding:8px 12px;border-radius:10px;margin-bottom:12px;display:none}.url{font:12px ui-monospace,monospace;word-break:break-all;color:var(--b)}
</style></head><body><div id="lg"><div class="c"><h3>Masuk</h3><input id="lgp" type="password" class="lk" placeholder="Password panel" onkeydown="event.key=='Enter'&&login()"><button class="p" style="width:100%;margin-top:8px" onclick="login()">Masuk</button><div class="mu" id="lgm" style="margin-top:8px"></div></div></div><div class="w">
<div class="top"><div class="logo">◢◤ Rejoin Panel</div><span class="pill off" id="pill">STOPPED</span>
<button class="p" id="tg" onclick="act(on?'stop':'start')">▶ Start</button><button onclick="act('grid')">⊞ Grid</button><button onclick="openSel()">⧉ Buka Tab</button><button onclick="act('rescan')">⟳ Scan</button><button class="d" onclick="confirm('Force-stop semua?')&&act('kill')">✖ Kill</button></div>
<div class="dv" id="dv"></div><div class="warn" id="stale">Device offline — menampilkan data terakhir.</div>
<div class="st"><div class="c"><span class="mu">Instance</span><b id="s1">0</b></div><div class="c"><span class="mu">Online</span><b id="s2">0</b></div><div class="c"><span class="mu">Rejoin</span><b id="s3">0</b></div><div class="c"><span class="mu">Uptime</span><b id="s4">-</b></div><div class="c"><span class="mu">RAM bebas</span><b id="s5">-</b></div></div>
<div class="c"><h3>Instance</h3><div class="ins" id="ins"></div><div class="gp" id="gp"></div></div>
<div class="row"><div class="c"><h3>Pengaturan</h3><div class="f">
<div><label>Prefix package (pisah koma)</label><input id="prefix"></div>
<div><label>Mode link</label><select id="mode"><option value="global">Global (1 server, banyak akun)</option><option value="per">Per akun (link beda-beda)</option></select></div>
<div style="grid-column:1/-1"><label>Link global (Place ID / link game / private server)</label><input id="global_link"></div>
<div><label>Delay join (detik, min 30)</label><input id="delay" type="number" min="30"></div><div><label>Interval cek (detik)</label><input id="interval" type="number" min="5"></div>
<div><label>Kolom grid (0 = auto)</label><input id="cols" type="number" min="0" max="12"></div><div><label>Port web (butuh restart)</label><input id="port" type="number"></div>
<div style="grid-column:1/-1"><label>Discord webhook</label><input id="webhook"></div>
<div><label>Smart management (auto grid + optimasi)</label><select id="smart"><option value="1">Aktif</option><option value="0">Mati</option></select></div><div><label>Optimasi RAM jika bebas &lt; (MB)</label><input id="min_ram" type="number"></div><div><label>Boost CPU (bisa panas)</label><select id="boost_cpu"><option value="0">Mati</option><option value="1">Aktif</option></select></div></div>
<button class="p" style="margin-top:12px" onclick="saveCfg()">Simpan</button></div>
<div class="c"><h3>Log</h3><pre id="log"></pre></div></div>
<div class="c" style="margin-top:14px"><div style="display:flex;align-items:center;gap:10px"><h3 style="margin:0;margin-right:auto">Statistik</h3><select id="rng" style="padding:6px 10px;border-radius:8px;border:1px solid var(--ln);background:#0b0e18;color:var(--tx)" onchange="RNG=+this.value;stats()"><option value="3600">1 jam</option><option value="21600" selected>6 jam</option><option value="86400">24 jam</option></select></div>
<div class="g2"><div><div class="mu">RAM bebas</div><canvas id="ch1"></canvas></div><div><div class="mu">Instance online</div><canvas id="ch2"></canvas></div></div>
<div class="g2"><div><div class="mu">Rejoin per periode (total <b id="tr">0</b>)</div><div class="bars" id="rj"></div></div><div><div class="mu">Uptime per instance</div><div id="up"></div></div></div>
<div class="mu" style="margin-top:10px">Riwayat rejoin terbaru</div><pre id="ev" style="max-height:140px"></pre></div>
<div class="c" id="acc" style="margin-top:14px"><h3>Akses online &amp; hub</h3><div class="f">
<div><label>Tunnel</label><select id="tunnel"><option value="off">Mati</option><option value="cloudflared">Cloudflare (gratis, tanpa akun)</option><option value="ngrok">ngrok</option></select></div>
<div><label>ngrok authtoken (kosong = tetap)</label><input id="ngrok_token" type="password"></div>
<div><label>ngrok domain statis (opsional)</label><input id="tunnel_domain"></div>
<div><label>Nama device ini</label><input id="device"></div>
<div><label>URL hub (jika HP ini jadi agent)</label><input id="hub_url" placeholder="https://xxxx.trycloudflare.com"></div>
<div><label>Kunci hub (kosong = tetap)</label><input id="hub_key" type="password"></div>
<div><label>Password baru (min 8, kosong = tetap)</label><input id="password" type="password"></div></div>
<button class="p" style="margin-top:12px" onclick="saveAcc()">Simpan</button>
<div style="margin-top:12px"><div class="mu">URL publik</div><div class="url" id="tu">-</div><div class="mu" style="margin-top:8px">Kunci agent (untuk HP lain yang konek ke panel ini)</div><div class="url" id="ak">-</div><div class="mu" id="ag" style="margin-top:6px"></div></div>
<h3 style="margin-top:16px">Keamanan</h3><div id="bn" style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:8px"></div><button class="sm" onclick="api('/api/logout-all',{}).then(sec)">Cabut sesi lain</button><pre id="sl" style="max-height:160px;margin-top:8px"></pre></div></div>
<script>
const $=s=>document.querySelector(s),esc=s=>String(s).replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
let TK="",on=false,sig="",init=false,last=null,DEV="",RNG=21600;try{TK=localStorage.getItem("tk")||""}catch(e){}
async function api(p,b){const r=await fetch(p,{method:b?"POST":"GET",headers:{"X-Token":TK,"Content-Type":"application/json"},body:b?JSON.stringify(b):undefined});
if(r.status==401){$("#lg").style.display="flex";return null}if(r.status==429){$("#lgm").textContent="IP diblokir sementara";$("#lg").style.display="flex";return null}return r.json()}
async function login(){const r=await fetch("/api/login",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({password:$("#lgp").value})});
const d=await r.json().catch(()=>({}));if(d.token){TK=d.token;try{localStorage.setItem("tk",TK)}catch(e){}$("#lg").style.display="none";$("#lgp").value="";$("#lgm").textContent="";poll();stats();sec()}
else $("#lgm").textContent=r.status==429?"Terlalu banyak percobaan. Coba lagi nanti.":"Password salah"}
const T=s=>{s=Math.floor(s);const h=Math.floor(s/3600),m=Math.floor(s%3600/60);return h?h+"j "+m+"m":m?m+"m "+s%60+"d":s+"d"};
const ST={running:"online",launching:"membuka…",rejoining:"rejoin…",down:"mati",disabled:"nonaktif",idle:"standby"};
const B=o=>{if(DEV)o.device=DEV;return o};
function act(a,p){api("/api/action",B({action:a,pkg:p})).then(poll)}
function saveCfg(){const o={};["prefix","mode","global_link","delay","interval","cols","port","webhook","smart","min_ram","boost_cpu"].forEach(k=>o[k]=$("#"+k).value);api("/api/config",B(o)).then(()=>{init=false;poll()})}
function saveAcc(){const o={};["tunnel","tunnel_domain","device","hub_url"].forEach(k=>o[k]=$("#"+k).value);["ngrok_token","hub_key","password"].forEach(k=>{if($("#"+k).value)o[k]=$("#"+k).value});
api("/api/config",o).then(()=>{["ngrok_token","hub_key","password"].forEach(k=>$("#"+k).value="");init=false;poll()})}
function openSel(){const p=[...document.querySelectorAll("[data-sel]:checked")].map(e=>e.dataset.sel);api("/api/action",B({action:"open",pkgs:p})).then(poll)}
function card(i){return `<div class="ic" id="c-${i.pkg}"><div class="ih"><span class="dot"></span><b>${i.pkg}</b><span class="bd" data-k="st"></span></div><div class="mu" data-k="meta"></div>
<input class="lk" data-pkg="${i.pkg}" placeholder="Link / Place ID / private server" value="${(i.link||"").replace(/"/g,"&quot;")}">
<div class="if"><label><input type="checkbox" data-en="${i.pkg}"> Aktif</label><label><input type="checkbox" data-sel="${i.pkg}"> Pilih</label></div><div class="if"><button class="sm" onclick="act('open','${i.pkg}')">⧉ Buka tab</button><button class="sm" onclick="act('restart','${i.pkg}')">↻ Rejoin</button></div></div>`}
$("#ins").addEventListener("change",e=>{const t=e.target;
if(t.dataset.pkg)api("/api/config",B({links:{[t.dataset.pkg]:t.value}}));
else if(t.dataset.en){const d=last.instances.filter(i=>i.pkg==t.dataset.en?!t.checked:!i.enabled).map(i=>i.pkg);api("/api/config",B({disabled:d})).then(poll)}});
$("#dv").addEventListener("click",e=>{const b=e.target.closest("[data-dev]");if(b){DEV=b.dataset.dev;sig="";init=false;poll();stats()}});
$("#bn").addEventListener("click",e=>{const b=e.target.closest("[data-un]");if(b)api("/api/unban",{ip:b.dataset.un}).then(sec)});
function renderDev(s){const L=[{name:"",label:s.me+" (ini)",online:1,run:""}].concat(s.devices.map(d=>({name:d.name,label:d.name,online:d.online,run:d.running+"/"+d.total})));
$("#dv").innerHTML=L.map(d=>`<button class="chip ${d.name==DEV?"sel":""}" data-dev="${esc(d.name)}"><i class="${d.online?"ok":""}"></i>${esc(d.label)}${d.run?` <small>${d.run}</small>`:""}</button>`).join("")}
function chart(id,ys,col,unit){const c=document.getElementById(id),x=c.getContext("2d"),w=c.width=c.clientWidth*2,h=c.height=c.clientHeight*2;x.clearRect(0,0,w,h);
if(ys.length<2){x.fillStyle="#8791ab";x.font="24px sans-serif";x.fillText("Menunggu data…",20,h/2);return}
const mx=Math.max(...ys,1),mn=Math.min(...ys,0),r=mx-mn||1,p=30;x.strokeStyle="#252c42";x.lineWidth=2;
for(let i=0;i<4;i++){const y=p+(h-2*p)*i/3;x.beginPath();x.moveTo(p,y);x.lineTo(w-p,y);x.stroke()}
const g=x.createLinearGradient(0,0,0,h);g.addColorStop(0,col+"66");g.addColorStop(1,col+"00");x.beginPath();
ys.forEach((v,i)=>{const X=p+(w-2*p)*i/(ys.length-1),Y=h-p-(h-2*p)*(v-mn)/r;i?x.lineTo(X,Y):x.moveTo(X,Y)});
x.strokeStyle=col;x.lineWidth=3;x.stroke();x.lineTo(w-p,h-p);x.lineTo(p,h-p);x.fillStyle=g;x.fill();
x.fillStyle="#8791ab";x.font="22px sans-serif";x.fillText(mx+unit,p+4,p+18);x.fillText(mn+unit,p+4,h-p-6)}
function render(s){last=s;on=s.on;const pl=$("#pill");pl.textContent=on?"RUNNING":"STOPPED";pl.className="pill "+(on?"on":"off");$("#tg").textContent=on?"■ Stop":"▶ Start";
renderDev(s);$("#stale").style.display=s.stale?"block":"none";$("#acc").style.display=DEV?"none":"";
const I=s.instances;$("#s1").textContent=I.filter(i=>i.enabled).length;$("#s2").textContent=I.filter(i=>i.status=="running").length;
$("#s3").textContent=I.reduce((a,i)=>a+i.rejoins,0);$("#s4").textContent=on?T(s.up):"-";$("#s5").textContent=s.ram.free+" MB";
const g=DEV+"|"+I.map(i=>i.pkg).join()+s.cfg.mode;if(g!=sig){sig=g;$("#ins").innerHTML=I.length?I.map(card).join(""):'<span class="mu">Tidak ada package dengan prefix ini. Cek prefix lalu Scan.</span>'}
for(const i of I){const c=document.getElementById("c-"+i.pkg);if(!c)continue;c.className="ic "+i.status;c.querySelector("[data-k=st]").textContent=ST[i.status]||i.status;
c.querySelector("[data-k=meta]").textContent=`Slot ${i.slot||"-"} · PID ${i.pid||"-"} · Rejoin ${i.rejoins} · ${i.pid?T(i.up):"-"}`;
c.querySelector("[data-en]").checked=i.enabled;const lk=c.querySelector(".lk");lk.style.display=s.cfg.mode=="per"?"":"none";if(document.activeElement!==lk)lk.value=i.link||""}
const gp=$("#gp"),G=s.grid;gp.style.gridTemplateColumns=`repeat(${G.cols||1},1fr)`;gp.innerHTML=I.filter(i=>i.slot).map(i=>`<div>${i.slot}<br>${esc(i.pkg.split(".").pop())}</div>`).join("");
if(!init){init=true;for(const k of ["prefix","mode","global_link","delay","interval","cols","port","webhook","smart","min_ram","boost_cpu"]){const v=s.cfg[k];$("#"+k).value=typeof v=="boolean"?(v?"1":"0"):v}
if(!DEV)for(const k of ["tunnel","tunnel_domain","device","hub_url"])$("#"+k).value=s.cfg[k]||""}
if(!DEV){const t=s.tunnel||{};$("#tu").textContent=t.url||t.err||(t.kind=="off"?"Tunnel mati":"Menyambung…");$("#ak").textContent=s.agent_key||"-";
$("#ag").textContent=s.agent&&s.agent.on?(s.agent.ok?"● Terhubung ke hub":"● Gagal terhubung ke hub"):""}
const L=$("#log"),nb=L.scrollTop+L.clientHeight>=L.scrollHeight-30;L.textContent=s.logs.join("\n");if(nb)L.scrollTop=L.scrollHeight}
async function poll(){try{const s=await api("/api/state?d="+encodeURIComponent(DEV));if(s&&s.instances)render(s)}catch(e){}}
async function stats(){try{const s=await api("/api/stats?r="+RNG+"&d="+encodeURIComponent(DEV));if(!s)return;
if(s.empty){chart("ch1",[],"#22d3ee","");chart("ch2",[],"#34d399","");$("#rj").innerHTML="";$("#up").innerHTML="";$("#ev").textContent="";return}
chart("ch1",s.ram,"#22d3ee"," MB");chart("ch2",s.run,"#34d399","");const m=Math.max(...s.rejoin,1);
$("#rj").innerHTML=s.rejoin.map(v=>`<div style="height:${Math.max(4,v/m*100)}%"><span>${v}</span></div>`).join("");$("#tr").textContent=s.total;
$("#up").innerHTML=Object.entries(s.upt).map(([p,v])=>`<div class="ub"><span>${esc(p)}</span><div><i style="width:${v}%"></i></div><b>${v}%</b></div>`).join("")||'<span class="mu">Belum ada data (watchdog harus jalan)</span>';
$("#ev").textContent=s.evs.map(e=>new Date(e.t*1000).toLocaleTimeString()+"  "+e.pkg+"  "+e.why).join("\n")||"Belum ada rejoin"}catch(e){}}
async function sec(){try{const s=await api("/api/sec");if(!s||!s.log)return;
$("#sl").textContent=s.log.map(e=>new Date(e.t*1000).toLocaleString()+"  "+e.ip+"  "+e.ev).join("\n")||"Belum ada aktivitas";
$("#bn").innerHTML=s.bans.map(b=>`<span class="chip">${esc(b.ip)} <button class="sm" data-un="${esc(b.ip)}">buka blokir</button></span>`).join("")||'<span class="mu">Tidak ada IP diblokir</span>'}catch(e){}}
poll();stats();sec();setInterval(poll,2000);setInterval(stats,20000);setInterval(sec,30000);
</script></body></html>"""

class H(BaseHTTPRequestHandler):
    def log_message(s, *a): pass
    def ipof(s):
        a = s.client_address[0]
        if a in ("127.0.0.1", "::1"):   # lewat tunnel: percaya header proxy
            h = s.headers.get("CF-Connecting-IP") or s.headers.get("X-Forwarded-For", "").split(",")[-1].strip()
            try: return str(ipaddress.ip_address(h))
            except ValueError: pass
        return a
    def send(s, code, body, ct="application/json"):
        b = body if isinstance(body, bytes) else body.encode()
        s.send_response(code); s.send_header("Content-Type", ct + "; charset=utf-8"); s.send_header("Content-Length", str(len(b)))
        s.send_header("Cache-Control", "no-store"); s.send_header("X-Frame-Options", "DENY"); s.send_header("X-Content-Type-Options", "nosniff")
        s.send_header("Content-Security-Policy", "default-src 'self' 'unsafe-inline'; img-src data:")
        s.end_headers(); s.wfile.write(b)
    def authed(s): return SEC.valid(s.headers.get("X-Token", ""))
    def body(s):
        n = int(s.headers.get("Content-Length", 0) or 0)
        if n > 1_000_000: raise ValueError("terlalu besar")
        return json.loads(s.rfile.read(n) or b"{}")
    def dev_of(s, d):
        d = (d or "").strip()
        return None if d in ("", devname()) else d
    def do_GET(s):
        ip = s.ipof()
        if SEC.banned(ip): return s.send(429, '{"error":"blocked"}')
        u = urllib.parse.urlparse(s.path); q = urllib.parse.parse_qs(u.query)
        if u.path in ("/", "/index.html"): return s.send(200, HTML, "text/html")
        if not s.authed(): return s.send(401, '{"error":"auth"}')
        d = s.dev_of((q.get("d") or [""])[0])
        if u.path == "/api/state":
            if d is None: st = E.state(); st["agent_key"] = E.cfg["agent_key"]
            else:
                x = HUB.dev.get(d)
                if not x or not x["state"]: return s.send(404, '{"error":"device"}')
                st = dict(x["state"]); st["stale"] = time.time() - x["seen"] > 15
            st["devices"] = HUB.listing(); st["me"] = devname()
            return s.send(200, json.dumps(st))
        if u.path == "/api/stats":
            try: r = int((q.get("r") or ["21600"])[0])
            except ValueError: r = 21600
            r = r if r in (3600, 21600, 86400) else 21600
            if d is None: return s.send(200, json.dumps(E.stats_pack(r)))
            x = HUB.dev.get(d)
            if not x or not x["stats"]: return s.send(200, '{"empty":true}')
            st = dict(x["stats"]); k = sum(1 for t in st["t"] if t < time.time() - r)
            for key in ("t", "ram", "run"): st[key] = st[key][k:]
            return s.send(200, json.dumps(st))
        if u.path == "/api/sec": return s.send(200, json.dumps(SEC.view()))
        s.send(404, "{}")
    def do_POST(s):
        ip = s.ipof()
        if SEC.banned(ip): return s.send(429, '{"error":"blocked"}')
        try:
            d = s.body()
            if s.path == "/api/login":
                tk = SEC.login(ip, str(d.get("password", "")))
                if tk: return s.send(200, json.dumps({"token": tk}))
                return s.send(429 if SEC.banned(ip) else 401, '{"error":"auth"}')
            if s.path == "/api/agent/report":
                if not SEC.agent_ok(ip, s.headers.get("X-Agent-Key", "")): return s.send(401, '{"error":"auth"}')
                name = str(d.get("name", ""))
                if not re.fullmatch(r"[\w\-. ]{1,24}", name) or name == devname(): return s.send(400, '{"error":"name"}')
                return s.send(200, json.dumps({"cmds": HUB.report(name, d.get("state"), d.get("stats"))}))
            if not s.authed(): return s.send(401, '{"error":"auth"}')
            dev = s.dev_of(d.get("device"))
            if s.path == "/api/config":
                if dev is None: E.setcfg({k: v for k, v in d.items() if k != "device"})
                else: HUB.queue(dev, dict(t="config", d={k: v for k, v in d.items() if k not in REMOTE_DENY and k != "device"}))
            elif s.path == "/api/action":
                if dev is None: E.act(d.get("action"), d.get("pkg"), d.get("pkgs"))
                else: HUB.queue(dev, dict(t="action", a=d.get("action"), pkg=d.get("pkg"), pkgs=d.get("pkgs")))
            elif s.path == "/api/unban": SEC.unban(str(d.get("ip", "")))
            elif s.path == "/api/logout-all":
                cur = s.headers.get("X-Token", ""); SEC.tokens = {k: v for k, v in SEC.tokens.items() if k == cur}
            else: return s.send(404, "{}")
            s.send(200, '{"ok":true}')
        except Exception as e:
            s.send(400, json.dumps({"error": str(e)[:100]}))

def ip():
    try:
        k = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); k.connect(("10.255.255.255", 1))
        r = k.getsockname()[0]; k.close(); return r
    except Exception: return "127.0.0.1"

def start_web():
    def go():
        host = "127.0.0.1" if E.cfg["tunnel"] != "off" else "0.0.0.0"   # tunnel aktif → tidak buka ke LAN
        try: ThreadingHTTPServer((host, int(E.cfg["port"])), H).serve_forever()
        except OSError as e: E.log(f"web gagal (port {E.cfg['port']}): {e}", "err")
    threading.Thread(target=go, daemon=True).start()

# ===================== TUI =====================
R, B, D = "\033[0m", "\033[1m", "\033[2m"
G, Y, RD, CY, MG = "\033[32m", "\033[33m", "\033[31m", "\033[36m", "\033[35m"
SC = {"running": (G, "● online"), "launching": (Y, "◌ membuka"), "rejoining": (Y, "◌ rejoin"),
      "down": (RD, "● mati"), "disabled": (D, "○ nonaktif"), "idle": (D, "○ standby")}

def clear(): print("\033[2J\033[H", end="")
def banner():
    st = f"{G}● RUNNING{R}" if E.on else f"{RD}● STOPPED{R}"
    print(f"{MG}╭{'─' * 46}╮{R}\n{MG}│{R} {B}{CY}◢◤ ROBLOX REJOIN{R}  {D}panel v1{R}   {st}{' ' * 9}{MG}│{R}\n{MG}╰{'─' * 46}╯{R}")
    c, r = layout(len(E.active()), E.cfg["cols"])
    print(f"{D}package: {len(E.pkgs)} ({len(E.active())} aktif) · grid {c}x{r} · mode {E.cfg['mode']} · delay {E.delay()}s{R}\n")

def table():
    s = E.state()
    for i in s["instances"]:
        col, txt = SC.get(i["status"], (D, i["status"]))
        lk = (E.link_for(i["pkg"]) or "-")[:28]
        print(f" {col}{txt:<11}{R} {B}{i['pkg']:<26}{R} {D}slot {i['slot'] or '-'} pid {i['pid'] or '-'} rejoin {i['rejoins']}{R}  {CY}{lk}{R}")
    if not s["instances"]: print(f" {Y}Tidak ada package dengan prefix '{E.cfg['prefix']}'{R}")

def live():
    try:
        while True:
            clear(); banner(); table()
            print(f"\n{D}RAM bebas {ram()['free']} MB · Ctrl+C untuk kembali{R}\n")
            for l in list(E.logs)[-8:]: print(" " + l)
            time.sleep(2)
    except KeyboardInterrupt: pass

def pick(items, title):
    for n, x in enumerate(items, 1): print(f"  {CY}{n}{R}) {x}")
    v = input(f"{title}: ").strip()
    return int(v) - 1 if v.isdigit() and 1 <= int(v) <= len(items) else None

FIELDS = [("prefix", "Prefix package (pisah koma)"), ("mode", "Mode link: global / per"), ("global_link", "Link global"),
          ("delay", "Delay join (detik, min 30)"), ("interval", "Interval cek (detik)"), ("cols", "Kolom grid (0=auto)"),
          ("webhook", "Discord webhook"), ("port", "Port web"), ("password", "Password web"),
          ("smart", "Smart management (on/off)"), ("min_ram", "Optimasi RAM jika bebas < (MB)"), ("boost_cpu", "Boost CPU (on/off)"),
          ("tunnel", "Tunnel (off/cloudflared/ngrok)"), ("ngrok_token", "Ngrok authtoken"), ("tunnel_domain", "Ngrok domain (opsional)"),
          ("hub_url", "URL hub (jika jadi agent)"), ("hub_key", "Kunci hub (agent_key hub)"), ("device", "Nama device ini")]

def settings():
    while True:
        clear(); banner(); print(f"{B}Pengaturan{R}")
        for n, (k, lab) in enumerate(FIELDS, 1):
            v = ("••••" if E.cfg[k] else "-") if k in SECRET else E.cfg[k]
            print(f"  {CY}{n}{R}) {lab:<30} {Y}{v}{R}")
        print(f"  {CY}L{R}) Link per akun        {CY}P{R}) Aktif/nonaktif package        {CY}0{R}) Kembali")
        c = input("\nPilih: ").strip().lower()
        if c == "0": return
        if c == "l":
            i = pick(E.pkgs, "Package"); 
            if i is not None: E.setcfg({"links": {E.pkgs[i]: input("Link/Place ID: ")}})
        elif c == "p":
            i = pick([f"[{'x' if p not in E.cfg['disabled'] else ' '}] {p}" for p in E.pkgs], "Toggle")
            if i is not None:
                p = E.pkgs[i]; d = E.cfg["disabled"]
                E.setcfg({"disabled": [x for x in d if x != p] if p in d else d + [p]})
        elif c.isdigit() and 1 <= int(c) <= len(FIELDS):
            k = FIELDS[int(c) - 1][0]
            try: E.setcfg({k: input("Nilai baru: ").strip()}); 
            except ValueError: input("Nilai tidak valid.")
            if k == "prefix": E.scan()

def multipick(n):
    v = input("Pilih (contoh: 1 3 | 2-4 | all): ").strip().lower()
    if v in ("all", "a"): return list(range(n))
    out = []
    for t in v.replace(",", " ").split():
        m = re.fullmatch(r"(\d+)-(\d+)", t)
        if m: out += range(int(m[1]) - 1, int(m[2]))
        elif t.isdigit(): out.append(int(t) - 1)
    return sorted({i for i in out if 0 <= i < n})

def open_menu():
    clear(); banner(); print(f"{B}Buka tab (tanpa join game){R}\n")
    for n, p in enumerate(E.pkgs, 1): print(f"  {CY}{n}{R}) {p}")
    sel = multipick(len(E.pkgs))
    if not sel: return
    E.open_tabs([E.pkgs[i] for i in sel])
    print(f"\n{D}Delay antar tab {E.delay()}s · Ctrl+C untuk kembali{R}"); time.sleep(1); live()

def ui():
    while True:
        clear(); banner(); table()
        print(f"\n  {CY}1{R}) {'Stop' if E.on else 'Start'} watchdog   {CY}2{R}) Live dashboard   {CY}3{R}) Pengaturan")
        print(f"  {CY}4{R}) Rapikan grid     {CY}5{R}) Scan package    {CY}6{R}) Restart 1 instance")
        print(f"  {CY}7{R}) Kill semua       {CY}8{R}) Info web panel  {CY}9{R}) Buka tab (tanpa join)")
        print(f"  {CY}0{R}) Keluar\n")
        c = input("Pilih: ").strip()
        if c == "1": E.stop() if E.on else E.start(); time.sleep(1)
        elif c == "2": live()
        elif c == "3": settings()
        elif c == "4": E.grid(); time.sleep(1)
        elif c == "5": E.scan()
        elif c == "6":
            i = pick(E.pkgs, "Package")
            if i is not None: E.act("restart", E.pkgs[i])
        elif c == "7": E.killall()
        elif c == "9": open_menu()
        elif c == "8":
            lan = "127.0.0.1" if E.cfg["tunnel"] != "off" else ip()
            print(f"\n  URL lokal   : {CY}http://{lan}:{E.cfg['port']}{R}")
            print(f"  URL publik  : {CY}{T.url or T.err or ('(tunnel mati)' if E.cfg['tunnel'] == 'off' else 'menyambung…')}{R}")
            print(f"  Password    : {Y}{E.cfg['password']}{R}")
            print(f"  Kunci agent : {Y}{E.cfg['agent_key']}{R}  {D}(untuk HP lain yang konek ke panel ini){R}")
            if E.cfg["hub_url"]: print(f"  Hub         : {E.cfg['hub_url']}  {G if AG['ok'] else RD}{'terhubung' if AG['ok'] else 'gagal'}{R}")
            input("\nEnter...")
        elif c == "0":
            if E.on: E.stop()
            return

def main():
    if not E.cfg["password"]: E.cfg["password"] = secrets.token_urlsafe(12)
    if not E.cfg["agent_key"]: E.cfg["agent_key"] = secrets.token_urlsafe(16)
    E.save(); E.scan()
    threading.Thread(target=sampler, daemon=True).start()
    threading.Thread(target=agent_loop, daemon=True).start()
    if E.cfg["web"]: start_web()
    if E.cfg["tunnel"] != "off": apply_tunnel()
    if "--daemon" in sys.argv:
        print(f"Web: http://127.0.0.1:{E.cfg['port']}  password: {E.cfg['password']}  agent_key: {E.cfg['agent_key']}")
        E.start()
        while True: time.sleep(3600)
    ui()

if __name__ == "__main__":
    try: main()
    except KeyboardInterrupt: print("\nbye")
    finally: E.save_stats(); T.stop()
