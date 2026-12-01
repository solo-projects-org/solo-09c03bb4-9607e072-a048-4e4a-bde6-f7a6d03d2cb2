import io

TICKETS_CSV = (
    'ticket_no,weight_kg\n'
    'S-G-001,52000\n'
    'S-T-COM,15000\n'
    'R-G-001,51800\n'
    'R-T-001,15000\n'
    'S-G-002,48000\n'
    'R-G-002,47800\n'
    'R-T-002,15000\n'
    'S-G-003,60000\n'
    'R-G-003,60100\n'
    'R-T-003,15000\n'
)

HANDOVERS_CSV = (
    'handover_no,sender_gross_ticket,sender_tare_ticket,'
    'receiver_gross_ticket,receiver_tare_ticket\n'
    'J2026-001,S-G-001,S-T-COM,R-G-001,R-T-001\n'
    'J2026-002,S-G-002,S-T-COM,R-G-002,R-T-002\n'
)


def upload_csv(client, url, text):
    return client.post(
        url,
        data={'file': (io.BytesIO(text.encode('utf-8')), 'data.csv')},
        content_type='multipart/form-data',
        follow_redirects=True,
    )


def import_sample(client):
    upload_csv(client, '/import/tickets', TICKETS_CSV)
    upload_csv(client, '/import/handovers', HANDOVERS_CSV)
