import argparse
import getpass
from .db import database
from .identity import lock_identity
from .schemas import EmployeeCreate
from .security import hasher, audit

def bootstrap(email, name, password):
    body=EmployeeCreate(email=email,name=name,password=password,role="MANAGER")
    with database() as conn:
        lock_identity(conn)
        if conn.execute("SELECT id FROM employees WHERE role='MANAGER' AND active LIMIT 1").fetchone():
            raise RuntimeError("An active admin already exists. Use authenticated employee management.")
        row=conn.execute("INSERT INTO employees(email,name,password_hash,role) VALUES (%s,%s,%s,'MANAGER') RETURNING id", (body.email,body.name,hasher.hash(body.password))).fetchone()
        audit(conn,row["id"],"ADMIN_BOOTSTRAPPED",row["id"])
        return str(row["id"])

if __name__ == "__main__":
    parser=argparse.ArgumentParser(description="Create the first admin; password is prompted, never stored in source")
    parser.add_argument("--email", required=True)
    parser.add_argument("--name", required=True)
    args=parser.parse_args()
    password=getpass.getpass("Password (12-128 characters): ")
    if password != getpass.getpass("Confirm password: "):
        raise SystemExit("Passwords do not match")
    print("Created admin",bootstrap(args.email,args.name,password))
