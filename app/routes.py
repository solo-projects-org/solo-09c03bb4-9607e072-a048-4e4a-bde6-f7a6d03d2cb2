import sqlite3

from flask import (Blueprint, current_app, flash, redirect, render_template,
                   request, send_from_directory, url_for)

from . import csvio, logic
from .db import get_db, load_handovers, load_tickets

bp = Blueprint('main', __name__)

MAX_FLASH_ERRORS = 10


def _flash_errors(errors):
    for message in errors[:MAX_FLASH_ERRORS]:
        flash(message, 'error')
    if len(errors) > MAX_FLASH_ERRORS:
        flash(f'……另有 {len(errors) - MAX_FLASH_ERRORS} 条错误未显示', 'error')


def _discrepancies(db):
    tickets = load_tickets(db)
    handovers = load_handovers(db)
    rows = logic.compute_discrepancies(tickets, handovers)
    return tickets, handovers, [r for r in rows if r['diff'] != 0]


@bp.route('/')
def index():
    db = get_db()
    tickets, handovers, discrepancies = _discrepancies(db)
    return render_template(
        'index.html',
        n_tickets=len(tickets),
        n_handovers=len(handovers),
        n_balanced=len(handovers) - len(discrepancies),
        discrepancies=discrepancies,
    )


@bp.route('/tickets')
def tickets():
    db = get_db()
    tickets = load_tickets(db)
    handovers = load_handovers(db)
    ref_counts = {no: 0 for no in tickets}
    for h in handovers:
        for field in logic.TICKET_FIELDS:
            ref_counts[h[field]] = ref_counts.get(h[field], 0) + 1
    rows = [{'ticket_no': no, 'weight_kg': tickets[no],
             'ref_count': ref_counts.get(no, 0)}
            for no in sorted(tickets)]
    return render_template('tickets.html', rows=rows)


@bp.route('/handovers')
def handovers():
    db = get_db()
    tickets = load_tickets(db)
    handovers = load_handovers(db)
    nets = {r['handover_no']: r
            for r in logic.compute_discrepancies(tickets, handovers)}
    return render_template('handovers.html', handovers=handovers, nets=nets)


@bp.route('/handovers', methods=['POST'])
def add_handover():
    """补录交接单。"""
    db = get_db()
    form = {field: request.form.get(field, '').strip()
            for field in ('handover_no',) + logic.TICKET_FIELDS}
    if not all(form.values()):
        flash('请填写交接号以及发收两端的毛重、皮重磅单号', 'error')
        return redirect(url_for('main.handovers'))

    known = set(load_tickets(db))
    missing = sorted({form[f] for f in logic.TICKET_FIELDS} - known)
    if missing:
        flash('以下磅单不存在，请先导入磅单：' + '、'.join(missing), 'error')
        return redirect(url_for('main.handovers'))

    try:
        db.execute(
            'INSERT INTO handovers (handover_no, sender_gross_ticket,'
            ' sender_tare_ticket, receiver_gross_ticket, receiver_tare_ticket)'
            ' VALUES (?, ?, ?, ?, ?)',
            (form['handover_no'], form['sender_gross_ticket'],
             form['sender_tare_ticket'], form['receiver_gross_ticket'],
             form['receiver_tare_ticket']))
        db.commit()
    except sqlite3.IntegrityError:
        db.rollback()
        flash(f"交接单 {form['handover_no']} 已存在；"
              '如需修改请修正 CSV 后重新导入（按交接号覆盖）', 'error')
        return redirect(url_for('main.handovers'))

    flash(f"已补录交接单 {form['handover_no']}", 'success')
    return redirect(url_for('main.handovers'))


@bp.route('/handovers/<handover_no>/delete', methods=['POST'])
def delete_handover(handover_no):
    """删除补录错误的交接单（演示辅助）。"""
    db = get_db()
    cursor = db.execute('DELETE FROM handovers WHERE handover_no = ?',
                        (handover_no,))
    db.commit()
    if cursor.rowcount:
        flash(f'已删除交接单 {handover_no}', 'info')
    else:
        flash(f'交接单 {handover_no} 不存在', 'error')
    return redirect(url_for('main.handovers'))


@bp.route('/import')
def import_page():
    return render_template('import.html')


def _read_upload(field):
    file = request.files.get(field)
    if file is None or file.filename == '':
        flash('请选择要上传的 CSV 文件', 'error')
        return None
    try:
        return file.read().decode('utf-8-sig')
    except UnicodeDecodeError:
        flash('文件编码不是 UTF-8，请另存为 UTF-8 后重试', 'error')
        return None


@bp.route('/import/tickets', methods=['POST'])
def import_tickets():
    text = _read_upload('file')
    if text is None:
        return redirect(url_for('main.import_page'))
    rows, errors = csvio.parse_tickets_csv(text)
    if rows:
        db = get_db()
        db.executemany(
            'INSERT INTO tickets (ticket_no, weight_kg) VALUES (?, ?)'
            ' ON CONFLICT(ticket_no) DO UPDATE SET'
            ' weight_kg = excluded.weight_kg',
            rows)
        db.commit()
        flash(f'已导入/更新 {len(rows)} 张磅单', 'success')
    _flash_errors(errors)
    return redirect(url_for('main.tickets'))


@bp.route('/import/handovers', methods=['POST'])
def import_handovers():
    text = _read_upload('file')
    if text is None:
        return redirect(url_for('main.import_page'))
    rows, errors = csvio.parse_handovers_csv(text)
    db = get_db()
    known = set(load_tickets(db))
    valid = []
    for record in rows:
        missing = sorted({record[f] for f in logic.TICKET_FIELDS} - known)
        if missing:
            errors.append(f"交接单 {record['handover_no']}：磅单不存在 "
                          + '、'.join(missing) + '，已跳过')
        else:
            valid.append(record)
    if valid:
        db.executemany(
            'INSERT INTO handovers (handover_no, sender_gross_ticket,'
            ' sender_tare_ticket, receiver_gross_ticket, receiver_tare_ticket)'
            ' VALUES (:handover_no, :sender_gross_ticket, :sender_tare_ticket,'
            ' :receiver_gross_ticket, :receiver_tare_ticket)'
            ' ON CONFLICT(handover_no) DO UPDATE SET'
            ' sender_gross_ticket = excluded.sender_gross_ticket,'
            ' sender_tare_ticket = excluded.sender_tare_ticket,'
            ' receiver_gross_ticket = excluded.receiver_gross_ticket,'
            ' receiver_tare_ticket = excluded.receiver_tare_ticket',
            valid)
        db.commit()
        flash(f'已导入/更新 {len(valid)} 笔交接单', 'success')
    _flash_errors(errors)
    return redirect(url_for('main.handovers'))


@bp.route('/sample/<path:filename>')
def sample_file(filename):
    return send_from_directory(current_app.config['SAMPLE_DATA_DIR'],
                               filename, as_attachment=True)


@bp.route('/trial')
def trial():
    """试算：基于当前全部数据计算单磅单更正候选（只读，不落库）。"""
    db = get_db()
    tickets, handovers, discrepancies = _discrepancies(db)
    candidates = logic.find_candidates(tickets, handovers) if discrepancies else []
    return render_template('trial.html', discrepancies=discrepancies,
                           candidates=candidates)


@bp.route('/confirm', methods=['POST'])
def confirm():
    """确认候选：按当时全部交接单复核，成立则保存更正，否则退回。"""
    db = get_db()
    ticket_no = request.form.get('ticket_no', '').strip()
    try:
        new_weight = int(request.form.get('new_weight', '').strip())
    except ValueError:
        flash('建议重量格式不正确', 'error')
        return redirect(url_for('main.trial'))

    tickets = load_tickets(db)
    handovers = load_handovers(db)
    if ticket_no not in tickets:
        flash(f'磅单 {ticket_no} 不存在', 'error')
        return redirect(url_for('main.trial'))

    old_weight = tickets[ticket_no]
    if old_weight == new_weight:
        flash(f'磅单 {ticket_no} 当前重量已是 {new_weight} 公斤，无需重复更正',
              'info')
        return redirect(url_for('main.corrections'))

    ok, reason = logic.validate_correction(tickets, handovers,
                                           ticket_no, new_weight)
    if ok:
        db.execute('UPDATE tickets SET weight_kg = ? WHERE ticket_no = ?',
                   (new_weight, ticket_no))
        db.execute(
            'INSERT INTO corrections (ticket_no, old_weight_kg, new_weight_kg,'
            ' status, reason) VALUES (?, ?, ?, ?, ?)',
            (ticket_no, old_weight, new_weight, 'applied', ''))
        db.commit()
        flash(f'已保存更正：磅单 {ticket_no} '
              f'{old_weight} → {new_weight} 公斤', 'success')
        return redirect(url_for('main.corrections'))

    db.execute(
        'INSERT INTO corrections (ticket_no, old_weight_kg, new_weight_kg,'
        ' status, reason) VALUES (?, ?, ?, ?, ?)',
        (ticket_no, old_weight, new_weight, 'rejected', reason))
    db.commit()
    flash(f'已退回：{reason}。仍使用原磅单重量 {old_weight} 公斤。', 'error')
    return redirect(url_for('main.trial'))


@bp.route('/scale-audit')
def scale_audit():
    """地磅固定多记核查页（只读）。"""
    return render_template('scale_audit.html', result=None, form={})


@bp.route('/scale-audit', methods=['POST'])
def run_scale_audit():
    """按当次上传的两份 CSV 与现行磅单/交接数据核查，不写库。"""
    raw_over = request.form.get('over_kg', '').strip()
    form = {'over_kg': raw_over}
    try:
        over = int(raw_over)
    except ValueError:
        flash('多记的公斤数必须是整数', 'error')
        return render_template('scale_audit.html', result=None, form=form)

    sequence_text = _read_upload('sequence_file')
    if sequence_text is None:
        return render_template('scale_audit.html', result=None, form=form)
    spot_text = _read_upload('spot_file')
    if spot_text is None:
        return render_template('scale_audit.html', result=None, form=form)

    sequence, errors = csvio.parse_scale_sequence_csv(sequence_text)
    if errors:
        _flash_errors(errors)
        return render_template('scale_audit.html', result=None, form=form)
    spot_checks, errors = csvio.parse_spot_checks_csv(spot_text)
    if errors:
        _flash_errors(errors)
        return render_template('scale_audit.html', result=None, form=form)

    db = get_db()
    tickets = load_tickets(db)
    handovers = load_handovers(db)
    result = logic.analyze_scale_fault(tickets, handovers, sequence, over,
                                       spot_checks)
    result['n_sequence'] = len(sequence)
    result['n_spot_checks'] = len(spot_checks)
    result['side_labels'] = logic.SIDE_LABELS
    result['impact_labels'] = {
        logic.IMPACT_NONE: '始终不受影响',
        logic.IMPACT_ALWAYS: '必受影响',
        logic.IMPACT_POSSIBLE: '仅可能受影响',
    }
    return render_template('scale_audit.html', result=result, form=form)


@bp.route('/corrections')
def corrections():
    db = get_db()
    rows = db.execute(
        'SELECT id, ticket_no, old_weight_kg, new_weight_kg, status, reason,'
        ' created_at FROM corrections ORDER BY id DESC').fetchall()
    return render_template('corrections.html', rows=rows)


@bp.route('/reset', methods=['POST'])
def reset():
    """清空全部数据（演示辅助）。"""
    db = get_db()
    db.execute('DELETE FROM corrections')
    db.execute('DELETE FROM handovers')
    db.execute('DELETE FROM tickets')
    db.commit()
    flash('已清空全部数据', 'info')
    return redirect(url_for('main.import_page'))
