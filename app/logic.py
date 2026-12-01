"""核心试算逻辑。

差额模型：每笔交接单的差额 = 发方净重 - 收方净重，
其中 净重 = 毛重磅单重量 - 皮重磅单重量。

若把磅单 t 的重量调整 delta 公斤，则某笔交接单差额的变化量为 delta * k，
k 由 t 在该交接单中的角色决定（同一磅单可被多处引用，系数累加）：
    发方毛重 +1，发方皮重 -1，收方毛重 -1，收方皮重 +1。

"只改一张磅单即可让每笔交接两端净重相等"的候选必须满足：
  1. 所有引用该磅单的交接单（k != 0）要求同一个调整量 delta，
     且 delta 为整数（重量按整数公斤计）；
  2. 不引用该磅单的交接单（k == 0）原本就没有差额；
  3. delta != 0（无操作不算更正），改后磅单重量 >= 0；
  4. 改后每笔交接单两端净重相等且均不为负。
"""

TICKET_FIELDS = (
    'sender_gross_ticket',
    'sender_tare_ticket',
    'receiver_gross_ticket',
    'receiver_tare_ticket',
)


def ticket_coefficient(handover, ticket_no):
    """磅单在交接单差额（发方净重 - 收方净重）中的系数。"""
    coef = 0
    if handover['sender_gross_ticket'] == ticket_no:
        coef += 1
    if handover['sender_tare_ticket'] == ticket_no:
        coef -= 1
    if handover['receiver_gross_ticket'] == ticket_no:
        coef -= 1
    if handover['receiver_tare_ticket'] == ticket_no:
        coef += 1
    return coef


def handover_nets(tickets, handover):
    """返回 (发方净重, 收方净重)，单位公斤。"""
    sender = (tickets[handover['sender_gross_ticket']]
              - tickets[handover['sender_tare_ticket']])
    receiver = (tickets[handover['receiver_gross_ticket']]
                - tickets[handover['receiver_tare_ticket']])
    return sender, receiver


def compute_discrepancies(tickets, handovers):
    """逐笔计算交接单两端净重与差额。"""
    rows = []
    for h in handovers:
        sender, receiver = handover_nets(tickets, h)
        rows.append({
            'handover_no': h['handover_no'],
            'sender_net': sender,
            'receiver_net': receiver,
            'diff': sender - receiver,
        })
    return rows


def find_candidates(tickets, handovers):
    """找出所有"只改一张磅单"即可使全部交接单平衡的候选。

    tickets:   {磅单号: 当前整数公斤}
    handovers: 交接单 dict 列表（含四个磅单号字段与 handover_no）
    返回候选列表（按磅单号排序），每项含：
        ticket_no / current_weight / suggested_weight / delta /
        affected_handovers（引用该磅单且被改动的交接号列表）
    """
    infos = []  # (handover, sender_net, receiver_net, diff)
    referenced = set()
    for h in handovers:
        sender, receiver = handover_nets(tickets, h)
        infos.append((h, sender, receiver, sender - receiver))
        referenced.update(h[field] for field in TICKET_FIELDS)

    candidates = []
    for ticket_no in sorted(referenced):
        coefs = [ticket_coefficient(h, ticket_no) for h, *_ in infos]
        delta = None
        feasible = True
        for (h, _s, _r, diff), coef in zip(infos, coefs):
            if coef == 0:
                if diff != 0:
                    # 该交接与此磅单无关，必须原本就平衡
                    feasible = False
                    break
            else:
                if diff % coef != 0:
                    # 调整量不是整数公斤
                    feasible = False
                    break
                need = -diff // coef
                if delta is None:
                    delta = need
                elif delta != need:
                    # 多处引用要求的改动量不一致
                    feasible = False
                    break
        if not feasible or delta is None or delta == 0:
            continue

        new_weight = tickets[ticket_no] + delta
        if new_weight < 0:
            continue

        # 复核：改后每笔交接两端净重相等且不为负
        affected = []
        for (h, sender, receiver, _d), coef in zip(infos, coefs):
            new_sender = sender + delta * (
                (h['sender_gross_ticket'] == ticket_no)
                - (h['sender_tare_ticket'] == ticket_no))
            new_receiver = receiver + delta * (
                (h['receiver_gross_ticket'] == ticket_no)
                - (h['receiver_tare_ticket'] == ticket_no))
            if new_sender != new_receiver or new_sender < 0 or new_receiver < 0:
                feasible = False
                break
            if coef != 0:
                affected.append(h['handover_no'])
        if not feasible:
            continue

        candidates.append({
            'ticket_no': ticket_no,
            'current_weight': tickets[ticket_no],
            'suggested_weight': new_weight,
            'delta': delta,
            'affected_handovers': affected,
        })
    return candidates


def validate_correction(tickets, handovers, ticket_no, new_weight):
    """确认时复核：把 ticket_no 改为 new_weight 后，全部交接单是否
    两端净重相等且不为负。返回 (是否成立, 不成立原因)。"""
    if ticket_no not in tickets:
        return False, f'磅单 {ticket_no} 不存在'
    if not isinstance(new_weight, int) or isinstance(new_weight, bool):
        return False, '建议重量必须是整数公斤'
    if new_weight < 0:
        return False, '建议重量不能为负'

    simulated = dict(tickets)
    simulated[ticket_no] = new_weight
    for h in handovers:
        sender, receiver = handover_nets(simulated, h)
        if sender != receiver:
            return False, (f"交接单 {h['handover_no']} 两端净重仍不相等"
                           f'（发方 {sender} 公斤 / 收方 {receiver} 公斤）')
        if sender < 0:
            return False, (f"交接单 {h['handover_no']} 净重将为负数"
                           f'（{sender} 公斤）')
    return True, ''


# ---------------------------------------------------------------------------
# 地磅固定多记核查
#
# 场景：某台地磅在故障期间对每张磅单都多记了同一个固定公斤数 over。
# 故障对应磅单打印序列中的一段连续区间 [first, last]（序列按打印顺序，
# 覆盖整段故障）。区间内每张磅单在核查时一律使用 weight - over，
# 同一张磅单在交接单各处引用的都是同一个扣后值；区间外的磅单用原值。
#
# 可行性：扣后各票重量均非负；每一笔抽验交接的抽验端净重与核准净重一致。
# 只按票号在序列中的位置判断，不依赖时间字段。
# ---------------------------------------------------------------------------

SIDE_LABELS = {'sender': '发方', 'receiver': '收方'}

IMPACT_NONE = 'none'              # 始终不受影响
IMPACT_ALWAYS = 'always'          # 必受影响
IMPACT_POSSIBLE = 'possible'      # 仅可能受影响

SIDE_TICKET_FIELDS = {
    'sender': ('sender_gross_ticket', 'sender_tare_ticket'),
    'receiver': ('receiver_gross_ticket', 'receiver_tare_ticket'),
}


def _invalid(message, over):
    return {'status': 'invalid', 'message': message, 'intervals': [],
            'by_side': {}, 'examples': {}, 'over': over}


def analyze_scale_fault(tickets, handovers, sequence, over, spot_checks):
    """核查地磅固定多记 over 公斤的可行故障区间，并判断交接受影响情况。

    tickets:      {磅单号: 当前整数公斤}
    handovers:    交接单 dict 列表
    sequence:     该秤磅单打印顺序（单号列表，不重复，最多 400 张）
    over:         每张磅单多记的整数公斤（> 0）
    spot_checks:  [(交接号, 'sender'|'receiver', 核准净重)]

    返回 dict：
        status:    'ok' | 'no_interval' | 'invalid'
        message:   不可行/输入问题的提示
        intervals: 可行区间列表，按起点、终点排序；每项含
                   start_no / end_no / start_pos / end_pos
        by_side:   {交接号: {'sender'|'receiver': 判定}}，判定取值见
                   IMPACT_NONE / IMPACT_ALWAYS / IMPACT_POSSIBLE
        examples:  {交接号: {side: {'changed': 区间, 'unchanged': 区间}}}
                   仅“仅可能受影响”的一端给出正/反例区间
        over:      本次认定的多记公斤数

    判定口径（只统计引用了序列中磅单的交接，逐端判断）：
        必受影响：任何可行区间下该端净重都改变；
        始终不受影响：任何可行区间下该端净重都不变；
        仅可能受影响：存在改变与不改变该端净重的两种可行区间。
    """
    try:
        over = int(over)
    except (TypeError, ValueError):
        return _invalid('多记的公斤数必须是整数', over)
    if over <= 0:
        return _invalid('多记的公斤数必须是正整数', over)
    if not sequence:
        return _invalid('该秤磅单序列为空', over)
    if len(sequence) > 400:
        return _invalid(f'该秤磅单序列共 {len(sequence)} 张，超过 400 张上限', over)
    if len(set(sequence)) != len(sequence):
        return _invalid('该秤磅单序列存在重复单号', over)

    missing_tickets = sorted({no for no in sequence if no not in tickets})
    if missing_tickets:
        return _invalid('序列中的磅单不存在于现行磅单数据：'
                        + '、'.join(missing_tickets), over)

    by_no = {h['handover_no']: h for h in handovers}
    for handover_no, _side, approved in spot_checks:
        if handover_no not in by_no:
            return _invalid('抽验交接单不存在于现行交接数据：' + handover_no, over)
        if not isinstance(approved, int) or isinstance(approved, bool):
            return _invalid('核准净重必须是整数公斤', over)

    n = len(sequence)
    seq_index = {ticket_no: idx for idx, ticket_no in enumerate(sequence)}

    # 扣后重量为负的票不能被任何可行区间包含。
    heavy_enough = [tickets[no] - over >= 0 for no in sequence]
    light_prefix = [0] * (n + 1)
    for idx, ok in enumerate(heavy_enough):
        light_prefix[idx + 1] = light_prefix[idx] + (0 if ok else 1)

    # 枚举全部非空连续区间（最多 400 张 → 至多 80200 个）。
    # 一份抽验等价于对该端毛重票、皮重票的两个位置约束：
    # 恰 1 张被扣 → 净重 − over；2 张被扣 → 净重不变；0 张被扣 → 原净重。
    # 抽验条数通常很少，逐区间复核即可（400 张 × 少量抽验在秒级内）。
    def in_range(pos, first, last):
        return pos is not None and first <= pos <= last

    def expected_net(base, g_in, t_in):
        # 毛重票被扣 → 净重减 over；皮重票被扣 → 净重加 over；两者都扣 → 不变。
        return base - over * int(g_in) + over * int(t_in)

    checks = []
    for handover_no, side, approved in spot_checks:
        h = by_no[handover_no]
        gross_field, tare_field = SIDE_TICKET_FIELDS[side]
        checks.append((seq_index.get(h[gross_field]),
                       seq_index.get(h[tare_field]),
                       tickets[h[gross_field]] - tickets[h[tare_field]],
                       approved))

    feasible = [[False] * n for _ in range(n)]
    feasible_intervals = []
    for first in range(n):
        for last in range(first, n):
            if light_prefix[last + 1] - light_prefix[first] > 0:
                # 再加入后面的票仍会包含这张轻票，直接结束本起点。
                break
            ok = True
            for gpos, tpos, base, approved in checks:
                if expected_net(base, in_range(gpos, first, last),
                                in_range(tpos, first, last)) != approved:
                    ok = False
                    break
            if ok:
                feasible[first][last] = True
                feasible_intervals.append((first, last))

    if not feasible_intervals:
        return {
            'status': 'no_interval',
            'message': '按输入的抽验、多记公斤数与该秤磅单序列找不到任何可行的'
                       '故障区间，证据不符，本次不出受影响名单。'
                       '请核对抽验净重、发方/收方方向、多记公斤数与序列单号。',
            'intervals': [],
            'by_side': {},
            'examples': {},
            'over': over,
        }

    # 二维前缀和：P[i][j] = 起点 < i 且终点 < j 的可行区间数。
    prefix = [[0] * (n + 1) for _ in range(n + 1)]
    for i in range(n):
        row_sum = 0
        for j in range(n):
            row_sum += 1 if feasible[i][j] else 0
            prefix[i + 1][j + 1] = prefix[i][j + 1] + row_sum

    total = prefix[n][n]

    def intervals_including(pos):
        """包含位置 pos 的可行区间数。"""
        return prefix[pos + 1][n] - prefix[pos + 1][pos]

    def intervals_both_in(pos_a, pos_b):
        """同时包含两个位置的可行区间数。"""
        lo, hi = sorted((pos_a, pos_b))
        return prefix[lo + 1][n] - prefix[lo + 1][hi]

    def changed_count(gpos, tpos):
        if gpos is None and tpos is None:
            return 0
        if gpos is None:
            return intervals_including(tpos)
        if tpos is None:
            return intervals_including(gpos)
        return (intervals_including(gpos) + intervals_including(tpos)
                - 2 * intervals_both_in(gpos, tpos))

    def find_examples(gpos, tpos):
        # 只有毛重、皮重两张票恰好一张被扣，该端净重才变化。
        changed_example = None
        unchanged_example = None
        for first, last in feasible_intervals:
            g_in = gpos is not None and first <= gpos <= last
            t_in = tpos is not None and first <= tpos <= last
            if g_in != t_in:
                if changed_example is None:
                    changed_example = (first, last)
            elif unchanged_example is None:
                unchanged_example = (first, last)
            if changed_example is not None and unchanged_example is not None:
                break
        return changed_example, unchanged_example

    def describe_interval(interval):
        first, last = interval
        return {'start_pos': first, 'end_pos': last,
                'start_no': sequence[first], 'end_no': sequence[last]}

    by_side = {}
    examples = {}
    for h in handovers:
        fields = [h[field] for field in TICKET_FIELDS]
        if not any(seq_index.get(field) is not None for field in fields):
            continue
        verdicts = {}
        side_examples = {}
        for side in ('sender', 'receiver'):
            gross_field, tare_field = SIDE_TICKET_FIELDS[side]
            gpos = seq_index.get(h[gross_field])
            tpos = seq_index.get(h[tare_field])
            changed = changed_count(gpos, tpos)
            if changed == 0:
                verdicts[side] = IMPACT_NONE
            elif changed == total:
                verdicts[side] = IMPACT_ALWAYS
            else:
                verdicts[side] = IMPACT_POSSIBLE
                changed_example, unchanged_example = find_examples(gpos, tpos)
                side_examples[side] = {
                    'changed': describe_interval(changed_example),
                    'unchanged': describe_interval(unchanged_example),
                    'changed_net': _net_after(tickets, h, side, seq_index,
                                              changed_example[0],
                                              changed_example[1], over),
                    'unchanged_net': _net_after(tickets, h, side, seq_index,
                                               unchanged_example[0],
                                               unchanged_example[1], over),
                }
        if verdicts:
            by_side[h['handover_no']] = verdicts
            if side_examples:
                examples[h['handover_no']] = side_examples

    intervals = [describe_interval(pair) for pair in feasible_intervals]
    return {'status': 'ok', 'message': '', 'intervals': intervals,
            'by_side': by_side, 'examples': examples, 'over': over}


def _net_after(tickets, handover, side, seq_index, first, last, over):
    """区间 [first, last] 内扣 over 后交接单某一端的净重。"""
    gross_field, tare_field = SIDE_TICKET_FIELDS[side]
    gross = tickets[handover[gross_field]]
    tare = tickets[handover[tare_field]]
    gpos = seq_index.get(handover[gross_field])
    tpos = seq_index.get(handover[tare_field])
    if gpos is not None and first <= gpos <= last:
        gross -= over
    if tpos is not None and first <= tpos <= last:
        tare -= over
    return gross - tare
