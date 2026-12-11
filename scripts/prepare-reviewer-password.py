#!/usr/bin/env python3
"""Make a salted verifier without writing or printing the reviewer password."""
import getpass
import secrets
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from control_plane.reviewer import verifier

password=getpass.getpass('Dedicated reviewer password (24+ characters): ')
if len(password)<24 or len(password)>256:
    raise SystemExit('Use a unique password of 24–256 characters.')
if password!=getpass.getpass('Confirm reviewer password: '):
    raise SystemExit('Passwords did not match.')
salt=secrets.token_hex(16)
print('WONDERFRAMED_REVIEW_PASSWORD_HASH='+salt+':'+verifier(password,salt))
