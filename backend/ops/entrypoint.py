"""Private default permissions for new runtime files; no migrations or seeding."""
import os,sys
if __name__=='__main__':
    os.umask(0o077)
    if len(sys.argv)<2:raise SystemExit('An explicit runtime command is required')
    os.execvp(sys.argv[1],sys.argv[1:])
