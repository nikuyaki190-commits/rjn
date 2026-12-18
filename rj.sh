#!/data/data/com.termux/files/usr/bin/bash
# rj - Roblox rejoin ringan (bash murni, tanpa Python). Pakai: rj | rj up | rj stop | rj update
PFX=${PREFIX:-/data/data/com.termux/files/usr}
D=${RJ_DIR:-$HOME/.rj}; mkdir -p "$D/www/cgi-bin"
CONF=$D/conf; LINKS=$D/links; DIS=$D/disabled; PK=$D/pkgs; LOG=$D/log; PIDF=$D/watch.pid; NAMES=$D/names
UPDATE_URL="https://raw.githubusercontent.com/nikuyaki190-commits/rjn/refs/heads/main/rj.sh"
touch "$LINKS" "$DIS" "$PK" "$LOG" "$NAMES"
SELF=$(readlink -f "$0" 2>/dev/null || echo "$0")
declare -A RZ
R=$'\e[0m'; B=$'\e[1m'; DM=$'\e[2m'; GR=$'\e[32m'; YL=$'\e[33m'; RD=$'\e[31m'; CY=$'\e[36m'; MG=$'\e[35m'

# ---------- konfigurasi ----------
PKGPRE=com.roblox MODE=global GLINK="" DELAY=30 INTERVAL=15 COLS=0 SMART=1 MINRAM=600 WEBHOOK="" PORT=8080 WEBPASS="" TUNNEL=0 DCDET=1 EMBEDINT=0
PENDWIN=25   # detik: masih dianggap "pending" setelah launch sebelum dihitung "online"
clamp() { local n=$1 min=$2 def=$3; [[ ${!n} =~ ^[0-9]+$ ]] || printf -v "$n" %s "$def"; [ "${!n}" -ge "$min" ] || printf -v "$n" %s "$min"; }
loadconf() {
  [ -f "$CONF" ] && . "$CONF"
  clamp DELAY 30 30; clamp INTERVAL 5 15; clamp COLS 0 0; clamp MINRAM 100 600; clamp PORT 1024 8080; clamp EMBEDINT 0 0
  [ "$MODE" = per ] || MODE=global; [ "$SMART" = 0 ] || SMART=1; [ "$TUNNEL" = 1 ] || TUNNEL=0; [ "$DCDET" = 0 ] || DCDET=1
}
save() { for k in PKGPRE MODE GLINK DELAY INTERVAL COLS SMART MINRAM WEBHOOK PORT WEBPASS TUNNEL DCDET EMBEDINT; do printf '%s=%q\n' "$k" "${!k}"; done > "$CONF"; chmod 600 "$CONF"; }
loadconf

# ---------- util ----------
su_() { su -c "$1" </dev/null 2>/dev/null; }   # stdin dipisah dari terminal supaya input menu tidak dicuri
now() { date +%s; }
cols() { tput cols 2>/dev/null || echo 50; }
log() { echo "$(date +%H:%M:%S) $*" >> "$LOG"; [ "$(wc -l < "$LOG")" -gt 400 ] && { tail -n 200 "$LOG" > "$LOG.t"; mv "$LOG.t" "$LOG"; }; return 0; }
notify() {
  [[ $WEBHOOK == https://* ]] || return 0
  local m=${1//[\"\\]/}; m=${m//$'\n'/ }
  ( curl -s -m 10 -H 'Content-Type: application/json' -d "{\"content\":\"$m\"}" "$WEBHOOK" </dev/null >/dev/null 2>&1 & )
}
free_mb() { awk '/MemAvailable/{print int($2/1024)}' /proc/meminfo; }
safe() { case $1 in *\'*|*\`*|*\$*|*\;*|*\"*|*\\*|*\ *|*$'\n'*) return 1;; esac; return 0; }
validpkg() { [[ $1 =~ ^[A-Za-z0-9_.]+$ ]] && grep -qxF "$1" "$PK"; }
jescml() { local s=$1; s=${s//\\/\\\\}; s=${s//\"/\\\"}; s=${s//$'\n'/\\n}; printf '%s' "$s"; }
name_of() { local n; n=$(grep -m1 "^$1|" "$NAMES" 2>/dev/null | cut -d'|' -f2-); echo "${n:-${1##*.}}"; }
safe_name() { case $1 in *'|'*|*$'\n'*) return 1;; esac; return 0; }   # nama bebas spasi, cuma pipa & baris baru dilarang (pemisah field)
set_name() { safe_name "$2" || return 1; grep -v "^$1|" "$NAMES" 2>/dev/null > "$NAMES.t"; [ -n "$2" ] && echo "$1|$2" >> "$NAMES.t"; mv "$NAMES.t" "$NAMES"; }
status_of() {   # pkg -> disabled | standby | pending | on | off
  local p=$1 pid last
  grep -qxF "$p" "$DIS" && { echo disabled; return; }
  running || { echo standby; return; }
  pid=$(cat "$D/pid_$p" 2>/dev/null || echo 0)
  if [ "$pid" -gt 0 ]; then
    last=$(cat "$D/last_$p" 2>/dev/null || echo 0)
    if [ $(( $(now) - last )) -lt "$PENDWIN" ]; then echo pending; else echo on; fi
  else echo off; fi
}
send_embed() {   # kirim kartu status "Rejoin Monitor" ke Discord webhook
  [[ $WEBHOOK == https://* ]] || return 0
  local p st nm total=0 on=0 off=0 pend=0 onlist="" offlist="" pendlist=""
  for p in $(active); do
    total=$((total+1)); st=$(status_of "$p"); nm=$(name_of "$p")
    case $st in
      on) on=$((on+1)); onlist+="${nm} • Online"$'\n';;
      pending) pend=$((pend+1)); pendlist+="${nm} • Pending"$'\n';;
      *) off=$((off+1)); offlist+="${nm} • Offline"$'\n';;
    esac
  done
  [ "$total" -gt 0 ] || return 0
  [ -n "$onlist" ] || onlist="(kosong)"; [ -n "$offlist" ] || offlist="(kosong)"
  local f body ts
  f="{\"name\":\"Total Akun\",\"value\":\"$total\",\"inline\":true},{\"name\":\"On (Run)\",\"value\":\"$on\",\"inline\":true},{\"name\":\"Off (Stop)\",\"value\":\"$off\",\"inline\":true},{\"name\":\"Pending\",\"value\":\"$pend\",\"inline\":true},{\"name\":\"Akun ON ($on)\",\"value\":\"$(jescml "${onlist:0:1000}")\"},{\"name\":\"Akun OFF ($off)\",\"value\":\"$(jescml "${offlist:0:1000}")\"}"
  [ "$pend" -gt 0 ] && f+=",{\"name\":\"Pending ($pend)\",\"value\":\"$(jescml "${pendlist:0:1000}")\"}"
  ts=$(date "+%d/%m/%Y %H:%M")
  body="{\"embeds\":[{\"title\":\"Rejoin Monitor\",\"description\":\"Status akun yang sedang run di rj.\",\"color\":9124150,\"fields\":[$f],\"footer\":{\"text\":\"rj rejoin \u2022 Update $ts\"}}]}"
  ( curl -s -m 10 -H 'Content-Type: application/json' -d "$body" "$WEBHOOK" </dev/null >/dev/null 2>&1 & )
}

# ---------- package & link ----------
rescan() {
  local re; re=$(echo "$PKGPRE" | tr -d ' ' | sed 's/\./\\./g; s/,/|/g')
  su_ "pm list packages" | tr -d '\r' | sed -n 's/^package://p' | grep -E "^($re)" | grep -E '^[A-Za-z0-9_.]+$' | sort > "$PK.t"
  mv "$PK.t" "$PK"
}
active() { grep -vxFf "$DIS" "$PK" 2>/dev/null; }
link_for() { local l=""; [ "$MODE" = per ] && l=$(grep -m1 "^$1|" "$LINKS" | cut -d'|' -f2-); echo "${l:-$GLINK}"; }
to_url() {
  local l=${1//[[:space:]]/} re1='roblox\.com/([a-z-]+/)?games/([0-9]+)' re2='privateServerLinkCode=([^&#]+)' id
  [ -z "$l" ] && return
  case $l in roblox://*) echo "$l"; return;; esac
  if [[ $l =~ ^[0-9]+$ ]]; then echo "roblox://placeId=$l"; return; fi
  if [[ $l =~ $re1 ]]; then
    id=${BASH_REMATCH[2]}
    if [[ $l =~ $re2 ]]; then echo "roblox://placeId=$id&linkCode=${BASH_REMATCH[1]}"; else echo "roblox://placeId=$id"; fi
    return
  fi
  echo "$l"
}
set_link() { safe "$2" || return 1; grep -v "^$1|" "$LINKS" > "$LINKS.t"; [ -n "$2" ] && echo "$1|$2" >> "$LINKS.t"; mv "$LINKS.t" "$LINKS"; }
toggle_pkg() { if grep -qxF "$1" "$DIS"; then grep -vxF "$1" "$DIS" > "$DIS.t"; mv "$DIS.t" "$DIS"; else echo "$1" >> "$DIS"; fi; }

# ---------- aksi ----------
launch() {
  local p=$1 url; url=$(to_url "$(link_for "$p")")
  safe "$url" || { log "link tidak valid, dilewati: $p"; url=""; }
  su_ "am force-stop $p"; sleep 2
  if [ -n "$url" ]; then su_ "am start -a android.intent.action.VIEW -d '$url' -p $p --windowingMode 5"
  else su_ "am start -a android.intent.action.MAIN -c android.intent.category.LAUNCHER -p $p --windowingMode 5"; fi
  now > "$D/last_$p"; log "launch $p${url:+ -> $url}"
}
bump() { echo $(( $(cat "$D/rj_$1" 2>/dev/null || echo 0) + 1 )) > "$D/rj_$1"; }
open_tabs() {
  local p n=0 t=$#
  for p in "$@"; do
    validpkg "$p" || continue; n=$((n+1))
    su_ "am start -a android.intent.action.MAIN -c android.intent.category.LAUNCHER -p $p --windowingMode 5"
    now > "$D/last_$p"; log "buka tab $p (tanpa join)"; sleep 4; grid 1
    [ "$n" -lt "$t" ] && sleep $((DELAY-4))
  done
}
killall_() { local p; while IFS= read -r p; do [ -n "$p" ] && su_ "am force-stop $p"; done < "$PK"; log "semua instance di-force-stop"; }

layout() {
  local n=$1 c=$COLS; [ "$n" -gt 0 ] || { echo "0 0"; return; }
  [ "$c" -gt 0 ] || { [ "$n" -le 3 ] && c=$n || c=$(( (n+1)/2 )); }
  [ "$c" -gt "$n" ] && c=$n; echo "$c $(( (n+c-1)/c ))"
}
screen() {
  local o; o=$(su_ "dumpsys window displays" | grep -oE 'cur=[0-9]+x[0-9]+' | head -1); o=${o#cur=}
  [ -n "$o" ] || o=$(su_ "wm size" | grep -oE '[0-9]+x[0-9]+' | tail -1)
  echo "${o:-1080x1920}"
}
grid() {   # grid 1 = paksa semua, grid 0 = hanya yang bergeser
  local force=${1:-1} pk=() n c r W H s i p line tid l t rr b d pair tasks drift re='bounds=\[([0-9]+),([0-9]+)\]\[([0-9]+),([0-9]+)\]'
  mapfile -t pk < <(active); n=${#pk[@]}; [ "$n" -gt 0 ] || return 0
  read -r c r <<<"$(layout "$n")"; s=$(screen); W=${s%x*}; H=${s#*x}; tasks=$(su_ "am stack list")
  for ((i=0; i<n; i++)); do
    p=${pk[i]}; line=$(grep -m1 "taskId=[0-9]*: $p/" <<<"$tasks"); [ -n "$line" ] || continue
    tid=$(sed -E 's/.*taskId=([0-9]+):.*/\1/' <<<"$line")
    l=$(( (i%c)*W/c )); t=$(( (i/c)*H/r )); rr=$(( (i%c+1)*W/c )); b=$(( (i/c+1)*H/r )); drift=1
    if [ "$force" != 1 ]; then
      drift=0
      if [[ $line =~ $re ]]; then
        for pair in "${BASH_REMATCH[1]}:$l" "${BASH_REMATCH[2]}:$t" "${BASH_REMATCH[3]}:$rr" "${BASH_REMATCH[4]}:$b"; do
          d=$(( ${pair%%:*} - ${pair##*:} )); [ "${d#-}" -gt 24 ] && drift=1
        done
      else drift=1; fi
      [ $(( $(now) - ${RZ[$p]:-0} )) -lt 60 ] && drift=0
    fi
    [ "$drift" = 1 ] && { su_ "am task resize $tid $l $t $rr $b"; RZ[$p]=$(now); }
  done
  [ "$force" = 1 ] && log "grid ${c}x${r} (layar ${W}x${H})"
  return 0
}
optimize() { local b; b=$(free_mb); su_ "am kill-all; sync; echo 3 > /proc/sys/vm/drop_caches"; sleep 1; log "optimize RAM $b -> $(free_mb) MB"; }
tune() { local x; for x in "$@"; do [[ $x =~ ^[0-9]+$ ]] && su_ "echo -500 > /proc/$x/oom_score_adj; renice -n -3 -p $x"; done; }
dc_check() {   # cetak package yang barusan kena disconnect, berdasar logcat
  local p pid line ts pid2 last newest hit
  declare -A M
  for p in $(active); do pid=$(cat "$D/pid_$p" 2>/dev/null || echo 0); [ "$pid" -gt 0 ] && M[$pid]=$p; done
  last=$(cat "$D/logts" 2>/dev/null || echo $(( $(now) - 30 )) ); newest=$last
  while IFS= read -r line; do
    set -- $line; ts=${1%%.*}; pid2=$2
    [[ $ts =~ ^[0-9]+$ ]] || continue
    [ "$ts" -gt "$newest" ] && newest=$ts
    [ "$ts" -gt "$last" ] || continue
    hit=${M[$pid2]:-}; [ -n "$hit" ] || continue
    case "$line" in
      *[Dd]isconnect*|*"error code: 277"*|*"connection lost"*|*ERROR_CONNECTION*) echo "$hit";;
    esac
  done < <(su_ "logcat -d -v epoch -t 500")
  echo "$newest" > "$D/logts"
}

# ---------- watchdog ----------
tick() {
  local p pid last f pk=() dchits=""; loadconf; mapfile -t pk < <(active)
  for p in "${pk[@]}"; do pid=$(su_ "pidof $p" | awk '{print $1}'); echo "${pid:-0}" > "$D/pid_$p"; done
  [ "$DCDET" = 1 ] && dchits=$(dc_check)
  for p in "${pk[@]}"; do
    pid=$(cat "$D/pid_$p" 2>/dev/null || echo 0); local reason=""
    if [ "$pid" = 0 ]; then reason="mati"
    elif [ -n "$dchits" ] && grep -qxF "$p" <<<"$dchits"; then reason="disconnect"; fi
    if [ -n "$reason" ]; then
      last=$(cat "$D/last_$p" 2>/dev/null || echo 0)
      if [ $(( $(now) - last )) -ge "$DELAY" ]; then
        log "$(name_of "$p") ($p) $reason -> rejoin"; notify "⚠️ $(name_of "$p") $reason, rejoin otomatis"
        launch "$p"; bump "$p"; sleep "$DELAY"; grid 1
      fi
    elif [ "$SMART" = 1 ] && [ "$(cat "$D/tuned_$p" 2>/dev/null)" != "$pid" ]; then
      tune "$pid"; echo "$pid" > "$D/tuned_$p"
    fi
  done
  if [ "$SMART" = 1 ]; then
    f=$(free_mb)
    if [ -n "$f" ] && [ "$f" -lt "$MINRAM" ] && [ $(( $(now) - ${LASTOPT:-0} )) -gt 60 ]; then optimize; LASTOPT=$(now); fi
    grid 0
  fi
  if [ "$EMBEDINT" -gt 0 ] && [ $(( $(now) - ${LASTEMBED:-0} )) -ge "$EMBEDINT" ]; then send_embed; LASTEMBED=$(now); fi
}
watchdog() {
  local pk=() p; echo $$ > "$PIDF"; trap 'rm -f "$PIDF"; exit 0' TERM INT
  mapfile -t pk < <(active)
  [ "${#pk[@]}" -gt 0 ] || { log "tidak ada package aktif"; rm -f "$PIDF"; exit 1; }
  termux-wake-lock 2>/dev/null; su_ "settings put global stay_on_while_plugged_in 3"
  for p in "${pk[@]}"; do su_ "dumpsys deviceidle whitelist +$p"; done
  log "start ${#pk[@]} instance, delay ${DELAY}s"; notify "▶️ rj start: ${#pk[@]} instance"
  [ "$SMART" = 1 ] && optimize
  for p in "${pk[@]}"; do launch "$p"; sleep "$DELAY" & wait $!; grid 1; done
  while :; do sleep "$INTERVAL" & wait $!; tick; done
}
running() { [ -f "$PIDF" ] && kill -0 "$(cat "$PIDF")" 2>/dev/null; }
wstart() { running && return 0; nohup "$SELF" daemon </dev/null >/dev/null 2>&1 & disown; }
wstop() { running && kill "$(cat "$PIDF")" 2>/dev/null; rm -f "$PIDF"; log "watchdog berhenti"; }

# ---------- web panel (busybox httpd + CGI) ----------
jesc() { local s=$1; s=${s//\\/\\\\}; s=${s//\"/\\\"}; printf '%s' "$s" | tr -d '\000-\037'; }
urldecode() { local s=${1//+/ }; printf '%b' "${s//%/\\x}"; }
state_json() {
  local first=1 p pid rj en link l on=false; running && on=true
  printf '{"on":%s,"ram":%s,"mode":"%s","glink":"%s","delay":%s,"interval":%s,"inst":[' "$on" "$(free_mb)" "$MODE" "$(jesc "$GLINK")" "$DELAY" "$INTERVAL"
  while IFS= read -r p; do
    [ -n "$p" ] || continue; en=true; grep -qxF "$p" "$DIS" && en=false
    pid=$(cat "$D/pid_$p" 2>/dev/null || echo 0); rj=$(cat "$D/rj_$p" 2>/dev/null || echo 0)
    link=$(grep -m1 "^$p|" "$LINKS" | cut -d'|' -f2-)
    [ $first = 1 ] || printf ','; first=0
    printf '{"p":"%s","pid":%s,"rj":%s,"en":%s,"link":"%s","st":"%s","nm":"%s"}' "$p" "$pid" "$rj" "$en" "$(jesc "$link")" "$(status_of "$p")" "$(jesc "$(name_of "$p")")"
  done < "$PK"
  printf '],"log":['; first=1
  while IFS= read -r l; do [ $first = 1 ] || printf ','; first=0; printf '"%s"' "$(jesc "$l")"; done < <(tail -n 25 "$LOG")
  printf ']}'
}
api() {
  local len=${CONTENT_LENGTH:-0} body="" kv k v pw="" cmd="" a="" b="" kvs=() lock="$D/lock" fails="$D/fails" p
  [[ $len =~ ^[0-9]+$ ]] && [ "$len" -gt 0 ] && [ "$len" -lt 20000 ] && IFS= read -r -N "$len" body
  IFS='&' read -ra kvs <<<"$body"
  for kv in "${kvs[@]}"; do
    k=${kv%%=*}; v=$(urldecode "${kv#*=}")
    case $k in pw) pw=$v;; cmd) cmd=$v;; a) a=$v;; b) b=$v;; esac
  done
  printf 'Content-Type: application/json\r\nCache-Control: no-store\r\n\r\n'
  if [ -f "$lock" ] && [ "$(cat "$lock")" -gt "$(now)" ]; then echo '{"err":"locked"}'; return; fi
  if [ -z "$WEBPASS" ] || [ "$pw" != "$WEBPASS" ]; then
    sleep 1; now >> "$fails"; tail -n 50 "$fails" > "$fails.t"; mv "$fails.t" "$fails"
    [ "$(awk -v t="$(( $(now) - 600 ))" '$1>t' "$fails" | wc -l)" -ge 8 ] && echo $(( $(now) + 900 )) > "$lock"
    echo '{"err":"auth"}'; return
  fi
  case $cmd in
    state) state_json;;
    start) wstart; echo '{"ok":1}';;
    stop) wstop; echo '{"ok":1}';;
    grid) ( grid 1 ) >/dev/null 2>&1 & echo '{"ok":1}';;
    kill) killall_; echo '{"ok":1}';;
    rejoin) validpkg "$a" && { ( launch "$a"; bump "$a"; sleep "$DELAY"; grid 1 ) >/dev/null 2>&1 & }; echo '{"ok":1}';;
    open) local ok=(); for p in $a; do validpkg "$p" && ok+=("$p"); done
          [ "${#ok[@]}" -gt 0 ] && { ( open_tabs "${ok[@]}" ) >/dev/null 2>&1 & }; echo '{"ok":1}';;
    toggle) validpkg "$a" && toggle_pkg "$a"; echo '{"ok":1}';;
    sendembed) ( send_embed ) >/dev/null 2>&1 & echo '{"ok":1}';;
    setlink) validpkg "$a" && set_link "$a" "$b"; echo '{"ok":1}';;
    setglobal) safe "$a" && { GLINK=$a; save; }; echo '{"ok":1}';;
    setcfg)
      case $a in
        MODE) [[ $b == global || $b == per ]] && { MODE=$b; save; };;
        DELAY|INTERVAL|COLS|MINRAM|SMART) [[ $b =~ ^[0-9]+$ ]] && { printf -v "$a" %s "$b"; clamp DELAY 30 30; clamp INTERVAL 5 15; save; };;
      esac; echo '{"ok":1}';;
    *) echo '{"err":"cmd"}';;
  esac
}
write_web() {
  cat > "$D/www/cgi-bin/api" <<EOF
#!$PFX/bin/bash
export RJ_DIR="$D" HOME="$HOME" PREFIX="$PFX" PATH="$PFX/bin:/system/bin:/system/xbin:/sbin:/debug_ramdisk:\$PATH"
exec "$SELF" api
EOF
  chmod 755 "$D/www/cgi-bin/api"
  cat > "$D/www/index.html" <<'EOF'
<!doctype html><html lang=id><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>rj panel</title>
<style>
:root{color-scheme:dark}*{box-sizing:border-box}body{margin:auto;background:#0b0d14;color:#e8ecf8;font:14px system-ui,sans-serif;padding:14px;max-width:760px}
h1{font-size:18px;margin:0;flex:1}.row{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:12px}
.c{background:#141826;border:1px solid #252c42;border-radius:14px;padding:12px;margin-bottom:12px}
button{border:0;border-radius:9px;padding:8px 12px;color:#fff;background:#252c42;font:600 13px system-ui;cursor:pointer}.p{background:#6d4dff}.d{background:#7a2f2f}
input,select{width:100%;padding:9px;margin:4px 0;border-radius:9px;border:1px solid #252c42;background:#0b0e18;color:#e8ecf8;font:inherit}
.dot{width:9px;height:9px;border-radius:50%;background:#555;display:inline-block;margin-right:6px}.on{background:#34d399}.off{background:#f87171}
.m{color:#8791ab;font-size:12px}pre{white-space:pre-wrap;font-size:12px;max-height:220px;overflow:auto;margin:0;color:#b7c0d9}
</style>
<div id=lg class=c><b>Masuk</b><input id=pw type=password placeholder="Password panel"><button class=p onclick="go()">Masuk</button> <span id=em class=m></span></div>
<div id=app hidden>
<div class=row><h1>rj panel</h1><span id=pill class=m></span><button class=p id=tg onclick="tg()">Start</button><button onclick="a('grid')">Grid</button><button class=d onclick="confirm('Kill semua?')&&a('kill')">Kill</button></div>
<div id=ins></div>
<div class=c><b>Pengaturan</b><label class=m>Mode link</label><select id=mode><option value=global>Global (1 server, banyak akun)</option><option value=per>Per akun</option></select>
<label class=m>Link global (Place ID / link game / private server)</label><input id=gl>
<label class=m>Delay join (detik, min 30)</label><input id=dl type=number><button class=p onclick="save()" style="margin-top:8px">Simpan</button></div>
<div class=c><b>Log</b><pre id=log></pre></div></div>
<script>
const $=s=>document.getElementById(s),esc=s=>String(s).replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
let PW=sessionStorage.getItem("pw")||"",S=null,ini=0;
async function q(cmd,a="",b=""){const r=await fetch("/cgi-bin/api",{method:"POST",body:new URLSearchParams({pw:PW,cmd,a,b})});return r.json()}
function go(){PW=$("pw").value;sessionStorage.setItem("pw",PW);poll()}
async function a(c,x,y){await q(c,x||"",y||"");poll()}
function tg(){a(S&&S.on?"stop":"start")}
async function save(){await q("setcfg","MODE",$("mode").value);await q("setglobal",$("gl").value);await q("setcfg","DELAY",$("dl").value);ini=0;poll()}
function render(s){S=s;$("lg").hidden=1;$("app").hidden=0;$("pill").textContent=(s.on?"RUNNING":"STOPPED")+" · RAM "+s.ram+" MB";$("tg").textContent=s.on?"Stop":"Start";
const f=document.activeElement;if(!(f&&f.dataset&&f.dataset.p))$("ins").innerHTML=s.inst.map(i=>`<div class=c><span class="dot ${i.pid>0?"on":(s.on&&i.en?"off":"")}"></span><b>${esc(i.p)}</b> <span class=m>pid ${i.pid} · rejoin ${i.rj}</span>
${s.mode=="per"?`<input data-p="${esc(i.p)}" value="${esc(i.link)}" placeholder="link untuk akun ini" onchange="a('setlink',this.dataset.p,this.value)">`:""}
<div class=row style="margin:6px 0 0"><button onclick="a('rejoin','${esc(i.p)}')">Rejoin</button><button onclick="a('open','${esc(i.p)}')">Buka tab</button><button onclick="a('toggle','${esc(i.p)}')">${i.en?"Nonaktifkan":"Aktifkan"}</button></div></div>`).join("")||"<div class=c><span class=m>Belum ada package. Scan lewat menu Termux.</span></div>";
if(!ini){ini=1;$("mode").value=s.mode;$("gl").value=s.glink;$("dl").value=s.delay}$("log").textContent=s.log.join("\n")}
async function poll(){if(!PW){$("lg").hidden=0;return}const s=await q("state");
if(s.err){$("lg").hidden=0;$("app").hidden=1;$("em").textContent=s.err=="locked"?"Terkunci sementara, coba lagi nanti":"Password salah";PW="";sessionStorage.removeItem("pw");return}render(s)}
poll();setInterval(poll,3000);
</script></html>
EOF
}
web_running() { [ -f "$D/web.pid" ] && kill -0 "$(cat "$D/web.pid")" 2>/dev/null; }
web_stop() { web_running && kill "$(cat "$D/web.pid")" 2>/dev/null; rm -f "$D/web.pid"; }
web_start() {
  command -v busybox >/dev/null || pkg install -y busybox >&2 || return 1
  busybox --list 2>/dev/null | grep -qx httpd || { echo "busybox di HP ini tidak punya httpd"; return 1; }
  [ -n "$WEBPASS" ] || { WEBPASS=$(tr -dc 'A-Za-z0-9' </dev/urandom | head -c 14); save; }
  write_web; web_stop
  local bind=0.0.0.0; [ "$TUNNEL" = 1 ] && bind=127.0.0.1
  nohup busybox httpd -f -p "$bind:$PORT" -h "$D/www" </dev/null >/dev/null 2>&1 &
  echo $! > "$D/web.pid"; disown
}
tunnel_stop() { [ -f "$D/tunnel.pid" ] && kill "$(cat "$D/tunnel.pid")" 2>/dev/null; rm -f "$D/tunnel.pid" "$D/tunnel.log"; }
tunnel_start() {
  command -v cloudflared >/dev/null || pkg install -y cloudflared >&2 || return 1
  tunnel_stop; nohup cloudflared tunnel --url "http://127.0.0.1:$PORT" --no-autoupdate </dev/null >"$D/tunnel.log" 2>&1 &
  echo $! > "$D/tunnel.pid"; disown
}
tunnel_url() { grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' "$D/tunnel.log" 2>/dev/null | grep -v '^https://api\.' | head -1; }

# ---------- tampilan ----------
hdr() {
  local w; w=$(cols); [ "$w" -gt 60 ] && w=60
  local st="${RD}● STOPPED${R}"; running && st="${GR}● RUNNING${R}"
  local n g; n=$(active | wc -l); g=$(layout "$n"); g=${g// /x}
  printf ' %s%sROBLOX REJOIN%s   %s\n %s' "$B" "$CY" "$R" "$st" "$MG"; printf '─%.0s' $(seq 1 $((w-2))); printf '%s\n' "$R"
  printf ' %s%s pkg · grid %s · %s · %ss%s\n\n' "$DM" "$n" "$g" "$MODE" "$DELAY" "$R"
}
table() {
  local nw p st col lab any=0; nw=$(( $(cols) - 22 )); [ "$nw" -lt 10 ] && nw=10
  while IFS= read -r p; do
    [ -n "$p" ] || continue; any=1; st=$(status_of "$p")
    case $st in
      disabled) col=$DM; lab=nonaktif;; standby) col=$DM; lab=standby;;
      pending) col=$YL; lab=pending;; on) col=$GR; lab=online;; *) col=$RD; lab=mati;;
    esac
    printf ' %s●%s %-9s %s%-*s%s %sr%s%s\n' "$col" "$R" "$lab" "$B" "$nw" "${p:0:$nw}" "$R" "$DM" "$(cat "$D/rj_$p" 2>/dev/null || echo 0)" "$R"
  done < "$PK"
  [ $any = 1 ] || printf ' %sBelum ada package. Pilih menu 5 (Scan).%s\n' "$YL" "$R"
}
live() {
  while :; do
    clear; hdr; table; printf '\n%sRAM bebas %s MB · Enter = kembali%s\n\n' "$DM" "$(free_mb)" "$R"
    tail -n 8 "$LOG" | cut -c1-$(( $(cols) - 2 ))
    read -t 2 -r _ && break
  done
}
pick_multi() {   # pilih: 1 3 | 2-4 | all  → cetak item terpilih
  local items=("$@") n=$# i s t a; [ "$n" -gt 0 ] || return
  for ((i=0; i<n; i++)); do printf '  %s%d%s) %s\n' "$CY" $((i+1)) "$R" "${items[i]}" >&2; done
  read -rp "Pilih (1 3 | 2-4 | all): " s; s=${s//,/ }
  if [[ $s == all || $s == a ]]; then printf '%s\n' "${items[@]}"; return; fi
  for t in $s; do
    if [[ $t =~ ^([0-9]+)-([0-9]+)$ ]]; then for ((a=BASH_REMATCH[1]; a<=BASH_REMATCH[2]; a++)); do ((a>=1 && a<=n)) && echo "${items[a-1]}"; done
    elif [[ $t =~ ^[0-9]+$ ]] && ((t>=1 && t<=n)); then echo "${items[t-1]}"; fi
  done | awk '!s[$0]++'
}
ask() { local v; read -rp "$1: " v; echo "$v"; }
row() { printf ' %s%2s%s) %-17s %s%s%s\n' "$CY" "$1" "$R" "$2" "$YL" "${3:0:$(( $(cols) - 26 ))}" "$R"; }
settings() {
  local c v pk sel
  while :; do
    stty sane 2>/dev/null; clear; hdr
    row 1 "Prefix package" "$PKGPRE"; row 2 "Mode link" "$MODE"; row 3 "Link global" "${GLINK:--}"
    row 4 "Delay join (s)" "$DELAY"; row 5 "Interval cek (s)" "$INTERVAL"; row 6 "Kolom grid (0=auto)" "$COLS"
    row 7 "Smart (1/0)" "$SMART"; row 8 "Optimasi RAM < MB" "$MINRAM"; row 9 "Discord webhook" "${WEBHOOK:+terisi}"
    row 10 "Port web" "$PORT"; row 11 "Password web" "${WEBPASS:+••••}"
    row 12 "Deteksi disconnect (1/0)" "$DCDET"; row 13 "Embed Discord tiap (s,0=off)" "$EMBEDINT"
    printf '\n  %sN%s) Nama akun       %sL%s) Link per akun\n  %sP%s) Aktif/nonaktif  %sK%s) Kirim status Discord sekarang\n  %s0%s) Kembali\n\n' \
      "$CY" "$R" "$CY" "$R" "$CY" "$R" "$CY" "$R" "$CY" "$R"
    read -rp "Pilih: " c
    case $c in
      1) v=$(ask "Prefix (pisah koma)"); [ -n "$v" ] && { PKGPRE=$v; save; rescan; };;
      2) [ "$MODE" = per ] && MODE=global || MODE=per; save;;
      3) v=$(ask "Link global (kosong = hapus)"); if safe "$v"; then GLINK=$v; save; else echo "Link berisi karakter terlarang"; sleep 2; fi;;
      4) v=$(ask "Delay (min 30)"); [[ $v =~ ^[0-9]+$ ]] && DELAY=$v; clamp DELAY 30 30; save;;
      5) v=$(ask "Interval (min 5)"); [[ $v =~ ^[0-9]+$ ]] && INTERVAL=$v; clamp INTERVAL 5 15; save;;
      6) v=$(ask "Kolom (0=auto)"); [[ $v =~ ^[0-9]+$ ]] && COLS=$v; save;;
      7) [ "$SMART" = 1 ] && SMART=0 || SMART=1; save;;
      8) v=$(ask "Batas RAM bebas (MB)"); [[ $v =~ ^[0-9]+$ ]] && MINRAM=$v; clamp MINRAM 100 600; save;;
      9) v=$(ask "Webhook (https://...)"); if [[ $v == https://* || -z $v ]]; then WEBHOOK=$v; save; fi;;
      10) v=$(ask "Port (1024-65535)"); [[ $v =~ ^[0-9]+$ ]] && PORT=$v; clamp PORT 1024 8080; save;;
      11) v=$(ask "Password baru (min 8)"); [ "${#v}" -ge 8 ] && { WEBPASS=$v; save; };;
      12) [ "$DCDET" = 1 ] && DCDET=0 || DCDET=1; save;;
      13) v=$(ask "Interval embed detik (0=mati)"); [[ $v =~ ^[0-9]+$ ]] && EMBEDINT=$v; clamp EMBEDINT 0 0; save;;
      [nN]) mapfile -t pk < "$PK"; sel=$(pick_multi "${pk[@]}" | head -1)
            if [ -n "$sel" ]; then v=$(ask "Nama tampilan untuk $sel"); set_name "$sel" "$v" || { echo "Nama berisi karakter terlarang"; sleep 2; }; fi;;
      [lL]) mapfile -t pk < "$PK"; sel=$(pick_multi "${pk[@]}" | head -1)
            if [ -n "$sel" ]; then v=$(ask "Link untuk $sel"); set_link "$sel" "$v" || { echo "Link berisi karakter terlarang"; sleep 2; }; fi;;
      [pP]) mapfile -t pk < "$PK"; while IFS= read -r sel; do toggle_pkg "$sel"; done < <(pick_multi "${pk[@]}");;
      [kK]) [[ $WEBHOOK == https://* ]] && { send_embed; echo "Terkirim."; sleep 1; } || { echo "Isi webhook dulu (menu 9)."; sleep 2; };;
      0) return;;
    esac
  done
}
web_menu() {
  local c u lan
  while :; do
    stty sane 2>/dev/null; clear; hdr
    lan=$(su_ "ip route get 1.1.1.1" | grep -oE 'src [0-9.]+' | awk '{print $2}' | head -1)
    printf ' Web panel  : %s\n Tunnel     : %s\n' "$(web_running && echo "${GR}ON${R}" || echo "${RD}OFF${R}")" "$([ "$TUNNEL" = 1 ] && echo ON || echo OFF)"
    [ -n "$WEBPASS" ] && printf ' Password   : %s%s%s\n' "$YL" "$WEBPASS" "$R"
    printf ' URL lokal  : http://%s:%s\n' "${lan:-127.0.0.1}" "$PORT"; [ "$TUNNEL" = 1 ] && printf ' (tunnel aktif: hanya lewat URL publik)\n'
    u=$(tunnel_url); [ -n "$u" ] && printf ' URL publik : %s%s%s\n' "$CY" "$u" "$R"
    printf '\n  %s1%s) Nyalakan/matikan web\n  %s2%s) Nyalakan/matikan tunnel (akses dari mana saja)\n  %s0%s) Kembali\n\n' "$CY" "$R" "$CY" "$R" "$CY" "$R"
    read -rp "Pilih: " c
    case $c in
      1) if web_running; then web_stop; else web_start; fi;;
      2) if [ "$TUNNEL" = 1 ]; then TUNNEL=0; save; tunnel_stop; web_running && web_start
         else TUNNEL=1; save; web_start && tunnel_start && { echo "Menunggu URL..."; for _ in $(seq 1 15); do [ -n "$(tunnel_url)" ] && break; sleep 1; done; }; fi;;
      0) return;;
    esac
  done
}
tabs_menu() {
  local pk sel=(); mapfile -t pk < <(active); clear; hdr; echo " Buka tab (tanpa join game)"; echo
  mapfile -t sel < <(pick_multi "${pk[@]}"); [ "${#sel[@]}" -gt 0 ] || return
  ( open_tabs "${sel[@]}" ) >/dev/null 2>&1 & disown; live
}
rejoin_menu() {
  local pk sel=() p; mapfile -t pk < <(active); clear; hdr; echo " Rejoin (force-stop lalu join ulang)"; echo
  mapfile -t sel < <(pick_multi "${pk[@]}"); [ "${#sel[@]}" -gt 0 ] || return
  ( for p in "${sel[@]}"; do launch "$p"; bump "$p"; sleep "$DELAY"; grid 1; done ) >/dev/null 2>&1 & disown; live
}
install_boot() {
  mkdir -p "$HOME/.termux/boot"
  cat > "$HOME/.termux/boot/rj-boot.sh" <<EOF
#!$PFX/bin/bash
sleep 8
termux-wake-lock 2>/dev/null
RJ_DIR="$D" HOME="$HOME" PREFIX="$PFX" "$PFX/bin/rj" up >> "$D/boot.log" 2>&1
EOF
  chmod 700 "$HOME/.termux/boot/rj-boot.sh"
}
boot_menu() {
  local c
  stty sane 2>/dev/null; clear; hdr
  echo " Auto-start setelah reboot HP"; echo
  if [ -f "$HOME/.termux/boot/rj-boot.sh" ]; then printf " Status  : %sterpasang%s\n" "$GR" "$R"
  else printf " Status  : %sbelum terpasang%s\n" "$RD" "$R"; fi
  echo
  echo "  1) Pasang/aktifkan"
  echo "  2) Lepas"
  echo "  0) Kembali"
  read -rp "Pilih: " c
  case $c in
    1) install_boot
       echo; echo " Terpasang. Supaya benar-benar jalan tiap reboot:"
       echo " - Pasang app Termux:Boot (F-Droid atau sumber sama dgn Termux)"
       echo " - Buka Termux:Boot sekali lalu tutup lagi (cukup sekali)"
       echo " - Matikan optimasi baterai utk Termux dan Termux:Boot (Setelan HP)"
       read -rp "Enter...";;
    2) rm -f "$HOME/.termux/boot/rj-boot.sh"; echo " Dilepas."; sleep 1;;
  esac
}
selfupdate() {
  local t="$D/new.sh"; curl -fsSL -m 30 -o "$t" "$UPDATE_URL" || { echo "Gagal download update"; return 1; }
  bash -n "$t" && head -2 "$t" | grep -q 'rj' || { echo "File update tidak valid"; return 1; }
  cp "$t" "$SELF" && chmod 755 "$SELF"; echo "Terupdate. Jalankan ulang: rj"
}
install_self() {
  [ "$SELF" = "$PFX/bin/rj" ] && return
  [ -f "$SELF" ] && head -c 2 "$SELF" | grep -q '#!' || return
  cp "$SELF" "$PFX/bin/rj" && chmod 755 "$PFX/bin/rj" && { SELF=$PFX/bin/rj; echo "Terpasang. Lain kali cukup ketik: rj"; sleep 1; }
}
menu() {
  local c
  su_ id | grep -q 'uid=0' || { echo "Root ditolak / su tidak ada"; exit 1; }
  [ -s "$PK" ] || rescan
  while :; do
    stty sane 2>/dev/null; clear; hdr; table; echo
    printf '  %s1%s) %s\n' "$CY" "$R" "$(running && echo 'Stop watchdog' || echo 'Start watchdog')"
    printf '  %s2%s) Live status\n  %s3%s) Pengaturan\n  %s4%s) Rapikan grid\n  %s5%s) Scan package\n' "$CY" "$R" "$CY" "$R" "$CY" "$R" "$CY" "$R"
    printf '  %s6%s) Buka tab (tanpa join)\n  %s7%s) Rejoin pilihan\n  %s8%s) Kill semua\n  %s9%s) Web panel\n' "$CY" "$R" "$CY" "$R" "$CY" "$R" "$CY" "$R"
    printf '  %sa%s) Auto-start boot   %su%s) Update script\n  %s0%s) Keluar\n\n' "$CY" "$R" "$CY" "$R" "$CY" "$R"
    read -rp "Pilih: " c
    case $c in
      1) if running; then wstop; else wstart; fi; sleep 1;;
      2) live;;
      3) settings;;
      4) grid 1; sleep 1;;
      5) rescan;;
      6) tabs_menu;;
      7) rejoin_menu;;
      8) killall_;;
      9) web_menu;;
      [aA]) boot_menu;;
      [uU]) selfupdate; read -rp "Enter..." _;;
      0) exit 0;;
    esac
  done
}

[ -n "$RJ_SOURCE" ] && return 0
case ${1:-menu} in
  daemon) watchdog;;
  api) api;;
  up) rescan; wstart; web_start && { [ "$TUNNEL" = 1 ] && tunnel_start; }; echo "rj jalan. Password web: $WEBPASS";;
  stop) wstop; web_stop; tunnel_stop;;
  update) selfupdate;;
  menu) install_self; menu;;
  *) echo "pakai: rj [up|stop|update]";;
esac
