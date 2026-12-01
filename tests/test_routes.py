import io

"""路由集成测试：导入、补录、试算、确认、退回。"""

from app.db import get_db, load_tickets
from tests.helpers import import_sample, upload_csv


def get_ticket_weight(app, ticket_no):
    with app.app_context():
        return load_tickets(get_db())[ticket_no]


def get_corrections(app):
    with app.app_context():
        rows = get_db().execute(
            'SELECT ticket_no, old_weight_kg, new_weight_kg, status, reason'
            ' FROM corrections ORDER BY id').fetchall()
    return [dict(r) for r in rows]


def test_import_and_dashboard(client):
    import_sample(client)
    resp = client.get('/')
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert 'J2026-001' in html and 'J2026-002' in html
    assert '+200' in html  # 两笔交接各有 200 公斤差额


def test_import_validation_errors(client):
    # 重量不是整数 / 交接单引用不存在的磅单
    resp = upload_csv(client, '/import/tickets',
                      'ticket_no,weight_kg\nT1,100\nT2,12.5\n,300\n')
    html = resp.get_data(as_text=True)
    assert '不是整数公斤' in html
    assert '单号为空' in html
    assert '已导入/更新 1 张磅单' in html

    resp = upload_csv(client, '/import/handovers',
                      'handover_no,sender_gross_ticket,sender_tare_ticket,'
                      'receiver_gross_ticket,receiver_tare_ticket\n'
                      'J1,T1,GHOST,T1,T1\n')
    html = resp.get_data(as_text=True)
    assert '磅单不存在' in html and 'GHOST' in html


def test_import_chinese_headers(client):
    upload_csv(client, '/import/tickets', '单号,重量\nT-1,1000\nT-2,100\n')
    resp = upload_csv(
        client, '/import/handovers',
        '交接号,发方毛重磅单号,发方皮重磅单号,收方毛重磅单号,收方皮重磅单号\n'
        'J-1,T-1,T-2,T-1,T-2\n')
    assert '已导入/更新 1 笔交接单' in resp.get_data(as_text=True)


def test_reimport_upserts(client):
    upload_csv(client, '/import/tickets', 'ticket_no,weight_kg\nT1,100\n')
    upload_csv(client, '/import/tickets', 'ticket_no,weight_kg\nT1,200\n')
    resp = client.get('/tickets')
    html = resp.get_data(as_text=True)
    assert '200' in html and '100' not in html


def test_trial_lists_candidate(client):
    import_sample(client)
    resp = client.get('/trial')
    html = resp.get_data(as_text=True)
    assert 'S-T-COM' in html
    assert '15000' in html and '15200' in html
    # 只有共享皮重磅单一个候选
    assert html.count('确认更正') == 1


def test_confirm_applies_correction(client, app):
    import_sample(client)
    resp = client.post('/confirm',
                       data={'ticket_no': 'S-T-COM', 'new_weight': '15200'},
                       follow_redirects=True)
    html = resp.get_data(as_text=True)
    assert '已保存更正' in html
    assert get_ticket_weight(app, 'S-T-COM') == 15200

    corrections = get_corrections(app)
    assert len(corrections) == 1
    assert corrections[0]['status'] == 'applied'
    assert corrections[0]['old_weight_kg'] == 15000
    assert corrections[0]['new_weight_kg'] == 15200

    # 差额清零
    resp = client.get('/')
    assert '无差额' in resp.get_data(as_text=True)


def test_confirm_rejected_after_new_handover_added(client, app):
    """试算后补录了一笔破坏候选的交接单，确认时应被退回且原磅单不变。"""
    import_sample(client)
    # 试算期间照常补录交接单（差额 -100，与候选矛盾）
    resp = client.post('/handovers', data={
        'handover_no': 'J2026-003',
        'sender_gross_ticket': 'S-G-003',
        'sender_tare_ticket': 'S-T-COM',
        'receiver_gross_ticket': 'R-G-003',
        'receiver_tare_ticket': 'R-T-003',
    }, follow_redirects=True)
    assert '已补录交接单 J2026-003' in resp.get_data(as_text=True)

    # 用试算时得到的旧候选去确认 → 复核不通过 → 退回
    resp = client.post('/confirm',
                       data={'ticket_no': 'S-T-COM', 'new_weight': '15200'},
                       follow_redirects=True)
    html = resp.get_data(as_text=True)
    assert '已退回' in html
    assert 'J2026-003' in html
    assert get_ticket_weight(app, 'S-T-COM') == 15000  # 原磅单照用

    corrections = get_corrections(app)
    assert len(corrections) == 1
    assert corrections[0]['status'] == 'rejected'
    assert 'J2026-003' in corrections[0]['reason']

    # 此时试算应显示无候选
    resp = client.get('/trial')
    assert '不存在' in resp.get_data(as_text=True)


def test_add_handover_validation(client):
    import_sample(client)
    # 引用不存在的磅单
    resp = client.post('/handovers', data={
        'handover_no': 'J-X',
        'sender_gross_ticket': 'GHOST',
        'sender_tare_ticket': 'S-T-COM',
        'receiver_gross_ticket': 'R-G-001',
        'receiver_tare_ticket': 'R-T-001',
    }, follow_redirects=True)
    assert '磅单不存在' in resp.get_data(as_text=True)

    # 重复交接号
    resp = client.post('/handovers', data={
        'handover_no': 'J2026-001',
        'sender_gross_ticket': 'S-G-001',
        'sender_tare_ticket': 'S-T-COM',
        'receiver_gross_ticket': 'R-G-001',
        'receiver_tare_ticket': 'R-T-001',
    }, follow_redirects=True)
    assert '已存在' in resp.get_data(as_text=True)


def test_delete_handover_restores_candidate(client, app):
    import_sample(client)
    client.post('/handovers', data={
        'handover_no': 'J2026-003',
        'sender_gross_ticket': 'S-G-003',
        'sender_tare_ticket': 'S-T-COM',
        'receiver_gross_ticket': 'R-G-003',
        'receiver_tare_ticket': 'R-T-003',
    })
    client.post('/handovers/J2026-003/delete', follow_redirects=True)
    resp = client.get('/trial')
    html = resp.get_data(as_text=True)
    assert 'S-T-COM' in html and '15200' in html


def test_confirm_idempotent_when_weight_already_set(client, app):
    import_sample(client)
    client.post('/confirm', data={'ticket_no': 'S-T-COM', 'new_weight': '15200'})
    # 重复提交同一候选：不报错、不重复落库
    resp = client.post('/confirm',
                       data={'ticket_no': 'S-T-COM', 'new_weight': '15200'},
                       follow_redirects=True)
    assert '无需重复更正' in resp.get_data(as_text=True)
    assert len(get_corrections(app)) == 1
    assert get_ticket_weight(app, 'S-T-COM') == 15200


def test_confirm_unknown_ticket(client):
    import_sample(client)
    resp = client.post('/confirm',
                       data={'ticket_no': 'GHOST', 'new_weight': '1'},
                       follow_redirects=True)
    assert '不存在' in resp.get_data(as_text=True)


def test_reset_clears_data(client, app):
    import_sample(client)
    client.post('/reset', follow_redirects=True)
    resp = client.get('/')
    assert '暂无数据' in resp.get_data(as_text=True)


def test_sample_files_downloadable(client):
    for name in ('tickets.csv', 'handovers.csv'):
        resp = client.get(f'/sample/{name}')
        assert resp.status_code == 200
        assert 'ticket_no' in resp.get_data(as_text=True) or \
               'handover_no' in resp.get_data(as_text=True)


# --- 地磅固定多记核查 -------------------------------------------------------

SCALE_TICKETS_CSV = (
    'ticket_no,weight_kg\n'
    'S-G-001,52000\nS-T-COM,15000\nR-G-001,51800\nR-T-001,15000\n'
    'S-G-002,48000\nR-G-002,47800\nR-T-002,15000\n'
)

SCALE_HANDOVERS_CSV = (
    'handover_no,sender_gross_ticket,sender_tare_ticket,'
    'receiver_gross_ticket,receiver_tare_ticket\n'
    'J2026-001,S-G-001,S-T-COM,R-G-001,R-T-001\n'
    'J2026-002,S-G-002,S-T-COM,R-G-002,R-T-002\n'
)

# 序列 T-1..T-4 按打印顺序；J1 发方 = T-1 - T-9（受 T-1 影响）
SCALE_SEQ_CSV = 'ticket_no\nT-1\nT-2\nT-3\nT-4\n'

SPOT_CSV = 'handover_no,side,approved_net_kg\nJ1,发方,900\n'


def _audit(client, seq_csv, spot_csv, over='100'):
    return client.post('/scale-audit', data={
        'over_kg': over,
        'sequence_file': (io.BytesIO(seq_csv.encode('utf-8')), 'seq.csv'),
        'spot_file': (io.BytesIO(spot_csv.encode('utf-8')), 'spot.csv'),
    }, content_type='multipart/form-data', follow_redirects=True)


def _audit_fixture(client):
    upload_csv(client, '/import/tickets', SCALE_TICKETS_CSV)
    upload_csv(client, '/import/tickets',
               'ticket_no,weight_kg\nT-1,1000\nT-2,2000\nT-3,3000\nT-4,4000\n'
               'T-9,0\n')
    upload_csv(client, '/import/handovers', SCALE_HANDOVERS_CSV)
    upload_csv(client, '/import/handovers',
               'handover_no,sender_gross_ticket,sender_tare_ticket,'
               'receiver_gross_ticket,receiver_tare_ticket\n'
               'J1,T-1,T-9,T-4,T-9\n')


def test_scale_audit_page_renders(client):
    resp = client.get('/scale-audit')
    html = resp.get_data(as_text=True)
    assert resp.status_code == 200
    assert '地磅固定多记核查' in html
    assert '该秤磅单序列' in html


def test_scale_audit_lists_impacts_and_examples(client):
    _audit_fixture(client)
    resp = _audit(client, SCALE_SEQ_CSV, SPOT_CSV)
    html = resp.get_data(as_text=True)
    assert '共找到' in html
    assert 'J1' in html
    # 抽验要求区间必须含 T-1 → 发方必受影响；收方仅当区间含 T-4 才变 → 仅可能
    assert '必受影响' in html
    assert '仅可能受影响' in html
    # 唯一一条“仅可能受影响”给出了一组正反例区间
    assert html.count('class="example"') == 1
    assert '不会受影响的区间' in html and '会受影响的区间' in html


def test_scale_audit_no_interval_shows_evidence_mismatch(client):
    _audit_fixture(client)
    resp = _audit(client, SCALE_SEQ_CSV,
                  'handover_no,side,approved_net_kg\nJ1,发方,12345\n')
    html = resp.get_data(as_text=True)
    assert '证据不符' in html
    assert '本次核查不出受影响名单' in html
    assert '仅可能受影响' not in html


def test_scale_audit_does_not_write_data(client, app):
    _audit_fixture(client)
    before = get_ticket_weight(app, 'T-1')
    _audit(client, SCALE_SEQ_CSV, SPOT_CSV)
    assert get_ticket_weight(app, 'T-1') == before
    assert get_corrections(app) == []


def test_scale_audit_rejects_bad_inputs(client):
    _audit_fixture(client)
    resp = _audit(client, SCALE_SEQ_CSV, SPOT_CSV, over='0')
    assert '正整数' in resp.get_data(as_text=True)

    resp = _audit(client, 'ticket_no\nT-1\nT-1\n', SPOT_CSV)
    assert '重复' in resp.get_data(as_text=True)

    resp = _audit(client, SCALE_SEQ_CSV,
                  'handover_no,side,approved_net_kg\nJ1,中间,100\n')
    assert '无法识别' in resp.get_data(as_text=True)

    resp = _audit(client, SCALE_SEQ_CSV,
                  'handover_no,side,approved_net_kg\nJ1,发方,12.5\n')
    assert '不是整数公斤' in resp.get_data(as_text=True)

    resp = _audit(client, SCALE_SEQ_CSV,
                  'handover_no,side,approved_net_kg\n')
    assert '至少要有一笔抽验' in resp.get_data(as_text=True)


def test_scale_audit_sequence_limit(client):
    _audit_fixture(client)
    rows = ''.join(f'T-{i},{i}\n' for i in range(401))
    upload_csv(client, '/import/tickets', 'ticket_no,weight_kg\n' + rows)
    seq = 'ticket_no\n' + ''.join(f'T-{i}\n' for i in range(401))
    resp = _audit(client, seq, SPOT_CSV)
    assert '超过 400 张' in resp.get_data(as_text=True)


def test_scale_audit_sample_files_give_designed_result(client):
    """按演示步骤：导错样例数据 + 样例序列/抽验 → 可行区间、判定与例证。"""
    upload_csv(client, '/import/tickets',
               open('sample_data/audit_tickets.csv', encoding='utf-8').read())
    upload_csv(client, '/import/handovers',
               open('sample_data/audit_handovers.csv', encoding='utf-8').read())
    seq = open('sample_data/scale_sequence.csv', encoding='utf-8').read()
    spot = open('sample_data/spot_checks.csv', encoding='utf-8').read()
    resp = _audit(client, seq, spot)
    html = resp.get_data(as_text=True)
    assert '共找到' in html
    assert 'S-G-001' in html and 'S-T-COM' in html
    # 两类判定都出现，且给出了正反例区间
    assert '必受影响' in html and '仅可能受影响' in html
    assert '始终不受影响' in html
    assert html.count('class="example"') == 2
    assert 'S-G-001 ~ S-G-002</code>' in html
    assert 'S-T-COM ~ S-G-002</code>' in html
    # 只引用序列票的交接都进入判定，J-A5 不在本样例中
    assert 'J-A4' in html
