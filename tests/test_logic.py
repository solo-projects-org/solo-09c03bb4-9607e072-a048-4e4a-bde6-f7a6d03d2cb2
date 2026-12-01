"""核心试算逻辑单元测试。"""

from app.logic import (compute_discrepancies, find_candidates,
                       ticket_coefficient, validate_correction)


def make_handover(no, sg, st, rg, rt):
    return {
        'handover_no': no,
        'sender_gross_ticket': sg,
        'sender_tare_ticket': st,
        'receiver_gross_ticket': rg,
        'receiver_tare_ticket': rt,
    }


def test_shared_ticket_single_candidate():
    """同一磅单被两笔交接引用：只有改它才能同时摆平两笔。"""
    tickets = {
        'S-G-001': 52000, 'S-T-COM': 15000, 'R-G-001': 51800, 'R-T-001': 15000,
        'S-G-002': 48000, 'R-G-002': 47800, 'R-T-002': 15000,
    }
    handovers = [
        make_handover('J1', 'S-G-001', 'S-T-COM', 'R-G-001', 'R-T-001'),
        make_handover('J2', 'S-G-002', 'S-T-COM', 'R-G-002', 'R-T-002'),
    ]
    discrepancies = compute_discrepancies(tickets, handovers)
    assert [d['diff'] for d in discrepancies] == [200, 200]

    candidates = find_candidates(tickets, handovers)
    assert len(candidates) == 1
    c = candidates[0]
    assert c['ticket_no'] == 'S-T-COM'
    assert c['current_weight'] == 15000
    assert c['suggested_weight'] == 15200
    assert c['delta'] == 200
    assert c['affected_handovers'] == ['J1', 'J2']


def test_single_handover_yields_multiple_candidates():
    """单笔交接有差额时，四张磅单各是一个候选。"""
    tickets = {'A': 52000, 'B': 15000, 'C': 51800, 'D': 15000}
    handovers = [make_handover('J1', 'A', 'B', 'C', 'D')]
    candidates = find_candidates(tickets, handovers)
    by_ticket = {c['ticket_no']: c['suggested_weight'] for c in candidates}
    assert by_ticket == {'A': 51800, 'B': 15200, 'C': 52000, 'D': 14800}


def test_no_candidate_for_disjoint_discrepancies():
    """两笔差额由互不相关的磅单造成：改一张无法全部摆平。"""
    tickets = {
        'A': 52000, 'B': 15000, 'C': 51800, 'D': 15000,
        'E': 48000, 'F': 14000, 'G': 47900, 'H': 14100,
    }
    handovers = [
        make_handover('J1', 'A', 'B', 'C', 'D'),   # diff 200
        make_handover('J2', 'E', 'F', 'G', 'H'),   # diff 200
    ]
    assert find_candidates(tickets, handovers) == []


def test_coefficient_two_and_integer_divisibility():
    """同一磅单在同一交接中引用两次（系数 2），差额必须能被 2 整除。"""
    # X 既是发方毛重又是收方皮重：k = +1 +1 = 2
    tickets = {'X': 1000, 'B': 100, 'C': 500}
    handovers = [make_handover('J1', 'X', 'B', 'C', 'X')]
    # 发方净重 900，收方净重 -500 → diff 1400，delta = -700
    candidates = find_candidates(tickets, handovers)
    by_ticket = {c['ticket_no']: c for c in candidates}
    assert by_ticket['X']['suggested_weight'] == 300

    # 差额为奇数时不能通过改 X 解决
    tickets2 = {'X': 1000, 'B': 100, 'C': 501}
    handovers2 = [make_handover('J1', 'X', 'B', 'C', 'X')]
    # diff = 900 - (-499) = 1399，1399 % 2 != 0
    candidates2 = find_candidates(tickets2, handovers2)
    assert all(c['ticket_no'] != 'X' for c in candidates2)


def test_coefficient_zero_ticket_not_candidate():
    """磅单在同一交接中既是发方毛重又是发方皮重（系数 0），改它无影响。"""
    tickets = {'X': 1000, 'C': 900, 'D': 100}
    handovers = [make_handover('J1', 'X', 'X', 'C', 'D')]
    # 发方净重 0，收方净重 800 → diff -800，X 系数为 0
    candidates = find_candidates(tickets, handovers)
    assert all(c['ticket_no'] != 'X' for c in candidates)


def test_negative_net_candidate_excluded():
    """改后净重为负的候选必须排除。"""
    tickets = {'A': 200, 'B': 100, 'C': 5000, 'D': 100}
    handovers = [make_handover('J1', 'A', 'B', 'C', 'D')]
    # 发方净重 100，收方净重 4900，diff -4800
    # 改 B（发方皮重）需 +4800 → 发方净重 200-4900 = -4700 < 0 → 排除
    candidates = find_candidates(tickets, handovers)
    by_ticket = {c['ticket_no']: c['suggested_weight'] for c in candidates}
    assert 'B' not in by_ticket
    assert by_ticket['A'] == 5000   # 发方毛重加到 5000 → 双方 4900
    assert by_ticket['C'] == 200    # 收方毛重降到 200 → 双方 100
    assert by_ticket['D'] == 4900   # 收方皮重升到 4900 → 双方 100


def test_negative_suggested_weight_excluded():
    """建议重量为负的候选必须排除。"""
    tickets = {'A': 10000, 'B': 100, 'C': 300, 'D': 100}
    handovers = [make_handover('J1', 'A', 'B', 'C', 'D')]
    # 发方净重 9900，收方净重 200，diff 9700
    # 改 D（收方皮重）需 -9700 → 100-9700 < 0 → 排除
    candidates = find_candidates(tickets, handovers)
    assert all(c['ticket_no'] != 'D' for c in candidates)
    by_ticket = {c['ticket_no']: c['suggested_weight'] for c in candidates}
    assert by_ticket['A'] == 300
    assert by_ticket['C'] == 10000


def test_balanced_data_has_no_candidates():
    tickets = {'A': 1000, 'B': 100, 'C': 950, 'D': 50}
    handovers = [make_handover('J1', 'A', 'B', 'C', 'D')]
    assert find_candidates(tickets, handovers) == []


def test_ticket_referenced_across_handovers_opposite_roles():
    """同一磅单在一笔是发方毛重、另一笔是收方毛重（系数相反）。"""
    tickets = {'X': 1000, 'B': 0, 'C': 900, 'D': 0, 'E': 900, 'F': 0}
    handovers = [
        make_handover('J1', 'X', 'B', 'C', 'D'),   # 发 1000 收 900，diff +100
        make_handover('J2', 'E', 'F', 'X', 'D'),   # 发 900 收 1000，diff -100
    ]
    candidates = find_candidates(tickets, handovers)
    by_ticket = {c['ticket_no']: c['suggested_weight'] for c in candidates}
    # X 减 100：J1 发方 900 平衡，J2 收方 900 平衡
    assert by_ticket['X'] == 900


def test_conflicting_delta_not_candidate():
    """多处引用要求的改动量不一致时不是候选。"""
    tickets = {'X': 1000, 'B': 0, 'C': 900, 'D': 0, 'E': 2000, 'F': 0}
    handovers = [
        make_handover('J1', 'X', 'B', 'C', 'D'),   # diff +100，需 X -100
        make_handover('J2', 'E', 'F', 'X', 'D'),   # diff +1000，需 X +1000
    ]
    assert find_candidates(tickets, handovers) == []


def test_ticket_coefficient_values():
    h = make_handover('J1', 'X', 'Y', 'X', 'X')
    # 发方毛重 +1，收方毛重 -1，收方皮重 +1 → 合计 +1
    assert ticket_coefficient(h, 'X') == 1
    assert ticket_coefficient(h, 'Y') == -1
    assert ticket_coefficient(h, 'Z') == 0


def test_validate_correction():
    tickets = {'A': 52000, 'B': 15000, 'C': 51800, 'D': 15000}
    handovers = [make_handover('J1', 'A', 'B', 'C', 'D')]

    ok, reason = validate_correction(tickets, handovers, 'B', 15200)
    assert ok and reason == ''

    ok, reason = validate_correction(tickets, handovers, 'B', 15100)
    assert not ok and 'J1' in reason

    ok, reason = validate_correction(tickets, handovers, 'NOPE', 1)
    assert not ok and '不存在' in reason

    ok, reason = validate_correction(tickets, handovers, 'B', -5)
    assert not ok and '负' in reason


def test_validate_correction_negative_net():
    # X 同时是发方毛重与收方毛重：改它两端净重同步变化，始终相等
    tickets = {'X': 150, 'A': 100, 'B': 100}
    handovers = [make_handover('J1', 'X', 'A', 'X', 'B')]
    # X 改为 50 后两端净重都是 -50：相等但为负，不允许
    ok, reason = validate_correction(tickets, handovers, 'X', 50)
    assert not ok and '负数' in reason
