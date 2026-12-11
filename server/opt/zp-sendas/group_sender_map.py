#!/usr/bin/env python3
"""Loopback-only Postfix TCP lookup map, restricted to Administracja/Magda.

No positive membership cache: every sender map lookup consults Directory.
OAuth tokens alone are cached. API outages return 400 (temporary lookup error).
The eight existing employee mappings remain in a separate, unchanged hash map.
"""
import json
import socketserver
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

SCOPE = 'https://www.googleapis.com/auth/admin.directory.group.member.readonly'
import site_config
GROUP = site_config.GROUP_SENDER
GROUP_ID = '0111kx3o4d52liy'
MEMBER = 'magdakowarchol@gmail.com'


def request_json(url, data=None, headers=None, timeout=4):
    req = urllib.request.Request(url, data=data, headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return json.load(response)


class KeylessDirectory:
    def __init__(self, signer, subject, fetch=request_json, clock=time.time):
        if signer != 'zp-group-membership@zdrowa-polska-email-signatures.iam.gserviceaccount.com':
            raise ValueError('Unexpected signing identity')
        if subject != 'dhyk@zdrowapolskagroup.pl':
            raise ValueError('Unexpected Workspace subject')
        self.signer, self.subject, self.fetch, self.clock = signer, subject, fetch, clock
        self._token, self._expiry = None, 0
        self._lock = threading.Lock()

    def token(self):
        with self._lock:
            now = int(self.clock())
            if self._token and self._expiry > now + 90:
                return self._token
            identity = self.fetch(
                'http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/token',
                headers={'Metadata-Flavor': 'Google'})
            claims = {'iss': self.signer, 'sub': self.subject, 'scope': SCOPE,
                      'aud': 'https://oauth2.googleapis.com/token', 'iat': now, 'exp': now + 600}
            signed = self.fetch(
                'https://iamcredentials.googleapis.com/v1/projects/-/serviceAccounts/' + self.signer + ':signJwt',
                data=json.dumps({'payload': json.dumps(claims)}).encode(),
                headers={'Authorization': 'Bearer ' + identity['access_token'],
                         'Content-Type': 'application/json'})
            result = self.fetch('https://oauth2.googleapis.com/token',
                data=urllib.parse.urlencode({'grant_type': 'urn:ietf:params:oauth:grant-type:jwt-bearer',
                                             'assertion': signed['signedJwt']}).encode(),
                headers={'Content-Type': 'application/x-www-form-urlencoded'})
            self._token = result['access_token']
            self._expiry = now + min(int(result['expires_in']), 600)
            return self._token

    def active_member(self):
        url = ('https://admin.googleapis.com/admin/directory/v1/groups/' + GROUP_ID
               + '/members/' + urllib.parse.quote(MEMBER, safe=''))
        token = self.token()
        try:
            member = self.fetch(url, headers={'Authorization': 'Bearer ' + token})
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return False
            raise
        # Do not accept nested groups, unknown states or an unexpected identity.
        return (member.get('email', '').lower() == MEMBER
                and member.get('type') == 'USER'
                and member.get('status') == 'ACTIVE'
                and member.get('role') in ('MEMBER', 'MANAGER', 'OWNER'))


class SenderMap:
    def __init__(self, directory):
        self.directory = directory

    def lookup(self, address):
        if address.lower() != GROUP:
            return '500 Not found'
        try:
            return ('200 ' + MEMBER) if self.directory.active_member() else '500 Not found'
        except Exception:
            # No credential material, API response body or message data in logs.
            return '400 Membership verification temporarily unavailable'

    def line(self, line):
        if not line.startswith(b'get ') or len(line) > 1024:
            return '400 Invalid lookup'
        try:
            key = urllib.parse.unquote_to_bytes(line[4:].rstrip(b'\r\n')).decode('ascii')
        except (UnicodeError, ValueError):
            return '500 Not found'
        if any(c in key for c in '\r\n\x00\t '):
            return '500 Not found'
        return self.lookup(key)


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        self.connection.settimeout(15)
        while True:
            line = self.rfile.readline(1025)
            if not line:
                return
            self.wfile.write((self.server.sender_map.line(line) + '\n').encode('ascii'))
            self.wfile.flush()
            if len(line) > 1024:
                return


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


if __name__ == '__main__':
    cfg = json.loads(Path('/opt/zp-sendas/group-membership.json').read_text())
    directory = KeylessDirectory(cfg['signer'], cfg['subject'])
    with Server(('127.0.0.1', 10031), Handler) as server:
        server.sender_map = SenderMap(directory)
        server.serve_forever()
