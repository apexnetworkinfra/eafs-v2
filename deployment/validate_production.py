"""Static syntax/policy checks only; never contacts Docker, DB or the VPS."""
import ast,ipaddress,re,sys,json
from pathlib import Path
import yaml
ROOT=Path(__file__).resolve().parents[1]

def validate():
    path=ROOT/'compose.production.yaml';c=yaml.safe_load(path.read_text(encoding='utf-8'));services=c['services']
    assert set(services)=={'db','api','delivery','reminders','migrate','manager'}
    assert c['name']=='grazetech-workforce'
    assert all(not s.get('ports') and not s.get('privileged') and s.get('network_mode')!='host' for s in services.values())
    assert c['networks']['private']['internal'] is True
    assert c['networks']['ingress']['external'] is True
    assert all('shared_web' not in s.get('networks',{}) for s in services.values())
    assert 'ingress' in services['api']['networks'] and 'ingress' not in services['db']['networks']
    assert all('ingress' not in services[n]['networks'] for n in ('delivery','reminders','migrate','manager'))
    assert services['delivery']['environment']['EMAIL_ADAPTER']=='test'
    assert not any(k.startswith('SMTP_') for k in services['delivery']['environment'])
    assert services['api']['environment']['REQUIRE_TRUSTED_PROXY']=='1'
    assert services['api']['environment']['TRUSTED_PROXY_IPS']=='${CADDY_INGRESS_IP:?Set exact Caddy ingress IP}'
    assert services['api']['environment']['BRANCH_TRANSFERS_ENABLED']=='0'
    assert services['api']['environment']['DASHBOARD_DATASET']==''
    for name in ('db','api','delivery','reminders'):
        s=services[name];assert s['restart']=='unless-stopped' and s['healthcheck'] and s['logging']['options']['max-file']=='3';assert s['mem_limit'] and s['cpus']
    for name in ('migrate','manager'):assert services[name]['profiles']==['tools'] and services[name]['restart']=='no'
    docker=(ROOT/'backend/Dockerfile.production').read_text();assert 'USER 10001:10001' in docker and '--no-proxy-headers' in docker and 'app.migrate' not in docker
    assert 'app.migrate' not in str(services['api'].get('command',''))
    assert 'app.migrate' not in str(services['delivery'].get('command',''))
    template=(ROOT/'deployment/production.env.example').read_text();names=set(re.findall(r'^([A-Z_][A-Z_0-9]*)=',template,re.M))
    for line in template.splitlines():
        if line and not line.startswith('#'):assert re.fullmatch(r'[A-Z_][A-Z_0-9]*=__[A-Za-z0-9_]+__',line), 'Template must contain placeholders only'
    used=set(re.findall(r'\$\{([A-Z_][A-Z_0-9]*)',path.read_text()));assert used<=names,used-names
    for p in [*(ROOT/'backend/app').glob('*.py'),*(ROOT/'backend/ops').glob('*.py')]:ast.parse(p.read_text(encoding='utf-8'),feature_version=(3,12))
    for p in (ROOT/'deployment').rglob('*.sh'):assert b'\r' not in p.read_bytes(), 'Linux scripts require LF'
    caddy=(ROOT/'deployment/caddy/workforce.caddy').read_text();assert 'shared_web' not in caddy and 'file_server' not in caddy and 'X-Forwarded-For {http.request.remote.host}' in caddy
    assert len(list((ROOT/'backend/migrations').glob('*.sql')))==18
    return {'yaml_syntax':'passed','deployment_policy_checks':'passed','python_3_12_syntax':'passed','linux_script_line_endings':'passed','container_execution':'NOT RUN','docker_compose_config':'NOT RUN: local Docker CLI unavailable','caddy_validate':'NOT RUN: existing VPS Caddy not contacted','secret_values_printed':False}
if __name__=='__main__':print(json.dumps(validate(),indent=2))
