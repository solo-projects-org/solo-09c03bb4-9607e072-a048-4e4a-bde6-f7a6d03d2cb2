"""CSV 解析：磅单与交接单导入。

磅单 CSV 列（表头支持中英文别名）：
    ticket_no, weight_kg        或    单号, 重量
交接单 CSV 列：
    handover_no, sender_gross_ticket, sender_tare_ticket,
    receiver_gross_ticket, receiver_tare_ticket
    或 交接号, 发方毛重磅单号, 发方皮重磅单号, 收方毛重磅单号, 收方皮重磅单号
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
