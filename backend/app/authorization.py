from fastapi import HTTPException
MANAGEMENT=('MANAGER','LOCATION_ADMIN')

def is_admin(actor):return actor['role'] in MANAGEMENT

def clause(actor,column):
    if actor['role']=='MANAGER':return 'TRUE',()
    if actor['role']=='LOCATION_ADMIN' and actor.get('branch_id'):
        return column+'=%s',(actor['branch_id'],)
    return 'FALSE',()

def employee_scope(conn,actor,employee_id):
    row=conn.execute('SELECT id,name,home_branch,role,branch_id FROM employees WHERE id=%s',(employee_id,)).fetchone()
    if not row or not (actor['role']=='MANAGER' or actor['role']=='LOCATION_ADMIN' and actor.get('branch_id') is not None and actor['branch_id']==row['branch_id'] or actor['id']==row['id']):
        raise HTTPException(404,'Employee unavailable')
    return row

def require_branch(conn,branch_id):
    if not branch_id or not conn.execute('SELECT id FROM branches WHERE id=%s AND active FOR SHARE',(branch_id,)).fetchone():
        raise HTTPException(422,'Choose an active Manager-created branch')
    return branch_id


def call_branch_sql(alias='c'):
    return f"""COALESCE({alias}.branch_id,(SELECT min(e.branch_id::text)::uuid
      FROM assignments ba JOIN employees e ON e.id=ba.engineer_id WHERE ba.call_id={alias}.id
      HAVING count(DISTINCT e.branch_id)=1 AND count(*) FILTER(WHERE e.branch_id IS NULL)=0))"""
