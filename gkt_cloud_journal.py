
import json
from portfolio_ledger_v1 import need,enc,clone,digest
TABLE='public.equity_v1b_gkt_journal'
def connect(password):
    import psycopg
    from pathlib import Path
    need(isinstance(password,str) and bool(password),'Missing dashboard credential')
    ca=Path('/etc/ssl/certs/ca-certificates.crt')
    if not ca.is_file():
        import certifi
        ca=Path(certifi.where())
    need(ca.is_file() and ca.stat().st_size>0,'Trusted CA bundle unavailable')
    c=psycopg.connect(host='ep-young-snow-bmlgvtuy.c-18.us-east-1.aws.neon.tech',
        port=5432,dbname='neondb',user='equity_v1b_dashboard',password=password,
        connect_timeout=15,sslmode='verify-full',sslrootcert=str(ca),
        channel_binding='require',gssencmode='disable')
    try:
        need(c.pgconn.ssl_in_use is True,'Client TLS not verified')
        # Inspect libpq connection identity without issuing SQL before SET TRANSACTION.
        need(c.info.dbname=='neondb' and c.info.user=='equity_v1b_dashboard'
             and c.info.host=='ep-young-snow-bmlgvtuy.c-18.us-east-1.aws.neon.tech',
             'Unexpected dashboard connection identity')
        return c
    except BaseException:
        c.close()
        raise
def scan(c,validator,reducer=None):
    prior=''; old=None; last=None
    for i,(rev,eid,event,body,parent,checksum) in enumerate(c.execute('SELECT revision,event_id,event,state,parent,checksum FROM '+TABLE+' ORDER BY revision')):
        need(rev==i and parent==prior and checksum==digest(rev,eid,event,body,parent),'Journal integrity failure')
        e=json.loads(event); s=json.loads(body); validator(s)
        need(e['Id']==eid,'Journal event ID mismatch')
        if i==0: need(eid=='GENESIS' and s['Actual_Funded_Capital_USD']==0 and s['Practical'] is None,'Invalid genesis'); need(checksum=='341443cafd8c277517307bd145fef945dda10d746903a464f7ea95acbff12d1a','Unexpected genesis fingerprint')
        elif reducer is not None: need(enc(reducer(clone(old),clone(e)))==body,'Replay mismatch')
        old=s; prior=checksum; last=(rev,s,checksum)
    need(last is not None,'Empty journal'); return last
def read_cloud(dsn,validator,reducer=None):
    with connect(dsn) as c:
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
        return scan(c,validator,reducer)
