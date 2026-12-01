"""CSV 解析：磅单导入、交接单导入，以及地磅核查用的两份只读 CSV。

磅单 CSV 列（表头支持中英文别名）：
    ticket_no, weight_kg        或    单号, 重量
交接单 CSV 列：
    handover_no, sender_gross_ticket, sender_tare_ticket,
    receiver_gross_ticket, receiver_tare_ticket
    或 交接号, 发方毛重磅单号, 发方皮重磅单号, 收方毛重磅单号, 收方皮重磅单号
核查-该秤磅单序列 CSV（单列，按打印顺序，无重复，最多 400 张）：
    ticket_no                   或    单号
核查-抽验 CSV：
    handover_no, side, approved_net_kg
    或 交接号, 发方或收方, 核准净重
"""

import csv
import io

TICKET_HEADERS = {
    'ticket_no': {'ticket_no', 'ticket', 'ticketno', '单号', '磅单号', '磅单编号'},
    'weight_kg': {'weight_kg', 'weight', 'weightkg', '重量', '公斤', '公斤数',
                  '重量公斤', '重量(公斤)', '重量（公斤）', '重量(kg)', '重量（kg）'},
}

HANDOVER_HEADERS = {
    'handover_no': {'handover_no', 'handover', 'handoverno',
                    '交接号', '交接单号', '交接编号'},
    'sender_gross_ticket': {'sender_gross_ticket', '发方毛重磅单号', '发毛磅单号',
                            '发方毛重单号'},
    'sender_tare_ticket': {'sender_tare_ticket', '发方皮重磅单号', '发皮磅单号',
                           '发方皮重单号'},
    'receiver_gross_ticket': {'receiver_gross_ticket', '收方毛重磅单号',
                              '收毛磅单号', '收方毛重单号'},
    'receiver_tare_ticket': {'receiver_tare_ticket', '收方皮重磅单号',
                             '收皮磅单号', '收方皮重单号'},
}

SCALE_SEQUENCE_HEADERS = {
    'ticket_no': {'ticket_no', 'ticket', 'ticketno', '单号', '磅单号', '磅单编号'},
}

SPOT_CHECK_HEADERS = {
    'handover_no': {'handover_no', 'handover', 'handoverno',
                    '交接号', '交接单号', '交接编号'},
    'side': {'side', 'party', '发方或收方', '发方/收方', '发收方', '方向'},
    'approved_net_kg': {'approved_net_kg', 'net_kg', 'approved_net', '核准净重',
                        '核准净重公斤', '核准净重(公斤)', '核准净重（公斤）',
                        '净重', '净重公斤'},
}

MAX_SCALE_SEQUENCE = 400
SIDE_ALIASES = {
    'sender': {'sender', '发方', '发货方', '发出方', 's'},
    'receiver': {'receiver', '收方', '收货方', '接收方', 'r'},
}


def _read_grid(text):
    """把 CSV 文本读成行列表，跳过完全空白的行。"""
    reader = csv.reader(io.StringIO(text))
    return [row for row in reader if any(cell.strip() for cell in row)]


def _map_headers(header, aliases):
    """把表头映射到字段名，返回 ({字段: 列号}, 缺失字段列表)。"""
    mapping = {}
    for idx, name in enumerate(header):
        key = (name or '').strip().lower()
        if not key:
            continue
        for field, names in aliases.items():
            if key in names and field not in mapping:
                mapping[field] = idx
    missing = [field for field in aliases if field not in mapping]
    return mapping, missing


def _cell(row, idx):
    return row[idx].strip() if idx < len(row) else ''


def parse_tickets_csv(text):
    """解析磅单 CSV，返回 ([(单号, 整数公斤)], [错误信息])。

    同一文件内重复单号以最后一行为准。
    """
    grid = _read_grid(text)
    if not grid:
        return [], ['文件为空或没有有效行']
    mapping, missing = _map_headers(grid[0], TICKET_HEADERS)
    if missing:
        return [], ['磅单 CSV 缺少表头列：' + '、'.join(missing)
                    + '（需要 ticket_no/单号 与 weight_kg/重量）']

    tickets = {}
    errors = []
    for lineno, row in enumerate(grid[1:], start=2):
        ticket_no = _cell(row, mapping['ticket_no'])
        raw_weight = _cell(row, mapping['weight_kg'])
        if not ticket_no:
            errors.append(f'第 {lineno} 行：单号为空，已跳过')
            continue
        try:
            weight = int(raw_weight)
        except ValueError:
            errors.append(f'第 {lineno} 行：重量 "{raw_weight}" 不是整数公斤，已跳过')
            continue
        if weight < 0:
            errors.append(f'第 {lineno} 行：重量不能为负，已跳过')
            continue
        tickets[ticket_no] = weight
    return sorted(tickets.items()), errors


def parse_handovers_csv(text):
    """解析交接单 CSV，返回 ([交接单 dict], [错误信息])。

    交接单 dict 键：handover_no 与四个磅单号字段。
    同一文件内重复交接号以最后一行为准；磅单是否存在由导入方校验。
    """
    grid = _read_grid(text)
    if not grid:
        return [], ['文件为空或没有有效行']
    mapping, missing = _map_headers(grid[0], HANDOVER_HEADERS)
    if missing:
        return [], ['交接单 CSV 缺少表头列：' + '、'.join(missing)
                    + '（需要 交接号 与 发/收两端的毛重、皮重磅单号）']

    handovers = {}
    errors = []
    for lineno, row in enumerate(grid[1:], start=2):
        record = {field: _cell(row, idx) for field, idx in mapping.items()}
        empty = [field for field, value in record.items() if not value]
        if empty:
            errors.append(f'第 {lineno} 行：字段 {"、".join(empty)} 为空，已跳过')
            continue
        handovers[record['handover_no']] = record
    return [handovers[key] for key in sorted(handovers)], errors


def parse_scale_sequence_csv(text):
    """解析该秤磅单序列 CSV（单列，按打印顺序）。

    返回 (单号列表, [错误信息])。单号不得重复，最多 400 张；
    出现重复或超限时返回 ([], [错误])，避免拿不完整的序列去核查。
    """
    grid = _read_grid(text)
    if not grid:
        return [], ['文件为空或没有有效行']
    mapping, missing = _map_headers(grid[0], SCALE_SEQUENCE_HEADERS)
    if missing:
        return [], ['该秤磅单序列 CSV 缺少表头列：' + '、'.join(missing)
                    + '（需要 ticket_no/单号）']

    numbers = []
    seen = set()
    errors = []
    for lineno, row in enumerate(grid[1:], start=2):
        ticket_no = _cell(row, mapping['ticket_no'])
        if not ticket_no:
            errors.append(f'第 {lineno} 行：单号为空，已跳过')
            continue
        if ticket_no in seen:
            errors.append(f'第 {lineno} 行：单号 {ticket_no} 重复，序列必须不重复')
            continue
        seen.add(ticket_no)
        numbers.append(ticket_no)

    if len(numbers) > MAX_SCALE_SEQUENCE:
        errors.append(f'磅单序列共 {len(numbers)} 张，超过 {MAX_SCALE_SEQUENCE} 张上限')
    if errors:
        return [], errors
    if not numbers:
        return [], ['没有有效的磅单号']
    return numbers, []


def parse_spot_checks_csv(text):
    """解析抽验 CSV，返回 ([(交接号, side, 核准净重)], [错误信息])。

    side 归一为 'sender' / 'receiver'；核准净重必须为非负整数公斤。
    同一（交接号, side）重复出现且数值不同视为矛盾，整份文件不采用。
    """
    grid = _read_grid(text)
    if not grid:
        return [], ['文件为空或没有有效行']
    mapping, missing = _map_headers(grid[0], SPOT_CHECK_HEADERS)
    if missing:
        return [], ['抽验 CSV 缺少表头列：' + '、'.join(missing)
                    + '（需要 交接号、发方或收方、核准净重）']

    checks = {}
    errors = []
    for lineno, row in enumerate(grid[1:], start=2):
        handover_no = _cell(row, mapping['handover_no'])
        raw_side = _cell(row, mapping['side'])
        raw_net = _cell(row, mapping['approved_net_kg'])
        if not handover_no:
            errors.append(f'第 {lineno} 行：交接号为空，已跳过')
            continue
        side = raw_side.strip().lower()
        matched = [key for key, aliases in SIDE_ALIASES.items() if side in aliases]
        if len(matched) != 1:
            errors.append(f'第 {lineno} 行：发方或收方 "{raw_side}" 无法识别，'
                          '请填 发方/收方（或 sender/receiver）')
            continue
        side = matched[0]
        try:
            net = int(raw_net)
        except ValueError:
            errors.append(f'第 {lineno} 行：核准净重 "{raw_net}" 不是整数公斤，已跳过')
            continue
        if net < 0:
            errors.append(f'第 {lineno} 行：核准净重不能为负，已跳过')
            continue
        key = (handover_no, side)
        if key in checks and checks[key] != net:
            errors.append(f'第 {lineno} 行：交接单 {handover_no} 的'
                          f'{"发方" if side == "sender" else "收方"}核准净重'
                          f'前后矛盾（{checks[key]} / {net}）')
            continue
        checks[key] = net

    if errors:
        return [], errors
    if not checks:
        return [], ['抽验 CSV 没有有效记录（至少要有一笔抽验）']
    return [(no, side, net) for (no, side), net in sorted(checks.items())], []
