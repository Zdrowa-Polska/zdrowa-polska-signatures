"""Narrow group branch for the existing before-queue SMTP filter.

The authenticated principal is enforced by Postfix sender_login_maps. This
module rechecks membership at DATA, then retains the user's existing body and
signature. It does not invent an employee signature for a group address.
"""
import socket
from group_sender_map import GROUP, MEMBER


def membership_lookup():
    with socket.create_connection(('127.0.0.1', 10031), timeout=15) as conn:
        conn.sendall(('get ' + GROUP + '\n').encode('ascii'))
        return conn.makefile('rb').readline(1025).decode('ascii').strip()


def handle(msg, mailfrom, rcpts, normalize_sender, reinject, serialize,
           lookup=membership_lookup):
    try:
        result = lookup()
    except Exception:
        return '451 4.3.0 Group membership verification temporarily unavailable'
    if result == '500 Not found':
        return '550 5.7.1 Sender is no longer an authorized group member'
    if result != '200 ' + MEMBER:
        return '451 4.3.0 Group membership verification temporarily unavailable'
    normalize_sender(msg, GROUP)
    reinject(mailfrom, rcpts, serialize(msg))
    return None
