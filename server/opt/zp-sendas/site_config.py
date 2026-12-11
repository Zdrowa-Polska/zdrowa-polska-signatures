"""Site-specific addresses and exceptions in one place (no secrets here).

Code modules import these instead of hard-coding personal or mailbox-specific
values, so a new clinic gateway or a changed external mailbox is a one-line edit.
"""
DOMAIN = 'zdrowapolskagroup.pl'

# Shared mailbox handled by group_submission / group_sender_map instead of a personal signature.
GROUP_SENDER = 'administracja@zdrowapolskagroup.pl'

# Original pilot sender of the Workspace route (always allowed, even before the first profile sync).
PILOT_SENDER = 'dhyk@zdrowapolskagroup.pl'

# Clinic mailboxes with their own gateway module on the Workspace route.
CLINIC_GATEWAYS = {
    'lublin@zdrowapolskagroup.pl': 'lublin_gateway',
    'krynki@zdrowapolskagroup.pl': 'krynki_gateway',
}

# External mailboxes that send *as* an employee ("Send mail as" via SMTP). Their own
# signature is removed before the company signature is added.
SOURCE_MAILBOXES = [
    {'mailbox': 'dg@vitagramma.com', 'company': 'Vitagramma', 'name': 'Dmytro Hyk',
     'title': 'CEO', 'site': 'www.vitagramma.com'},
]
