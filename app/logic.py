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
