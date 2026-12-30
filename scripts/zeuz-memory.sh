#!/bin/sh
# Run once from any writable directory on the Linux host. No network calls.
set -eu
umask 077
case "${1:-}" in
  -h|--help) echo 'Usage: sh zeuz-memory.sh [minutes=60] [interval_seconds=15] [--foreground]'
    echo 'Runs in the background by default. Upload only report.zip in the printed folder.'
    exit 0 ;;
esac
[ "$(uname -s)" = Linux ] || { echo 'Run this on the Linux VM host.' >&2; exit 1; }
command -v python3 >/dev/null || { echo 'Python 3.6+ is required.' >&2; exit 1; }
exec python3 -I -B -S - "$@" <<'PY'
import argparse, csv, datetime, os, re, signal, stat, subprocess, tempfile, time, zipfile
from pathlib import Path

proc = Path('/proc')
page_kib = os.sysconf('SC_PAGE_SIZE') // 1024
ticks = os.sysconf('SC_CLK_TCK')
cgroot = Path('/sys/fs/cgroup')
fields = ('count','rss','pss','swap','pss_read')
installs,versions,cgids = {},{},{}
owner_uid = int(os.environ.get('SUDO_UID',os.getuid())) if os.getuid()==0 else os.getuid()

def read(path):
    try:
        with path.open('r',errors='replace') as f:
            return f.read(131072)
    except OSError:
        return ''

def numbers(path):
    result = {}
    for line in read(path).splitlines():
        parts = line.split()
        if len(parts)>=2 and parts[1].isdigit():
            result[parts[0].rstrip(':')] = int(parts[1])
    return result

def host():
    mem = numbers(proc/'meminfo')
    vm = numbers(proc/'vmstat')
    h = dict(total_kib=mem['MemTotal'], available_kib=mem['MemAvailable'],
             swap_used_kib=mem.get('SwapTotal',0)-mem.get('SwapFree',0),
             swap_total_kib=mem.get('SwapTotal',0), oom_kill=vm.get('oom_kill'),
             swap_in_pages=vm.get('pswpin'), swap_out_pages=vm.get('pswpout'),
             major_faults=vm.get('pgmajfault'),uptime_s=read(proc/'uptime').partition(' ')[0])
    for k in ('MemFree','AnonPages','Cached','Shmem','Slab','SUnreclaim','Dirty','PageTables','Committed_AS','CommitLimit'):
        h[k+'_kib']=mem.get(k)
    for resource in ('memory','cpu','io'):
        data=read(proc/'pressure'/resource)
        for kind in ('some','full'):
            m=re.search('^'+kind+r' avg10=([0-9.]+)',data,re.M)
            h[(resource+'_' if resource!='memory' else '')+kind+'_avg10']=m.group(1) if m else None
    cpu=read(proc/'stat').partition('\n')[0].split()[1:9]
    for i,k in enumerate('user nice system idle iowait irq softirq steal'.split()):
        h[k+'_ticks']=cpu[i] if i<len(cpu) else None
    h['load1']=read(proc/'loadavg').partition(' ')[0]
    for key,path in [('output','.'),('shm','/dev/shm'),('tmp','/tmp')]:
        try:
            st=os.statvfs(path)
            h[key+'_free_kib']=st.f_bavail*st.f_frsize//1024
        except OSError:
            h[key+'_free_kib']=None
    return h

def source(base,rel):
    # Only inspect known local source files. Never run code from a node directory.
    try:
        path=base/rel
        if path.is_symlink() or not path.is_file():
            return ''
        fd=os.open(str(path),os.O_NOFOLLOW|os.O_NONBLOCK|os.O_RDONLY)
        with os.fdopen(fd,'rb') as f:
            if stat.S_ISREG(os.fstat(fd).st_mode):
                return f.read(2000000).decode(errors='replace')
    except (OSError,ValueError):
        pass
    return ''

def installation(path,args):
    try:
        cwd=os.readlink(str(path/'cwd'))
    except OSError:
        cwd=''
    script=next((a for a in args if os.path.basename(a).lower()=='node_cli.py' and a.startswith('/')), '')
    candidates=[]
    if script:
        candidates.append(path/'root'/os.path.dirname(script).lstrip('/'))
    if cwd:
        candidates += [path/'cwd',path/'cwd'/'..']
    for base in candidates:
        try:
            st=(base/'node_cli.py').stat()
            key=(st.st_dev,st.st_ino)
        except OSError:
            continue
        if key not in versions:
            label='install-'+str(len(installs)+1)
            installs[label]=os.path.realpath(str(base))
            head=source(base,'.git/HEAD').strip()
            if re.fullmatch(r'ref: refs/[\w./-]+',head) and '..' not in head:
                ref=head[5:]
                head=source(base,'.git/'+ref).strip()
                if not head:
                    head=next((line.split()[0] for line in source(base,'.git/packed-refs').splitlines() if line.endswith(' '+ref)), '')
            commit=head[:12] if re.fullmatch('[a-f0-9]{40,64}',head) else 'unknown'
            sa=source(base,'Framework/Built_In_Automation/Sequential_Actions/sequential_actions.py')
            pw=source(base,'Framework/Built_In_Automation/Web/Playwright/BuiltInFunctions.py')
            main=source(base,'Framework/MainDriverApi.py')
            versions[key]=(label,commit,
                bool(re.search(r'^\s*write_browser_logs\(\)\s*$',sa,re.M)) if sa else 'unknown',
                'selenium_capabilities' in pw if pw else 'unknown',
                bool(re.search(r'''if shared.Test_Shared_Variables\(["']playwright_page["']\):''',main)) if main else 'unknown')
        return versions[key]
    if cwd:
        if cwd not in installs.values():
            installs['cwd-'+str(len(installs)+1)]=cwd
        label=next(k for k,v in installs.items() if v==cwd)
    else:
        label='unknown'
    return (label,)+('unknown',)*4

def group_limits(path,groups):
    for line in read(path/'cgroup').splitlines():
        parts=line.split(':',2)
        if len(parts)!=3: continue
        if parts[0]=='0': root=cgroot
        elif 'memory' in parts[1].split(','): root=cgroot/'memory'
        else: continue
        if '..' in parts[2].split('/'): continue
        loc=root/parts[2].lstrip('/')
        if not loc.exists(): continue
        ident=cgids.setdefault(loc,len(cgids)+1)
        while True:
            if loc in groups: break
            key=cgids.setdefault(loc,len(cgids)+1)
            parent=cgids.setdefault(loc.parent,len(cgids)+1) if loc!=root else ''
            def val(name):
                s=read(loc/name).strip()
                return s if s.isdigit() or s=='max' else ''
            events=numbers(loc/'memory.events')
            groups[loc]=[key,parent,val('memory.current') or val('memory.usage_in_bytes'),
                         val('memory.max') or val('memory.limit_in_bytes'),val('memory.high'),
                         val('memory.swap.current'),events.get('high'),events.get('max'),
                         events.get('oom'),events.get('oom_kill'),val('memory.failcnt'),
                         val('pids.current'),val('pids.max')]
            if loc==root: break
            loc=loc.parent
        return ident
    return ''

def classify(name,args):
    name=name.lower()
    if name.startswith(('msedgedriver','geckodriver')): return 'other_driver'
    if name.startswith('chromedriver'): return 'chromedriver'
    if name.startswith(('python','pypy','zeuz','node_cli','uvicorn')):
        if name in ('zeuz_node','zeuz-node','node_cli','node_cli.py') or any(
            os.path.basename(x).lower() in ('node_cli.py','node_cli','node_cli.pyc') for x in args):
            return 'node'
    elif name.startswith(('node','playwright')):
        if any('playwright' in x.lower() or x=='run-driver' for x in args[:6]): return 'playwright'
    elif name.startswith(('chrome','chromium','msedge','google chrome','firefox','headless_shell','headless-shell')):
        if '--type=renderer' in args or '-contentproc' in args: return 'renderer'
        if any(x.startswith('--type=') for x in args) or 'crashpad' in name: return 'helper'
        return 'browser'
    elif name in ('xvfb','xorg','xwayland'): return 'display'
    return 'other'

# Evidence is structured and allowlisted. Deployment rows are plans, not execution proof.
import json, io, itertools, collections
logroots,checked,runids,outputs={}, {}, {}, {}
pending=collections.OrderedDict()
counts=collections.Counter()
allowed_actions=set('open browser|go to link|go to link v2|navigate|open new tab|close tab|switch browser|switch iframe|switch window/tab|tear down browser|teardown|capture network log|take screenshot web|save attribute|save web elements in list|extract table data|save attribute values in list|click|click and download|double click|hover|wait|wait disable|sleep|text|keystroke keys|execute python code|execute javascript|validate full text|validate partial text|data store: read|save into variable|set shared variable|scroll to element|performance action|time base performance action|loop|for loop|while loop|upload file|get performance metrics|testcase exit|compare variable|download file|accessibility test'.split('|'))
def enum(x,choices):
    s=str(x).strip().lower()
    return s if s in choices else 'unknown'

def num(x):
    s=str(x)
    return s if re.fullmatch(r'-?\d{1,15}(?:\.\d{1,8})?',s) else ''

def tcid(x):
    return x if isinstance(x,str) and re.fullmatch(r'(?:TEST|TC)-\d{1,12}',x) else ''

def runid(x):
    return runids.setdefault(str(x),'run-'+str(len(runids)+1)) if x else ''

def timestamp(x):
    return x if isinstance(x,str) and re.fullmatch(r'20\d\d-\d\d-\d\d[ T]\d\d:\d\d:\d\d(?:\.\d+)?Z?',x) else ''

def logdir(p):
    try:
        st=p.stat()
        if not stat.S_ISDIR(st.st_mode): return ''
        k=(st.st_dev,st.st_ino)
        if k not in logroots:
            label='logs-'+str(len(logroots)+1)
            logroots[k]=(label,Path(os.path.realpath(str(p))))
            installs[label]=str(logroots[k][1])
        return logroots[k][0]
    except (OSError,ValueError,RuntimeError):
        return ''

def discover(path,args,label):
    base=Path(installs.get(label,'/nonexistent'))
    default=base/'AutomationLog'
    if base.name=='Framework': default=base.parent/'AutomationLog'
    ini=source(default,'temp_config.ini')
    current=re.search(r'(?im)^temp_run_file_path\s*=\s*([^\r\n]+)',ini)
    custom=next((a.partition('=')[2] for a in args if a.startswith('--log_dir=')),None)
    custom=custom or next((b for a,b in zip(args,args[1:]) if a in ('-d','--log_dir')),None)
    extra=''
    for loc in (custom,current[1].strip() if current else None):
        if loc and '..' not in Path(loc).parts:
            folder=path/'root'/loc.lstrip('/') if loc.startswith('/') else path/'cwd'/loc
            extra=logdir(folder)
            if extra: break
    return logdir(default),extra

def event(w,context,kind,tc='',step='',action='',name='',module='',when='',duration='',info=''):
    if counts['events']>=120000:
        counts['event_limit_reached']=1
        return
    w['events'].writerow([*context,kind,tcid(tc),num(step),num(action),
        enum(name,allowed_actions) if name else '',
        enum(module,('selenium','playwright','common','utility','rest','database','appium','desktop','windows')) if module else '',
        timestamp(when),num(duration),info])
    counts['events']+=1
    counts[kind]+=1

def console(w,ctx,text,tc='',step=''):
    # Parse only constant markers, never action labels, payloads or exception text.
    for m in re.finditer(r'Starting ((?:TEST|TC)-\d+), STEP-(\d+), ACTION-(\d+)',text,re.I):
        event(w,ctx,'started',m[1].upper(),m[2],m[3])
    for m in re.finditer(r'\[STEP-(\d+) ACTION-(\d+)\]',text):
        event(w,ctx,'action_error',tc,m[1],m[2])
    for token,kind in (('Unable to tear down','cleanup_error'),('exceeded the action_timeout','timeout'),
                       ('Attached Selenium compatibility bridge','bridge_attached'),
                       ('Could not attach Selenium compatibility bridge','bridge_failed'),
                       ('TargetClosedError','browser_closed'),('MemoryError','memory_error'),
                       ('out of memory','memory_error'),('Teared down driver_id','driver_closed'),
                       ('[watchdog] Restarting ZeuZ Node to recover','restart_attempt'),
                       ('[watchdog] Could not restart in place','restart_failed'),
                       ('[watchdog] Not restarting','restart_skipped'),
                       ('[watchdog]','watchdog')):
        if token in text: event(w,ctx,kind,tc,step,info='matches='+str(text.count(token)))

def inspect_step(w,ctx,tc,step,recorded):
    seq=step.get('step_sequence')
    detail=step.get('execution_detail') or {}
    if detail:
        state=enum(detail.get('status'),('passed','failed','blocked','skipped','zeuz_failed'))
        event(w,ctx,'step_result',tc,seq,when=detail.get('stependtime'),
              info='status='+state+' host_available_MiB='+num(detail.get('end_memory'))+
                   ' host_drop_MiB='+num(detail.get('memory_consumed')))
    for i,a in enumerate(step.get('actions') or [],1):
        rows=a.get('step_actions') or []
        flags=['rows='+str(len(rows))]
        if str(a.get('action_disabled')).lower() in ('true','1','yes'): flags.append('disabled')
        name=module=''
        for row in rows:
            if not isinstance(row,list) or len(row)!=3: continue
            left,mid,right=[str(x).strip().lower() for x in row]
            if 'action' in mid.split():
                name=left
                module=mid.split()[0]
                if name=='capture network log': flags.append('capture='+enum(right,('start','stop','end')))
            if left=='browser driver': flags.append('override='+enum(right,('selenium','playwright')))
            if left in ('driver id','driver tag','driver_id','driverid'): flags.append('named_driver')
            if 'loggingprefs' in right and ('capability' in mid or 'capability' in left):
                for k in ('performance','browser'):
                    m=re.search(k+r'''['"]?\s*:\s*['"]?(all|debug|info|warning|severe|off)\b''',right)
                    if m: flags.append(k+'='+m[1])
        event(w,ctx,'dataset',tc,seq,i,name,module,info=' '.join(flags[:10]))
    if recorded:
        for entry in step.get('log') or []:
            if isinstance(entry,dict):
                console(w,ctx,str(entry.get('details',''))[:4096],tc,seq)

def inspect_json(w,ctx,data,kind):
    if kind=='marker':
        event(w,ctx[:3]+[runid(data.get('run_id'))],'watchdog_marker',data.get('testcase_no'),
              when=data.get('started_at'),info='pid='+num(data.get('pid'))+
              ' dump_recorded='+str(bool(data.get('stack_dump')))+
              ' reason_recorded='+str(bool(data.get('reason'))))
        return
    if kind=='step_zip':
        logid=str((data.get('execution_detail') or {}).get('logid','')).split('|')
        inspect_step(w,ctx[:3]+[runid(logid[0])],logid[1] if len(logid)>1 else '',data,True)
        return
    for run in data if isinstance(data,list) else [data]:
        ctx=ctx[:3]+[runid(run.get('run_id'))]
        params=run.get('run_time') or {}
        flags=[]
        for key,choices in [('zeuz_browser_driver','selenium playwright'),('zeuz_auto_teardown','true false on off yes no disable on_run_end on_run_start_and_end'),
                            ('zeuz_collect_browser_log','true false on off yes no disable')]:
            val=params.get(key)
            if isinstance(val,dict): val=val.get('subfield')
            flags.append(key+'='+(enum(val,choices.split()) if val is not None else 'unset'))
        flags.append('browser='+enum((run.get('dependency_list') or {}).get('Browser'),
            ('chrome','chromeheadless','chromium','firefox','firefoxheadless','edge','edgeheadless','safari','webkit')))
        for tc in run.get('test_cases') or []:
            t=tc.get('testcase_no')
            event(w,ctx,kind,t,info=' '.join(flags))
            for step in tc.get('steps') or []: inspect_step(w,ctx,t,step,kind=='report')
            metrics=(tc.get('execution_detail') or {}).get('metrics') or {}
            for metric in (metrics.get('node') or {}).get('actions') or []:
                event(w,ctx,'executed',t,metric.get('step_sequence'),name=metric.get('name'),
                      module=metric.get('module'),duration=metric.get('runtime'),when=metric.get('time_stamp'))

def regular(p,limit=4194304,tail=False):
    st=p.lstat()
    if not stat.S_ISREG(st.st_mode): raise ValueError()
    if st.st_size>limit and not tail:
        counts['oversize']+=1
        return b''
    with os.fdopen(os.open(str(p),os.O_RDONLY|os.O_NONBLOCK|os.O_NOFOLLOW),'rb') as f:
        if tail: f.seek(max(0,st.st_size-limit))
        return f.read(limit)

def tail_output(w,stamp,path,pid):
    for n in ('1','2'):
        try:
            fd=path/'fd'/n
            st=fd.stat()
            if not stat.S_ISREG(st.st_mode) or st.st_size<=0: continue
            key=(st.st_dev,st.st_ino)
            if outputs.get(key)==st.st_size: continue
            offset=outputs.get(key,0)
            if st.st_size<offset: offset=0
            # An independent descriptor for a regular file only. Never consume a terminal or pipe.
            with os.fdopen(os.open(str(fd),os.O_RDONLY|os.O_NONBLOCK),'rb') as f:
                s=os.fstat(f.fileno())
                if not stat.S_ISREG(s.st_mode) or key!=(s.st_dev,s.st_ino): continue
                f.seek(max(offset,st.st_size-262144))
                data=f.read(262144)
                outputs[key]=f.tell()
            console(w,[stamp,'pid-'+str(pid),'stdout_tail',''],data.decode(errors='replace'))
        except OSError: continue

def newest(root,limit,pattern):
    try:
        with os.scandir(str(root)) as entries:
            items=[(e.stat(follow_symlinks=False).st_mtime,e.name) for e in itertools.islice(entries,3000)
                   if re.fullmatch(pattern,e.name) and not e.is_symlink()]
        return [root/name for _,name in sorted(items,reverse=True)[:limit]]
    except OSError: return []

def logs(stamp,w,scan):
    for label,root in list(logroots.values()):
        items=[(root/'deploy-tc.zeuz.json','deployment'),(root/'temp_config.ini','pointer'),
               (root/'interrupted_test_case.json','marker')]
        if scan:
            for r in newest(root,8,r'(?!attachments|watchdog|initial_download_folder)[^.].*'):
                if not r.is_dir(): continue
                for folder in newest(r,3,r'session_\d+'):
                    report=folder/'execution_log_old_format.json'
                    items.append((report,'report'))
                    if not report.is_file():
                        items.extend((z,'step_zip') for z in newest(folder,3,r'.*\.zip'))
            items.extend((p,'stall') for p in newest(root/'watchdog',5,r'stall_.*\.txt|interpreter_frozen.txt'))
        for p,kind in items:
            try:
                st=p.lstat()
                if not stat.S_ISREG(st.st_mode): continue
                token=(st.st_mtime_ns,st.st_size)
                if checked.get(p)!=token:
                    pending[p]=(label,kind,token)
                    checked[p]=token
                    if kind in ('pointer','deployment','marker'): pending.move_to_end(p,last=False)
            except OSError: continue
    for _ in range(min(48,len(pending))):
        p,(label,kind,token)=pending.popitem(last=False)
        ctx=[stamp,label,kind+'@'+str(token[0]//1000000000),'']
        try:
            if kind=='stall':
                # Linux opens interpreter_frozen.txt when arming the timer.
                # Its mere existence is not evidence of a timeout.
                if p.name=='interpreter_frozen.txt':
                    if token[1]:
                        text=regular(p,262144,tail=True).decode(errors='replace')
                        if re.search(r'^Timeout \(',text,re.M):
                            event(w,ctx,'interpreter_timeout')
                        else:
                            event(w,ctx,'unverified_timer_file')
                elif token[1]:
                    pid=re.search(r'_pid(\d+)\.txt$',p.name)
                    event(w,ctx,'stall_dump',info='pid='+(num(pid[1]) if pid else ''))
                continue
            raw=regular(p)
            if not raw: continue
            if kind=='pointer':
                m=re.search(r'(?im)^steststepexeclogid\s*=\s*([^|\n]+)\|((?:TEST|TC)-\d+)\|[^|\n]+\|(\d+)',raw.decode(errors='replace'))
                if m: event(w,ctx[:3]+[runid(m[1])],'step_pointer',m[2],m[3])
            elif kind=='step_zip':
                budget=4194304
                with zipfile.ZipFile(io.BytesIO(raw)) as z:
                    for item in z.infolist():
                        if re.search(r'(^|/)json_report/\d+\.json$',item.filename) and item.file_size<=budget:
                            budget-=item.file_size
                            inspect_json(w,ctx,json.loads(z.read(item)),kind)
            else: inspect_json(w,ctx,json.loads(raw),kind)
        except Exception:
            counts['unparsed']+=1
            checked.pop(p,None)

def past(w,stamp):
    # sysstat is optional. Ask only for host memory counters in epoch time.
    tool=next((x for x in ['/usr/bin/sadf','/bin/sadf'] if Path(x).is_file()),None)
    if tool:
        for root in (Path('/var/log/sa'),Path('/var/log/sysstat')):
            for p in newest(root,7,r'sa(?:\d{2}|\d{8})'):
                try:
                    r=subprocess.run([tool,'-d','-U',str(p),'--','-r'],stdout=subprocess.PIPE,
                        stderr=subprocess.DEVNULL,timeout=4,env={'LC_ALL':'C','PATH':'/usr/bin:/bin'})
                    cols=[]
                    for line in r.stdout.decode(errors='replace').splitlines():
                        if line.startswith('#'):
                            cols=line.lstrip('# ').split(';')
                            continue
                        row=dict(zip(cols,line.split(';')))
                        if not num(row.get('timestamp')): continue
                        w['past_ram'].writerow([num(row.get(k)) for k in
                           ('timestamp','kbmemfree','kbavail','kbmemused','%memused','kbcached','kbcommit','kbdirty')])
                        counts['prior_ram_samples']+=1
                except (OSError,subprocess.TimeoutExpired): counts['sysstat_unavailable']+=1
    journal_actions(w,stamp)

journal_since=0
def journal_actions(w,stamp):
    global journal_since
    now=int(time.time())
    # Bounded journal output. Never export raw journal text or machine identifiers.
    for boot in (('0',) if journal_since else ('0','-1')):
        window=['--since=@'+str(journal_since)] if journal_since else []
        try:
            r=subprocess.run(['/usr/bin/journalctl',*window,'-b',boot,'--no-pager','-o','short-unix','-n','400',
                '--grep=watchdog. (Restarting ZeuZ Node|Could not restart in place|Not restarting)|Starting (TEST|TC)-[0-9]+, STEP-|Unable to tear down Playwright|exceeded the action_timeout|Attached Selenium compatibility bridge|systemd-oomd.*[Kk]illed|[Kk]illed .*due to memory pressure'],
                stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=5,env={'LC_ALL':'C','PATH':'/usr/bin:/bin'})
            for line in r.stdout.decode(errors='replace').splitlines():
                m=re.match(r'^(\d{9,12})\.\d+ \S+ [^\[]*\[(\d+)\]:',line)
                if not m: continue
                ctx=[stamp,'journal-pid-'+m[2],'boot'+boot+'@'+m[1],'']
                if 'due to memory pressure' in line: event(w,ctx,'pressure_kill')
                else: console(w,ctx,line)
        except (OSError,subprocess.TimeoutExpired): counts['journal_unavailable']+=1
    journal_since=now

def snapshot(stamp,w,h,known):
    table,groups={},{}
    inaccessible=0
    for path in proc.iterdir():
        if not path.name.isdigit(): continue
        raw=read(path/'stat')
        rest=raw[raw.rfind(')')+1:].split()
        if len(rest)<22 or rest[0]=='Z': continue
        name=raw[raw.find('(')+1:raw.rfind(')')]
        args=[]
        if name.lower().startswith(('python','pypy','zeuz','node','chrome','chromium','msedge',
                                    'google chrome','firefox','headless','playwright','uvicorn')):
            args=read(path/'cmdline').rstrip('\0').split('\0')
            if not args[0]: inaccessible+=1
        role=classify(name,args)
        pid=int(path.name)
        table[pid]=(int(rest[1]),rest[19],int(rest[21])*page_kib,role,
                    int(rest[11])+int(rest[12]),rest[17],rest[9],rest[0],name)
        if role=='node':
            try:
                meta=installation(path,args)
            except (OSError,ValueError,RuntimeError):
                meta=('unknown',)*5
            try:
                dirs=discover(path,args,meta[0])
                tail_output(w,stamp,path,pid)
            except Exception:
                dirs=('','')
                counts['discovery_failure']+=1
            w['nodes'].writerow([stamp,pid,rest[19],*meta,group_limits(path,groups),*dirs])
    h['unreadable_candidates']=inaccessible
    for row in groups.values(): w['limits'].writerow([stamp]+row)
    other=[]
    seen_now={}
    for pid,(parent,start,rss,role,cpu,threads,faults,state,name) in table.items():
        key,seen,owner=pid,set(),'unassigned'
        while key in table and key not in seen:
            seen.add(key)
            if table[key][3]=='node':
                owner=str(key)
                break
            key=table[key][0]
        if owner=='unassigned' and role=='other':
            category=next((x for x in ('python','java','postgres','mysql','redis','node','docker','containerd','dotnet','amazon','systemd','nginx') if name.lower().startswith(x)),'other')
            other.append((rss,pid,start,category,cpu,threads))
            continue
        path=proc/str(pid)
        mem=numbers(path/'smaps_rollup')
        status=numbers(path/'status')
        swap=mem.get('Swap',status.get('VmSwap'))
        fdcount=None
        if role in ('node','chromedriver','playwright','browser'):
            try:
                with os.scandir(str(path/'fd')) as entries:
                    fdcount=sum(1 for _ in entries)
            except OSError: pass
        original=known.get((pid,start),owner)
        seen_now[pid,start]=original
        row=[owner,role,pid,parent,start,rss,mem.get('Pss'),swap]
        w['processes'].writerow([stamp]+row+[cpu,threads,faults,state,status.get('VmHWM'),
            status.get('RssAnon'),fdcount,original])
        yield row
    known.clear()
    known.update(seen_now)
    for row in sorted(other,reverse=True)[:10]: w['other'].writerow([stamp]+list(row))
def mib(value):
    return 'NA' if value is None else str(round(value/1024,1))

def delta(a,b):
    return 'NA' if a is None or b is None else str(b-a)

def report(history):
    first,last = history[0],history[-1]
    low = min(history,key=lambda x:x[1]['available_kib'])
    h0,h1 = first[1],last[1]
    lines = ['ZeuZ Linux memory | UTC | MiB | samples {}'.format(len(history)),
             'Start {}   End {}'.format(first[0],last[0]),
             'RAM {}   Available start/min/end {}/{}/{}   Minimum at {}'.format(
                mib(h1['total_kib']),mib(h0['available_kib']),mib(low[1]['available_kib']),
                mib(h1['available_kib']),low[0]),
             'Swap total {}   Used start/end {}/{}   OOM kills during sampling {}'.format(
                mib(h1['swap_total_kib']),mib(h0['swap_used_kib']),mib(h1['swap_used_kib']),
                delta(h0['oom_kill'],h1['oom_kill'])),
             'Swap pages in/out {}/{}   Page KiB {}'.format(
                delta(h0['swap_in_pages'],h1['swap_in_pages']),
                delta(h0['swap_out_pages'],h1['swap_out_pages']),page_kib),
             'Detected ZeuZ roots start/max/end {}/{}/{}'.format(
                first[2].get('node',[0])[0],max(x[2].get('node',[0])[0] for x in history),
                last[2].get('node',[0])[0]),
             'RSS includes shared pages. PSS divides shared pages. NA means unavailable or incomplete.',
             'Unassigned includes unrelated browsers and possible leftover processes.',
             'group | count start/max/end | RSS start/max/end | PSS start/max/end']
    keys = set().union(*(x[2].keys() for x in history))
    for k in sorted(keys):
        seq = [x[2].get(k,[0]*5) for x in history]
        def triple(index):
            vals = [r[index] if index!=2 or r[0]==r[4] else None for r in seq]
            peak = max(vals) if None not in vals else None
            return '/'.join((str if index==0 else mib)(v) for v in (vals[0],peak,vals[-1]))
        lines.append('{} | {} | {} | {}'.format(k,triple(0),triple(1),triple(2)))
    lines.append('UTC | available | ZeuZ tree RSS | driver RSS | browser+renderer+helper RSS | unassigned RSS | full PSI avg10 %')
    for i in sorted({round(j*(len(history)-1)/10) for j in range(11)} | {history.index(low)}):
        stamp,h,g = history[i]
        def rss(*names):
            return mib(sum(g.get(n,[0,0])[1] for n in names))
        lines.append(' | '.join([stamp,mib(h['available_kib']),rss('all_nodes'),rss('chromedriver'),
                      rss('browser','renderer','helper'),rss('unassigned'),h['full_avg10'] or 'NA']))
    if 'browser' not in keys and 'node' in keys:
        lines.append('No attached browser was observed. The nodes may have been idle or using remote browsers.')
    if 'node' not in keys:
        lines.append('No node_cli processes detected. Check user permissions, launcher and container visibility.')
    return '\n'.join(lines)+'\n'

def oom_history():
    # Keep evidence from earlier reads if the journal rotates during the capture.
    results=[]
    for boot in ('0','-1'):
        cmd=['/usr/bin/journalctl','--no-pager','-b',boot,'-o','short-unix','-n']
        def journal(options):
            try:
                r=subprocess.run(cmd+options,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=6,
                                 env={'LC_ALL':'C','PATH':'/usr/bin:/bin'})
                if r.returncode==0: return r.stdout.decode(errors='replace').splitlines()
            except (OSError,subprocess.TimeoutExpired): pass
            return []
        end=journal(['1'])
        if end:
            m=re.match(r'^(\d{9,12})\.',end[-1])
            if m: results.append([boot,m[1],'','last_visible_entry','',''])
        lines=journal(['120','-k','--grep=Killed process|oom-kill:|invoked oom-killer|Out of memory:|Kernel panic|[Ww]atchdog:.*lockup'])
        for line in lines:
            stamp=re.match(r'^(\d{9,12})\.',line)
            if not stamp: continue
            match=re.search(r'Killed process (\d+) \(([^)]*)\)',line,re.I)
            scope='cgroup' if 'memory cgroup' in line.lower() or 'CONSTRAINT_MEMCG' in line else ('host' if 'global_oom' in line else '')
            if match:
                name=match[2].lower()
                category=next((x for x in ('chromedriver','chrome','chromium','python','node','firefox','msedge','java') if name.startswith(x)),'other')
                rss=re.search(r'anon-rss:(\d+)kB',line)
                results.append([boot,stamp[1],match[1],'killed_'+category,rss[1] if rss else '',scope])
            else:
                kind='kernel_panic' if 'Kernel panic' in line else 'lockup' if 'lockup' in line else 'oom_signal'
                results.append([boot,stamp[1],'',kind,'',scope])
        if not lines: results.append([boot,'','','no_visible_match' if end else 'journal_unavailable','',''])
    kernel_records.update(map(tuple,results))
    with open('oom.csv','w',newline='') as f:
        writer=csv.writer(f)
        writer.writerow(['boot_relative','unix_time','pid','category_or_status','anon_rss_kib','scope'])
        writer.writerows(sorted(kernel_records))
kernel_records=set()

def publish(history,files,status,issues):
    for f in files.values(): f.flush()
    summary=report(history) if history else 'No completed samples yet.\n'
    summary+='Status: {} | vCPUs {} | ticks/s {} | elevated {} | kernel {}\n'.format(
        status,os.cpu_count(),ticks,os.getuid()==0,os.uname().release.split('-')[0])
    summary+='Sampling issues by type: {}\n'.format(issues)
    summary+=('Node counts are local processes, not server connection status.\n'
              'nodes.csv flags describe files on disk and do not prove runtime settings.\n'
              'limits.csv uses bytes. Follow parent IDs for shared limits. Empty fields mean unavailable.\n'
              'oom.csv covers visible recent kernel entries from this and the previous boot.\n'
              'other.csv lists the ten largest unrelated processes per sample with generic names.\n')
    if history:
        summary+='Maximum unreadable process candidates: {}\n'.format(max(x[1]['unreadable_candidates'] for x in history))
    summary+='Kernel OOM victims visible: {} | scope is blank when unknown.\n'.format(sum(x[3].startswith('killed_') for x in kernel_records))
    summary+='ZeuZ evidence: '+str(dict(counts))+'\n'
    summary+=('events.csv: observed_utc is collection time. Evidence suffix @ is file mtime or journal time in epoch seconds.\n'
              'dataset = configured, started = start marker, executed = action timing in report. Repeated evidence can overlap.\n'
              'Reported times use the node clock. Step memory reflects the whole host. A watchdog marker alone does not prove a crash.\n'
              'past_ram.csv requires sysstat. Missing records cannot rule out a prior OOM.\n')
    Path('summary.tmp').write_text(summary)
    os.replace('summary.tmp','summary.txt')
    with open('directories.tmp','w') as f:
        for k,v in installs.items(): print(k,repr(v),file=f)
    os.replace('directories.tmp','LOCAL-directories.txt')
    # The archive is strictly allowlisted. Keep the directory map on the host.
    with zipfile.ZipFile('report.tmp','w',zipfile.ZIP_DEFLATED if zipfile.zlib else zipfile.ZIP_STORED) as z:
        for name in ['summary.txt','oom.csv']+[k+'.csv' for k in files]:
            if Path(name).is_file(): z.write(name)
    for name in ('LOCAL-directories.txt','report.tmp','summary.txt'):
        if owner_uid!=os.getuid(): os.chown(name,owner_uid,-1)
    os.replace('report.tmp','report.zip')

def main():
    parser=argparse.ArgumentParser(prog='zeuz-memory.sh')
    parser.add_argument('minutes',nargs='?',type=int,default=60)
    parser.add_argument('interval',nargs='?',type=int,default=15)
    parser.add_argument('--foreground',action='store_true')
    args=parser.parse_args()
    if args.minutes<0 or args.interval<2:
        parser.error('Use nonnegative minutes and an interval of at least 2 seconds.')
    if 'MemAvailable' not in numbers(proc/'meminfo'):
        parser.error('Linux /proc with MemAvailable is required.')
    try:
        out=Path(tempfile.mkdtemp(prefix='zeuz-memory-',dir=os.getcwd()))
    except OSError:
        out=Path(tempfile.mkdtemp(prefix='zeuz-memory-',dir='/var/tmp'))
    os.chdir(str(out))
    if owner_uid!=os.getuid(): os.chmod('.',0o755)
    stop=False
    def finish(*_):
        nonlocal stop
        stop=True
    signal.signal(signal.SIGHUP,signal.SIG_IGN)
    for sig in (signal.SIGINT,signal.SIGTERM): signal.signal(sig,finish)
    history,issues,known=[],{},{}
    deadline=time.monotonic()+args.minutes*60
    headers={
      'host':['utc']+list(host())+['unreadable_candidates'],
      'processes':'utc node_pid role pid parent_pid start_ticks rss_kib pss_kib swap_kib cpu_ticks threads major_faults state high_water_kib anon_kib fd_count first_owner_pid'.split(),
      'nodes':'utc pid start_ticks installation git_head step_log_drain pw_capabilities page_cleanup_guard limit_id default_logs custom_logs'.split(),
      'events':'observed_utc source evidence run_alias kind test_case step action_index action module reported_time runtime_s safe_flags'.split(),
      'past_ram':'epoch_s free_kib available_kib used_kib used_pct cached_kib committed_kib dirty_kib'.split(),
      'limits':'utc id parent_id memory_bytes max_bytes high_bytes swap_bytes high_events max_events oom_events oom_kills v1_failcnt pids pids_max'.split(),
      'other':'utc rss_kib pid start_ticks category cpu_ticks threads'.split()}
    files={k:open(k+'.csv','w',newline='') for k in headers}
    writers={k:csv.writer(f) for k,f in files.items()}
    for k,header in headers.items(): writers[k].writerow(header)
    def sample():
        stamp=datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
        h=host()
        groups={}
        for owner,role,_,_,_,rss,pss,swap in snapshot(stamp,writers,h,known):
            keys=['unassigned'] if owner=='unassigned' else ['all_nodes',role,'tree-'+owner]
            for k in keys:
                v=groups.setdefault(k,[0]*len(fields))
                for i,n in enumerate((1,rss,pss or 0,swap or 0,int(pss is not None))): v[i]+=n
        writers['host'].writerow([stamp]+[h[k] for k in headers['host'][1:]])
        history.append((stamp,h,groups))
        if len(history)>1:
            logs(stamp,writers,len(history)<=2 or len(history)%4==0)
        for f in files.values(): f.flush()
        print(stamp,'nodes',groups.get('node',[0])[0],'available MiB',mib(h['available_kib']),flush=True)
    print('Share only:',out/'report.zip',flush=True)
    sample()
    publish(history,files,'sampling',issues)
    if not args.foreground:
        ready,notify=os.pipe()
        child=os.fork()
        if child:
            os.close(notify)
            if not os.read(ready,1):
                raise SystemExit('Could not detach. The initial ZIP is still available.')
            os.close(ready)
            print('Background collector PID',child,'| minutes',args.minutes or 'until stopped',
                  '| interval',args.interval,'seconds. You can disconnect.',flush=True)
            os._exit(0)
        os.close(ready)
        os.setsid()
        with open(os.devnull,'rb') as dev,open('progress.log','a') as log:
            os.dup2(dev.fileno(),0)
            os.dup2(log.fileno(),1)
            os.dup2(log.fileno(),2)
        os.write(notify,b'1')
        os.close(notify)
    def record(exc):
        k=type(exc).__name__
        issues[k]=issues.get(k,0)+1
    status='interrupted'
    try:
        try:
            logs(history[0][0],writers,True)
            oom_history()
            publish(history,files,'sampling',issues)
            past(writers,history[0][0])
            publish(history,files,'sampling',issues)
        except Exception as exc: record(exc)
        checkpoint=time.monotonic()
        while not stop:
            target=time.monotonic()+args.interval
            if args.minutes: target=min(target,deadline)
            while not stop and time.monotonic()<target:
                time.sleep(max(0,min(.5,target-time.monotonic())))
            if stop: break
            try:
                if os.statvfs('.').f_bavail*os.statvfs('.').f_frsize<64*1024**2:
                    status='stopped for low disk space'
                    break
                sample()
                if time.monotonic()-checkpoint>=120:
                    journal_actions(writers,history[-1][0])
                    publish(history,files,'sampling',issues)
                    checkpoint=time.monotonic()
            except Exception as exc: record(exc)
            if args.minutes and time.monotonic()>=deadline:
                status='completed'
                break
        try:
            logs(history[-1][0],writers,True)
            journal_actions(writers,history[-1][0])
            oom_history()
        except Exception as exc: record(exc)
    finally:
        publish(history,files,status,issues)
        for f in files.values(): f.close()
        print('Finished:',out/'report.zip',flush=True)
if __name__=='__main__':
    main()
PY
