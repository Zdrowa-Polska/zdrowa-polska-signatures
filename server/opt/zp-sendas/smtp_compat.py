"""Drop-in replacement for the removed smtpd/asyncore pair (Python 3.12+).

Keeps the old contract used by our filters:
    class MyServer(SMTPServer):
        def process_message(self, peer, mailfrom, rcpttos, data, **kwargs):
            return None            # -> 250 OK
            return '451 ...'       # -> that SMTP reply
    MyServer(('127.0.0.1', 10027), None, data_size_limit=...)
    loop()

Backed by aiosmtpd. Messages are processed one at a time (like asyncore did),
in a worker thread so slow reinjection never blocks the SMTP dialogue.
"""
import asyncio
import concurrent.futures
import signal

from aiosmtpd.smtp import SMTP

_SERVERS = []


class _SMTP(SMTP):
    # stdlib smtpd accepted any DATA line length; Postfix content_filter output
    # and some clients exceed RFC's 1000 octets. Keep the old, permissive behaviour.
    line_length_limit = 1_000_000
_WORKER = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix='zp-smtp')


class SMTPServer:
    def __init__(self, localaddr, remoteaddr=None, data_size_limit=33554432, **_ignored):
        self.localaddr = localaddr
        self.data_size_limit = data_size_limit
        _SERVERS.append(self)

    def process_message(self, peer, mailfrom, rcpttos, data, **kwargs):
        raise NotImplementedError


class _Handler:
    def __init__(self, server):
        self.server = server

    async def handle_DATA(self, server, session, envelope):
        data = envelope.original_content
        if data is None:
            data = envelope.content
        if isinstance(data, str):
            data = data.encode('utf-8', 'surrogateescape')
        call = lambda: self.server.process_message(
            session.peer, envelope.mail_from or '', list(envelope.rcpt_tos), data)
        try:
            result = await asyncio.get_running_loop().run_in_executor(_WORKER, call)
        except Exception as error:  # never drop mail: ask the client to retry
            print('SMTP_COMPAT_ERROR ' + type(error).__name__ + ': ' + str(error)[:200], flush=True)
            return '451 4.3.0 Temporary processing failure'
        return result or '250 OK'


def loop():
    async def main():
        aloop = asyncio.get_running_loop()
        for srv in _SERVERS:
            host, port = srv.localaddr
            await aloop.create_server(
                lambda srv=srv: _SMTP(_Handler(srv), data_size_limit=srv.data_size_limit,
                                     hostname='zp-signature-gateway', decode_data=False),
                host, port)
        stop = asyncio.Event()
        for sig in (signal.SIGTERM, signal.SIGINT):
            aloop.add_signal_handler(sig, stop.set)
        await stop.wait()
    asyncio.run(main())
