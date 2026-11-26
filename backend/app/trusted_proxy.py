"""Single trusted Caddy hop. Uvicorn proxy rewriting MUST remain disabled."""
import ipaddress,os
from starlette.responses import JSONResponse

def address(value):
    parsed=ipaddress.ip_address(value)
    return str(parsed.ipv4_mapped or parsed) if isinstance(parsed,ipaddress.IPv6Address) else str(parsed)

class TrustedProxyMiddleware:
    def __init__(self,app):
        self.app=app
        raw=os.environ.get('TRUSTED_PROXY_IPS','').strip()
        try:self.trusted=frozenset(address(v.strip()) for v in raw.split(',') if v.strip())
        except ValueError:raise RuntimeError('TRUSTED_PROXY_IPS must contain exact IP addresses, never wildcards or networks') from None
        self.required=os.environ.get('REQUIRE_TRUSTED_PROXY','0').lower() in ('1','true')
        self.host=os.environ.get('PUBLIC_API_HOST','').lower().strip()
        if self.required and (not self.trusted or not self.host):raise RuntimeError('Production proxy IP and public host are required')
    async def __call__(self,scope,receive,send):
        if scope['type']!='http':return await self.app(scope,receive,send)
        raw_peer=(scope.get('client') or ('unknown',0))[0]
        try:peer=address(raw_peer)
        except ValueError:peer=raw_peer
        headers={}
        for key,value in scope.get('headers',[]):headers.setdefault(key.lower(),[]).append(value.decode('latin1'))
        if peer not in self.trusted:
            local_health=peer in ('127.0.0.1','::1') and scope.get('path') in ('/health/live','/health/ready')
            if self.required and not local_health:return await JSONResponse({'detail':'Trusted reverse proxy required'},status_code=403)(scope,receive,send)
            # Ignore every forwarded header from an untrusted transport peer.
            return await self.app(scope,receive,send)
        values=headers.get(b'x-forwarded-for',[]);proto=headers.get(b'x-forwarded-proto',[])
        try:
            if len(values)!=1 or len(proto)!=1 or proto[0] not in ('https','http'):raise ValueError()
            client=address(values[0].strip()) # chains, ports and malformed IPs fail closed
            if self.required and proto[0]!='https':raise ValueError()
            hosts=headers.get(b'host',[])
            if self.host and (len(hosts)!=1 or hosts[0].lower() not in (self.host,self.host+':443')):raise ValueError()
        except ValueError:return await JSONResponse({'detail':'Invalid trusted proxy headers'},status_code=400)(scope,receive,send)
        forwarded=dict(scope);forwarded['client']=(client,0);forwarded['scheme']=proto[0]
        return await self.app(forwarded,receive,send)
