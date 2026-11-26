import sys,time
from pathlib import Path
from urllib.request import urlopen

def healthy(kind):
    if kind=='api':
        for path in ('live','ready'):
            with urlopen('http://127.0.0.1:8000/health/'+path,timeout=3) as response:
                if response.status!=200:return False
        return True
    p=Path('/tmp/'+kind+'-heartbeat')
    return p.is_file() and time.time()-p.stat().st_mtime<(180 if kind=='reminders' else 120)
if __name__=='__main__':
    try:raise SystemExit(0 if healthy(sys.argv[1]) else 1)
    except (OSError,ValueError):raise SystemExit(1)
