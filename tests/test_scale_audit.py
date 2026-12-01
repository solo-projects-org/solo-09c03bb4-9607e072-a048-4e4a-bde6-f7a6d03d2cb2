"""地磅固定多记核查：逻辑单测。"""

from app.logic import analyze_scale_fault


def make_handover(no, sg, st, rg, rt):
    return {
        'handover_no': no,
        'sender_gross_ticket': sg,
        'sender_tare_ticket': st,
        'receiver_gross_ticket': rg,
        'receiver_tare_ticket': rt,
    }


# 序列：T1 T2 T3 T4
# J1 发方毛重 T1，收方毛重 T4（净重两端相同，只有 T1 落在区间时受影响）
TICKETS = {
    'T1': 1000, 'T2': 2000, 'T3': 3000, 'T4': 4000,
    'T5': 5000, 'T6': 6000, 'T7': 7000,
}
SEQUENCE = ['T1', 'T2', 'T3', 'T4']
HANDOVERS = [
    make_handover('J1', 'T1', 'T5', 'T4', 'T6'),
    make_handover('J2', 'T2', 'T5', 'T3', 'T6'),
    make_handover('J3', 'T7', 'T5', 'T7', 'T6'),
]  # J3 不引用序列中的票


def test_no_interval_when_spot_check_conflicts():
    # T1 扣 100 后为 900；要求 J1 发方净重 900（原为 1000-500=500）→ 不可行
    result = analyze_scale_fault(
        TICKETS, HANDOVERS, SEQUENCE, 100, [('J1', 'sender', 900)])
    assert result['status'] == 'no_interval'
    assert result['by_side'] == {} and result['intervals'] == []


def test_changed_and_unchanged_examples_for_possible():
    # J1 发方净重 = T1 - T5 = 1000 - 5000 = -4000（负，但抽验可接受）
    # 抽验要求 T1 扣掉 100 后的 900 - 5000 = -4100 或原值 -4000，都能构造。
    tickets = dict(TICKETS)
    tickets['T5'] = 0  # 让净重非负：J1 发方 1000，扣后 900
    tickets['T6'] = 0
    result = analyze_scale_fault(
        tickets, HANDOVERS, SEQUENCE, 100, [('J2', 'sender', 2000)])
    # J2 发方 = T2 - T5 = 2000，仅当 T2 不被扣时成立；
    # 因此 J2 发方在可行区间中必须不含 T2 → 恒不受影响。
    assert result['status'] == 'ok'
    assert result['by_side']['J2']['sender'] == 'none'
    # J1 发方 = T1 - 0：含 T1 的可行区间会受影响，不含的不会 → 仅可能
    assert result['by_side']['J1']['sender'] == 'possible'
    ex = result['examples']['J1']['sender']
    assert ex['changed']['start_no'] == 'T1'
    assert ex['unchanged']['end_no'] in ('T2', 'T3', 'T4')
    # J1 收方 = T4 - 0：同样仅可能
    assert result['by_side']['J1']['receiver'] == 'possible'
    # J3 不引用序列票，不进入名单
    assert 'J3' not in result['by_side']


def test_always_impacted_when_every_interval_covers_ticket():
    # 抽验 J1 收方 = T4 - 100（T4 扣后）= 3900：可行区间都必须含 T4。
    # J1 发方 = T1 - 0：含 T1 的区间（从位置 0 起）会改变，不含的不会 → 仅可能。
    tickets = dict(TICKETS)
    tickets['T5'] = 0
    tickets['T6'] = 0
    result = analyze_scale_fault(
        tickets, HANDOVERS, SEQUENCE, 100, [('J1', 'receiver', 3900)])
    assert result['status'] == 'ok'
    assert result['by_side']['J1']['receiver'] == 'always'
    assert result['by_side']['J1']['sender'] == 'possible'


def test_same_ticket_referenced_twice_uses_same_deducted_value():
    # X 同时是发方毛重和发方皮重：扣后两端都减，净重不变 → 始终不受影响
    tickets = {'X': 1000, 'G': 5000, 'T': 100, 'R': 4000}
    handovers = [make_handover('J1', 'X', 'X', 'G', 'T')]
    result = analyze_scale_fault(tickets, handovers, ['X'], 100, [])
    assert result['status'] == 'ok'
    assert result['by_side']['J1']['sender'] == 'none'
    assert result['by_side']['J1']['receiver'] == 'none'
    # 收方毛重 G 不在序列 → 收方也不受影响


def test_negative_weight_interval_excluded():
    # T1 重量 50，多记 100 → 扣后为负，任何包含 T1 的区间都不可行
    tickets = dict(TICKETS)
    tickets['T1'] = 50
    tickets['T5'] = 0
    tickets['T6'] = 0
    result = analyze_scale_fault(tickets, HANDOVERS, SEQUENCE, 100,
                                 [('J2', 'receiver', 3000)])
    assert result['status'] == 'ok'
    for iv in result['intervals']:
        assert iv['start_pos'] >= 1  # T1 位置为 0，不能出现在任何区间
    assert result['by_side']['J1']['sender'] == 'none'


def test_invalid_inputs():
    assert analyze_scale_fault(TICKETS, HANDOVERS, SEQUENCE, 0, [])['status'] == 'invalid'
    assert analyze_scale_fault(TICKETS, HANDOVERS, [], 100, [])['status'] == 'invalid'
    dup = analyze_scale_fault(TICKETS, HANDOVERS, ['T1', 'T1'], 100, [])
    assert dup['status'] == 'invalid'
    ghost = analyze_scale_fault(TICKETS, HANDOVERS, ['NOPE'], 100, [])
    assert ghost['status'] == 'invalid' and 'NOPE' in ghost['message']
    unknown = analyze_scale_fault(TICKETS, HANDOVERS, SEQUENCE, 100,
                                  [('JX', 'sender', 1)])
    assert unknown['status'] == 'invalid' and 'JX' in unknown['message']


def test_spot_check_outside_sequence_direction_still_checked():
    # 抽验收方（所在票不在序列）也必须相符
    tickets = dict(TICKETS)
    tickets['T5'] = 0
    tickets['T6'] = 0
    # J1 发方要求 1000 → 不含 T1；收方要求 3900 → 必须含 T4。
    result = analyze_scale_fault(tickets, HANDOVERS, SEQUENCE, 100,
                                 [('J1', 'receiver', 3900),
                                  ('J1', 'sender', 1000)])
    assert result['status'] == 'ok'
    assert [(iv['start_pos'], iv['end_pos']) for iv in result['intervals']] == \
        [(1, 3), (2, 3), (3, 3)]
    assert result['by_side']['J1']['sender'] == 'none'
    assert result['by_side']['J1']['receiver'] == 'always'


def test_always_none_possible_counts_match_bruteforce():
    """固定一组数据，与手工枚举的可行区间逐端比对判定。"""
    tickets = {'A': 900, 'B': 52000, 'C': 51800, 'D': 15000,
               'E': 48000, 'F': 47800, 'G': 15000}
    handovers = [
        make_handover('J1', 'A', 'C', 'B', 'D'),
        make_handover('J2', 'E', 'G', 'F', 'G'),
    ]
    seq = ['A', 'B', 'C']
    result = analyze_scale_fault(tickets, handovers, seq, 100,
                                 [('J1', 'receiver', 36900)])
    # J1 收方 = B - D；抽验 36900 要求含 B（位置 1）且不含 D。
    assert result['status'] == 'ok'
    assert [(iv['start_pos'], iv['end_pos']) for iv in result['intervals']] == \
        [(0, 1), (0, 2), (1, 1), (1, 2)]
    # J2 两端都不引用序列票（E/F/G 不在序列）→ 不进入名单
    assert 'J2' not in result['by_side']
    # J1 发方 = A - C：两端都扣时不变（区间 0~2），只扣 A 时变 → 仅可能
    assert result['by_side']['J1'] == {'sender': 'possible',
                                      'receiver': 'always'}
    ex = result['examples']['J1']['sender']
    assert ex['unchanged_net'] - ex['changed_net'] == 100
