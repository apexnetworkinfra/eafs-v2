"""Offline production preflight. Never prints values or contacts services."""
import base64,ipaddress,os,re,stat,sys
from pathlib import Path
from urllib.parse import urlsplit,unquote

class PreflightError(ValueError):pass

def validate(path):
    path=Path(path);values={}
    for line in path.read_text(encoding='utf-8').splitlines():
        line=line.strip()
        if not line or line.startswith('#'):continue
        key,separator,value=line.partition('=')
        if not separator or not re.fullmatch('[A-Z_][A-Z_0-9]*',key) or key in values:raise PreflightError('Invalid or duplicate environment name')
        value=value.strip()
        if len(value)>=2 and value[0]==value[-1] and value[0] in ('"',"'"):value=value[1:-1]
        if not value or value.startswith('__') or '$' in value:raise PreflightError('Missing value, placeholder or unsupported interpolation: '+key)
        values[key]=value
    template=Path(__file__).with_name('production.env.example').read_text(encoding='utf-8');required=set(re.findall(r'^([A-Z_][A-Z_0-9]*)=',template,re.M))
    if not required<=values.keys():raise PreflightError('Missing required environment names')
    if values['PUBLIC_API_HOST']!='workforce.anstaacademy.online':raise PreflightError('PUBLIC_API_HOST differs from the reviewed Caddy site')
    subnet=ipaddress.ip_network(values['INGRESS_SUBNET'],strict=True)
    private=[ipaddress.ip_network(v) for v in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16')]
    if subnet.version!=4 or subnet.prefixlen>29 or not any(subnet.subnet_of(n) for n in private):raise PreflightError('INGRESS_SUBNET must be a reviewed RFC1918 IPv4 subnet with at least8 addresses')
    proxy=ipaddress.ip_address(values['CADDY_INGRESS_IP']);api=ipaddress.ip_address(values['API_INGRESS_IP'])
    forbidden={subnet.network_address,subnet.broadcast_address,subnet.network_address+1}
    if proxy==api or any(v not in subnet or v in forbidden for v in (proxy,api)):raise PreflightError('Invalid or conflicting ingress addresses')
    if not re.fullmatch('[A-Z][A-Z0-9_-]{0,11}',values['EMPLOYEE_ID_PREFIX']):raise PreflightError('EMPLOYEE_ID_PREFIX format invalid')
    try:
        key=base64.b64decode(values['JOINING_DATA_KEY'],altchars=b'-_',validate=True)
        if len(key)!=32:raise PreflightError()
    except ValueError:raise PreflightError('JOINING_DATA_KEY must encode32 bytes') from None
    from zoneinfo import ZoneInfo
    for name in ('ATTENDANCE_TIMEZONE','ORGANIZATION_TIMEZONE','DASHBOARD_TIMEZONE'):
        try:ZoneInfo(values[name])
        except (ValueError,KeyError):raise PreflightError('Invalid timezone name: '+name) from None
    secrets=Path(values['SECRETS_DIR'])
    if not secrets.is_absolute():raise PreflightError('SECRETS_DIR must be absolute')
    for name,role,file in [('DATABASE_URL','workforce_runtime','runtime_password'),('MIGRATION_DATABASE_URL','workforce_migrator','migrator_password')]:
        try:
            url=urlsplit(values[name]);password=unquote(url.password or '')
            if url.scheme not in ('postgres','postgresql') or url.hostname!='db' or url.port not in (None,5432) or unquote(url.username or '')!=role or unquote(url.path.lstrip('/'))!=values['POSTGRES_DB'] or url.query:raise PreflightError()
            stored=(secrets/file).read_text(encoding='utf-8').rstrip('\r\n')
            if len(stored)<24 or '\n' in stored or password!=stored:raise PreflightError()
        except (ValueError,OSError):raise PreflightError('Invalid DSN/secret mapping: '+name) from None
    admin=(secrets/'postgres_admin_password').read_text(encoding='utf-8').rstrip('\r\n')
    runtime=(secrets/'runtime_password').read_text(encoding='utf-8').rstrip('\r\n');migrator=(secrets/'migrator_password').read_text(encoding='utf-8').rstrip('\r\n')
    if len(admin)<24 or len({admin,runtime,migrator})!=3:raise PreflightError('Three distinct strong database secrets required')
    if os.name=='posix':
        for p in [path,secrets,*[secrets/n for n in ('postgres_admin_password','migrator_password','runtime_password')]]:
            if stat.S_IMODE(p.stat().st_mode)&0o077:raise PreflightError('Private environment/secret permissions must deny group/other access')
    if values['POSTGRES_USER'] in ('workforce_owner','workforce_migrator','workforce_runtime'):raise PreflightError('Bootstrap database admin must be separate')
    return {'environment_names_checked':len(values),'status':'passed','network_overlap_with_VPS':'MUST STILL BE CHECKED','values_printed':False}

if __name__=='__main__':
    try:print(validate(sys.argv[1] if len(sys.argv)>1 else '.env.production'))
    except Exception as error:
        # Errors identify fields only; never serialize a DSN, password or key.
        if isinstance(error,PreflightError):print('Preflight failed: '+str(error),file=sys.stderr)
        else:print('Preflight failed: check private file access and configuration',file=sys.stderr)
        raise SystemExit(1)
