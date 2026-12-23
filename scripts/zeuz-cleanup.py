#!/usr/bin/env python3
"""Standalone, temporary ZeuZ cleanup for a Linux systemd host. No ZeuZ imports.
sudo python3 -I zeuz-cleanup.py audit      # read only (default)
sudo python3 -I zeuz-cleanup.py install    # scheduled cleanup, three calendar months
sudo python3 -I zeuz-cleanup.py remove     # stop and remove only this installation

Scheduled scans require 12 hours of observed inactivity before SIGTERM.
No SIGKILL or memory-pressure override. An audit does not advance the clock.
"""
import argparse
import calendar
import datetime as dt
import fcntl
import json
import os
from pathlib import Path
import select
import signal
import stat
import subprocess
import sys
import tempfile
import time

PROC = Path('/proc')
NAME = 'zeuz-orphan-cleanup'
HOME = Path('/var/lib') / NAME
PROGRAM = HOME / 'collector.py'
STATE = HOME / 'observations.json'
EXPIRY = HOME / 'expires'
UNITS = Path('/etc/systemd/system')
TIMER = UNITS / (NAME + '.timer')
SERVICE = UNITS / (NAME + '.service')
SYSTEMCTL = '/usr/bin/systemctl' if Path('/usr/bin/systemctl').exists() else '/bin/systemctl'
IDLE_GRACE = 12 * 60 * 60
MAX_SCAN_GAP = 45 * 60
PAGE = os.sysconf('SC_PAGE_SIZE')
DRIVERS = {'chromedriver', 'msedgedriver', 'geckodriver'}
BROWSERS = {'chrome', 'chromium', 'chromium-browser', 'chrome-headless-shell',
            'headless_shell', 'msedge', 'firefox', 'firefox-bin'}
MARK = '# Managed by zeuz-orphan-cleanup v1\n'
SERVICE_TEXT = MARK + """[Unit]
Description=Inspect ZeuZ processes and clean confirmed orphans
[Service]
Type=oneshot
ExecStart=/usr/bin/python3 -I -B -S /var/lib/zeuz-orphan-cleanup/collector.py scheduled
UMask=0077
Nice=10
TimeoutStartSec=180
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=read-only
ReadWritePaths=/var/lib/zeuz-orphan-cleanup
ProtectKernelTunables=yes
ProtectControlGroups=yes
RestrictAddressFamilies=AF_UNIX
"""
TIMER_TEXT = MARK + """[Unit]
Description=Check for abandoned ZeuZ drivers every 30 minutes
[Timer]
OnActiveSec=30s
OnUnitActiveSec=30min
AccuracySec=10s
[Install]
WantedBy=timers.target
"""

def log(*items):
    print(*items, flush=True)

def later(today):
    month = today.month + 3
    year = today.year + (month - 1) // 12
    month = (month - 1) % 12 + 1
    return today.replace(year=year, month=month,
                         day=min(today.day, calendar.monthrange(year, month)[1]))

def atomic(path, data, mode=0o600):
    with tempfile.NamedTemporaryFile(mode='w', dir=str(path.parent), delete=False) as tmp:
        tmp.write(data)
        tmp.flush()
        os.fchmod(tmp.fileno(), mode)
    os.replace(tmp.name, path)

def systemctl(*args):
    subprocess.run([SYSTEMCTL, *args], check=True, timeout=30)

def preflight():
    if sys.platform != 'linux' or sys.version_info < (3, 9):
        sys.exit('Requires Linux with Python 3.9 or later.')
    if os.geteuid() != 0:
        sys.exit('Run with sudo to inspect all node users.')
    if not hasattr(os, 'pidfd_open') or not hasattr(signal, 'pidfd_send_signal'):
        sys.exit('Safe process handles unavailable. No cleanup attempted.')
    fd = os.pidfd_open(os.getpid())
    try:
        signal.pidfd_send_signal(fd, 0)
    finally:
        os.close(fd)

def check_home():
    st = HOME.lstat()
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != 0 or st.st_mode & 0o077:
        sys.exit('Unexpected ownership or permissions in ' + str(HOME))

def manage(action):
    if not Path('/run/systemd/system').is_dir():
        sys.exit('Install/remove requires a systemd host.')
    if action == 'install':
        for p in (SERVICE, TIMER, HOME):
            if os.path.lexists(p):
                sys.exit(str(p) + ' already exists. No files changed.')
        subprocess.run(['/usr/bin/python3', '-I', '-B', '-S', str(Path(__file__).resolve()),
                        'audit'], check=True)
        end = later(dt.datetime.now(dt.timezone.utc))
        HOME.mkdir(mode=0o700)
        check_home()
        atomic(PROGRAM, Path(__file__).read_text())
        atomic(EXPIRY, str(end.timestamp()))
        atomic(SERVICE, SERVICE_TEXT, 0o644)
        atomic(TIMER, TIMER_TEXT, 0o644)
        systemctl('daemon-reload')
        systemctl('enable', '--now', TIMER.name)
        systemctl('is-active', TIMER.name)
        log('Installed. Cleanup ends at', end.isoformat(), 'UTC.')
        log('Checks every 30 minutes. Minimum observed idle time: 12 hours. SIGTERM only.')
        log('View with sudo journalctl -u', SERVICE.name)
    else:
        check_home()
        for p,text in ((SERVICE,SERVICE_TEXT),(TIMER,TIMER_TEXT)):
            if p.is_symlink() or p.read_text() != text:
                sys.exit('Unexpected unit file. Refusing to remove ' + str(p))
        systemctl('disable','--now', TIMER.name)
        systemctl('stop', SERVICE.name)
        for p in (SERVICE,TIMER,PROGRAM,STATE,EXPIRY,HOME/'lock'):
            p.unlink(missing_ok=True)
        systemctl('daemon-reload')
        HOME.rmdir()
        log('Removed cleanup timer, service and observation state.')

def read_stat(pid):
    data = (PROC / str(pid) / 'stat').read_bytes()
    f = data[data.rindex(b')')+1:].split()
    return dict(pid=pid, start=int(f[19]), parent=int(f[1]), state=f[0].decode(),
                ticks=int(f[11])+int(f[12]), rss=int(f[21])*PAGE//1048576,
                comm=os.fsdecode(data[data.index(b'(')+1:data.rindex(b')')]).lower())

def attrs(row):
    base = PROC / str(row['pid'])
    exe = os.readlink(base/'exe')
    name = os.path.basename(exe).lower()
    args = (base/'cmdline').read_bytes().rstrip(b'\0').split(b'\0')
    uid = (base/'exe').lstat().st_uid
    role = 'other'
    if name.startswith(('python','pypy')) and any(os.path.basename(x) in
            (b'node_cli.py',b'node_cli.pyc',b'node_cli') for x in args[1:12]):
        role = 'node'
    elif name in DRIVERS:
        role = 'driver'
    elif name in BROWSERS:
        role = 'helper' if any(x.startswith(b'--type=') or x == b'-contentproc'
                               for x in args) else 'browser'
    elif name in ('node','nodejs') and b'run-driver' in args and any(
            b'/playwright/driver/package/cli.js' in x for x in args):
        role = 'playwright'
    elif name == 'xvfb':
        role = 'display'
    row.update(role=role, uid=uid, name=name, exe=exe,
               managed='/.zeuz/zeuz_node_downloads/chrome_for_testing/versions/' in exe,
               tagged=b'--zeuz_pid_finder' in args, headless=any(
                   x==b'--headless' or x.startswith(b'--headless=') for x in args))
    return row

def inventory():
    rows = {}
    for path in PROC.iterdir():
        if not path.name.isdigit():
            continue
        try:
            r = read_stat(int(path.name))
            if r['state'] in ('Z','X'):
                continue
            r['role'] = 'other'
            if r['comm'].startswith(('chrome','chromium','msedge','gecko','firefox',
                                      'headless','node','python','pypy','xvfb','mainthread')):
                attrs(r)
            rows[r['pid']] = r
        except (OSError, ValueError, IndexError):
            continue
    return rows

def identity(r):
    return '%s-%s' % (r['pid'],r['start'])

def ancestry(r, rows):
    # Remember every supervisor between a browser and its ZeuZ node.
    chain = []
    seen = set()
    while r and r['pid'] not in seen:
        if r['role'] == 'node':
            return identity(r),chain
        seen.add(r['pid'])
        r = rows.get(r['parent'])
        if r and r['pid'] != 1:
            chain.append(identity(r))
    return '',[]

def busy_sockets():
    active = set()
    for name in ('tcp','tcp6'):
        file = PROC/'net'/name
        if name == 'tcp6' and not file.exists():
            continue
        for line in file.read_text().splitlines()[1:]:
            cols = line.split()
            if cols[3] != '0A':  # A listener alone does not mean a client is connected.
                active.add('socket:['+cols[9]+']')
    return active

def clear_connections(r, active):
    base = PROC/str(r['pid'])
    if os.readlink(base/'ns/net') != os.readlink(PROC/'self/ns/net'):
        return False
    for fd in (base/'fd').iterdir():
        target = os.readlink(fd)
        if target in active:
            return False
        # Playwright uses a pipe or socket pair for its command channel.
        if r['role']=='playwright' and fd.name=='0' and target != '/dev/null':
            return False
    return True

def reason(r, previous, rows, live, active):
    if r['parent'] != 1 or r['state'] not in ('S','I'):
        return 'parented or not sleeping'
    if previous.get('owner') in live or any(x in live for x in previous.get('chain',[])):
        return 'original node or supervisor still running'
    if r['role']=='driver':
        # Old orphaned ChromeDrivers can predate installation. Require ZeuZ's private binary.
        if not previous.get('owner') and not (r['managed'] and r['name']=='chromedriver'):
            return 'unverified driver'
        if any(x['parent']==r['pid'] for x in rows.values()):
            return 'driver has children'
    elif r['role']=='browser':
        if not (previous.get('owner') and r['headless'] and (r['tagged'] or r['managed'])):
            return 'unverified browser'
    elif r['role']=='playwright':
        if not previous.get('owner'):
            return 'unverified Playwright'
    else:
        return 'monitor only'
    if not clear_connections(r,active):
        return 'connected or unverified channel'
    return ''

def verify(r, previous, live):
    fresh = attrs(read_stat(r['pid']))
    keys = ('start','uid','exe','role','ticks')
    if any(fresh[k]!=r[k] for k in keys):
        return False
    tasks = PROC/str(r['pid'])/'task'
    if r['role']=='driver' and any((t/'children').read_text().strip() for t in tasks.iterdir()):
        return False
    return not reason(fresh,previous,{},live,busy_sockets())

def stop(r, previous, live):
    # The descriptor pins the process identity even if a PID is recycled.
    fd = os.pidfd_open(r['pid'])
    try:
        if not verify(r,previous,live):
            log('SKIP changed before signal',r['pid'])
            return
        poll = select.poll()
        poll.register(fd, select.POLLIN)
        log('TERM',r['role'],r['pid'],'RSS_MiB',r['rss'])
        signal.pidfd_send_signal(fd,signal.SIGTERM)
        if poll.poll(5000):
            log('EXIT',r['pid'])
        else:
            log('STILL_RUNNING, no forced kill',r['pid'])
    finally:
        os.close(fd)

def prior(r,previous):
    if any(r[k]!=previous.get(k) for k in ('uid','exe','role')):
        return {}
    return previous

def idle_since(r,previous,now):
    # Count only consecutive eligible scans. Process age before the first
    # sighting and time spent with the scheduler disabled are not evidence.
    if ('idle_since' in previous and
            0 <= previous['idle_since'] <= previous['observed'] < now and
            now-previous['observed'] <= MAX_SCAN_GAP and
            r['ticks']==previous['ticks']):
        return previous['idle_since']
    return now

def scan(scheduled):
    boot=(PROC/'sys/kernel/random/boot_id').read_text().strip()
    now=float((PROC/'uptime').read_text().split()[0])
    old={}
    if scheduled and STATE.exists():
        saved=json.loads(STATE.read_text())
        if saved['boot']==boot:
            old=saved['rows']
    rows=inventory()
    active=busy_sockets()
    live={identity(r) for r in rows.values()}
    node_count=sum(r['role']=='node' for r in rows.values())
    new={}
    mem={k:int(v.split()[0]) for k,v in (line.split(':',1) for line in
         (PROC/'meminfo').read_text().splitlines()) if k in ('MemTotal','MemAvailable','SwapFree')}
    log('NODES',node_count,'available_MiB',mem['MemAvailable']//1024,
        'total_MiB',mem['MemTotal']//1024,'swap_free_MiB',mem.get('SwapFree',0)//1024)
    if mem['MemAvailable'] < mem['MemTotal']*.12:
        log('WARNING low available memory. No extra processes will be targeted.')
    totals={}
    for r in rows.values():
        role=r['role']
        if role=='other':
            if r['rss']>=1024:
                log('REVIEW unrelated or unknown PID',r['pid'],'RSS_MiB',r['rss'],'monitor only')
            continue
        totals[role]=totals.get(role,0)+1
        key=identity(r)
        previous=prior(r,old.get(key,{}))
        node,chain=ancestry(r,rows)
        if not node:
            node,chain=previous.get('owner',''),previous.get('chain',[])
        if r['rss']>=512 or r['rss']-previous.get('rss',r['rss'])>=100:
            log('REVIEW',role,r['pid'],'RSS_MiB',r['rss'],'change_MiB',
                r['rss']-previous.get('rss',r['rss']),'node',node or 'unknown')
        if role not in ('driver','browser','playwright','node','display'):
            continue
        rec={k:r[k] for k in ('uid','exe','role','ticks','rss')}
        rec.update(observed=now,owner=node,chain=chain)
        new[key]=rec
        if r['parent']!=1 or role in ('node','display'):
            continue
        try:
            why=reason(r,rec,rows,live,active)
            if why:
                log('SKIP',role,r['pid'],why)
                continue
            rec['idle_since']=idle_since(r,previous,now)
            idle_seconds=now-rec['idle_since']
            if scheduled and idle_seconds >= IDLE_GRACE and time.time()<float(EXPIRY.read_text()):
                stop(r,rec,live)
                # Even a failed attempt must earn a new full grace period.
                rec.pop('idle_since',None)
            else:
                log('WATCH',role,r['pid'],'RSS_MiB',r['rss'],
                    'observed_idle_minutes',int(idle_seconds//60),'no signal')
        except (OSError,ValueError,IndexError) as exc:
            log('SKIP',role,r['pid'],type(exc).__name__)
            rec.pop('idle_since',None)
    log('COUNTS',totals)
    if scheduled:
        atomic(STATE,json.dumps(dict(boot=boot,rows=new)))

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',nargs='?',default='audit',choices=['audit','install','remove','scheduled'])
    action=parser.parse_args().action
    if action=='remove':
        if os.geteuid()!=0: sys.exit('Use sudo.')
        manage(action)
        return
    preflight()
    if action=='install':
        manage(action)
    elif action=='audit':
        scan(False)
    else:
        check_home()
        with open(HOME/'lock','a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            if time.time()>=float(EXPIRY.read_text()):
                log('Three-month period complete. Disabling timer.')
                systemctl('disable','--now',TIMER.name)
                return
            scan(True)

if __name__=='__main__':
    main()
