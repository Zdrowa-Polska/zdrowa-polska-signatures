#!/usr/bin/env python3

import json
import smtplib
import sys
sys.path.insert(0, "/opt/zp-sendas")
import gateway_safety
import signature_optout
import submission_filter as employee_signature_tools
from email import policy
from email.parser import BytesParser
from email.utils import parseaddr
from html import escape
from urllib.parse import quote
from aiosmtpd.controller import Controller

CONFIG = "/opt/zp-signature-gateway/signatures.json"
REINJECT_HOST = "127.0.0.1"
REINJECT_PORT = 10026


def load_signatures():
    with open(CONFIG, "r", encoding="utf-8") as f:
        return json.load(f)


def plain_signature(d):
    return (
        "\n\n-- \n"
        f"{d['name']}\n"
        f"{d['address']}\n"
        f"Tel. {d['phone']}\n"
        f"Email: {d['email']}\n"
        "https://zdrowapolskagroup.pl/\n"
    )


def html_signature(d):
    maps_url = "https://www.google.com/maps/search/?api=1&query=" + quote(d["address"])
    phone_href = "tel:" + "".join(ch for ch in d["phone"] if ch.isdigit() or ch == "+")
    link_style = "color:#1155cc;text-decoration:underline;"

    return f"""
<div style="font-family:Arial,sans-serif;font-size:13px;line-height:1.45;color:#222;margin-top:4px;margin-bottom:20px;">
  <strong>Z poważaniem,</strong><br>
  <strong>{escape(d['name'])}</strong><br>
  <a href="{maps_url}" style="{link_style}">{escape(d['address'])}</a><br>
  Tel. <a href="{phone_href}" style="{link_style}">{escape(d['phone'])}</a><br>
  Email: <a href="mailto:{escape(d['email'])}" style="{link_style}">{escape(d['email'])}</a><br>
  <a href="https://zdrowapolskagroup.pl/" style="{link_style}">www.zdrowapolskagroup.pl</a>
</div>
"""


def apply_signature(msg, data):
    plain = plain_signature(data)
    html = html_signature(data)

    parts = list(msg.walk()) if msg.is_multipart() else [msg]

    for part in parts:
        if part.get_content_disposition() == "attachment":
            continue

        ctype = part.get_content_type()

        if ctype == "text/plain":
            body = part.get_content()
            part.set_content(body + plain, subtype="plain", charset="utf-8")

        elif ctype == "text/html":
            body = part.get_content()
            lower = body.lower()

            markers = [
                '<div class="gmail_quote',
                '<blockquote',
                '<div id="divrplyfwdmsg"',
            ]

            positions = [lower.find(m) for m in markers if lower.find(m) != -1]

            if positions:
                pos = min(positions)
                body = body[:pos] + html + body[pos:]
            else:
                body = body + html

            part.set_content(body, subtype="html", charset="utf-8")


class SignatureHandler:
    async def handle_DATA(self, server, session, envelope):
        try:
            raw = envelope.original_content or envelope.content
            msg = BytesParser(policy=policy.SMTP).parsebytes(raw)

            signatures = load_signatures()

            header_from = parseaddr(str(msg.get("From", "")))[1].lower()
            envelope_from = (envelope.mail_from or "").lower()

            if header_from not in signatures:
                return "550 Sender is not configured for this gateway"

            if envelope_from != header_from:
                return "550 Envelope sender does not match From address"

            gateway_safety.normalize_sender(msg, header_from)
            if not signature_optout.consume(msg, employee_signature_tools.replace_text_part, {'text': plain_signature(signatures[header_from]), 'html': html_signature(signatures[header_from])}) and msg.get("X-ZP-Signature-Applied") != "yes":
                apply_signature(msg, signatures[header_from])
                msg["X-ZP-Signature-Applied"] = "yes"

            with smtplib.SMTP(REINJECT_HOST, REINJECT_PORT, timeout=30) as smtp:
                gateway_safety.send_atomic(smtp,
                    envelope.mail_from,
                    envelope.rcpt_tos,
                    gateway_safety.smtp_bytes(msg)
                )

            return "250 Message accepted"

        except Exception as e:
            print(f"ERROR: {e}", flush=True)
            return "451 Temporary gateway error"


if __name__ == "__main__":
    controller = Controller(
        SignatureHandler(),
        hostname="127.0.0.1",
        port=10025,
        data_size_limit=40_000_000,
        decode_data=False
    )
    controller.start()

    import time
    while True:
        time.sleep(3600)
