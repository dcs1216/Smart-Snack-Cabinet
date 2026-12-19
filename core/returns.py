"""Atomic loss and return operations. No automatic reconciliation of old events."""
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone, timedelta

from .database import DEFAULT_DATABASE_PATH, connect_database
from .inventory import find_available_candidates
from .recognition import identify_products


def month_now():
    return datetime.now(timezone(timedelta(hours=8))).strftime('%Y-%m')


def _validate(items):
    if not items or any(type(p) is not int or type(q) is not int or q <= 0 for p,q in items.items()):
        raise ValueError('商品及數量不合法')


def _quantities(candidate):
    return Counter(p['id'] for p in candidate['products'])


def _names(c, items):
    names = []
    for p,q in items.items():
        row = c.execute('SELECT name FROM products WHERE id=?', (p,)).fetchone()
        if row is None:
            raise ValueError('商品不存在')
        names.extend([row['name']]*q)
    return tuple(names)


def _apply_loss(c, event_id, items):
    _validate(items)
    for p,q in items.items():
        row = c.execute('SELECT stock_quantity,unit_price FROM products WHERE id=?',(p,)).fetchone()
        if row is None or row['stock_quantity'] < q:
            raise ValueError('庫存不足或商品不存在')
        c.execute('INSERT INTO loss_items VALUES (?,?,?,?)',(event_id,p,q,row['unit_price']))
        c.execute('UPDATE products SET stock_quantity=stock_quantity-? WHERE id=?',(q,p))
    c.execute("UPDATE events SET status='unclaimed',reason='loss_recorded' WHERE id=?",(event_id,))
    return _names(c,items)


def settle_loss(event_id, delta, *, database_path=DEFAULT_DATABASE_PATH):
    """Only a still-pending, anonymous alert can be finalized. delta=None means unstable."""
    with closing(connect_database(database_path)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        e=c.execute('SELECT * FROM events WHERE id=?',(event_id,)).fetchone()
        if not e or e['event_type']!='unauthorized_removal' or e['status']!='pending' or e['user_id'] is not None:
            raise ValueError('異常事件已處理或不存在')
        candidates=find_available_candidates(c,delta) if delta is not None else []
        c.execute('UPDATE events SET weight_diff_g=? WHERE id=?',(delta,event_id))
        if len(candidates)==1:
            return _apply_loss(c,event_id,_quantities(candidates[0]))
        reason='loss_unstable' if delta is None else ('loss_multiple_candidates' if candidates else 'loss_no_candidate')
        c.execute("UPDATE events SET status='unclaimed',reason=? WHERE id=?",(reason,event_id))
        return ()


def confirm_loss(event_id, items, *, database_path=DEFAULT_DATABASE_PATH):
    with closing(connect_database(database_path)) as c,c:
        c.execute('BEGIN IMMEDIATE')
        e=c.execute('SELECT * FROM events WHERE id=?',(event_id,)).fetchone()
        if not e or e['status']!='unclaimed' or e['user_id'] is not None or e['reason'] not in ('loss_unstable','loss_multiple_candidates','loss_no_candidate'):
            raise ValueError('不是待處理的庫存損失事件')
        return _apply_loss(c,event_id,items)


def return_loss(event_id, *, database_path=DEFAULT_DATABASE_PATH):
    """Explicit admin confirmation, full event only; never infer from idle weight gain."""
    with closing(connect_database(database_path)) as c,c:
        c.execute('BEGIN IMMEDIATE')
        e=c.execute('SELECT * FROM events WHERE id=?',(event_id,)).fetchone()
        if not e or e['status']!='unclaimed' or e['reason']!='loss_recorded' or e['user_id'] is not None:
            raise ValueError('不是已扣庫存且尚未歸還的異常事件')
        items=dict(c.execute('SELECT product_id,quantity FROM loss_items WHERE event_id=?',(event_id,)))
        _validate(items)
        c.execute('INSERT INTO loss_returns(event_id) VALUES (?)',(event_id,))
        for p,q in items.items():
            c.execute('UPDATE products SET stock_quantity=stock_quantity+? WHERE id=?',(q,p))
        c.execute("UPDATE events SET status='resolved',reason='loss_returned' WHERE id=?",(event_id,))
        return _names(c,items)


def _available_lots(c,user_id,product_id,month):
    return c.execute('''SELECT ti.transaction_id,ti.unit_price,
        ti.quantity-COALESCE((SELECT SUM(ri.quantity) FROM return_items ri
          WHERE ri.transaction_id=ti.transaction_id AND ri.product_id=ti.product_id),0) AS remaining
        FROM transaction_items ti JOIN transactions t ON t.id=ti.transaction_id
        WHERE t.user_id=? AND ti.product_id=? AND strftime('%Y-%m',t.occurred_at,'+8 hours')=?
        ORDER BY t.occurred_at DESC,t.id DESC''',(user_id,product_id,month)).fetchall()


def _record_return(c, request_id,user_id,items,event_id=None):
    _validate(items)
    existing=c.execute('SELECT * FROM returns WHERE request_id=?',(request_id,)).fetchone()
    if existing:
        old=dict(c.execute('SELECT product_id,SUM(quantity) FROM return_items WHERE return_id=? GROUP BY product_id',(existing['id'],)))
        if existing['user_id']!=user_id or existing['event_id']!=event_id or old!=dict(items):
            raise ValueError('歸還識別碼已使用')
        return existing['id'],existing['total_refund'],_names(c,items)
    if event_id is not None:
        e=c.execute('SELECT * FROM events WHERE id=?',(event_id,)).fetchone()
        if not e or e['status']!='pending' or e['user_id']!=user_id or not (e['reason'] or '').startswith('return_'):
            raise ValueError('不是待確認歸還事件')
    # The current project does not track payment settlement. Only current-month
    # purchases may be returned; operator must ensure the month is not settled.
    month=month_now()
    lots=[]
    for p,q in items.items():
        remaining=q
        for lot in _available_lots(c,user_id,p,month):
            n=min(remaining,max(0,lot['remaining']))
            if n:
                lots.append((lot['transaction_id'],p,n,lot['unit_price']))
                remaining-=n
            if not remaining: break
        if remaining:
            raise ValueError('超過本人本月尚可歸還的數量')
    total=sum(q*price for _,_,q,price in lots)
    rid=c.execute('INSERT INTO returns(request_id,user_id,event_id,total_refund) VALUES (?,?,?,?)',(request_id,user_id,event_id,total)).lastrowid
    c.executemany('INSERT INTO return_items VALUES (?,?,?,?,?)',[(rid,*lot) for lot in lots])
    c.executemany('UPDATE products SET stock_quantity=stock_quantity+? WHERE id=?',[(q,p) for p,q in items.items()])
    if event_id is not None:
        c.execute("UPDATE events SET status='resolved',reason='return_confirmed' WHERE id=?",(event_id,))
    return rid,total,_names(c,items)


def record_return(request_id,user_id,items,*,event_id=None,database_path=DEFAULT_DATABASE_PATH):
    with closing(connect_database(database_path)) as c,c:
        c.execute('BEGIN IMMEDIATE')
        return _record_return(c,request_id,user_id,items,event_id)


def recognize_return(request_id,user_id,delta,*,database_path=DEFAULT_DATABASE_PATH):
    with closing(connect_database(database_path)) as c,c:
        c.execute('BEGIN IMMEDIATE')
        # Include zero-stock products, and do not discard physically plausible
        # candidates merely because this user has not purchased them.
        candidates=identify_products(delta,connection=c)
        if len(candidates)!=1:
            raise ValueError('return_multiple_candidates' if candidates else 'return_no_candidate')
        return _record_return(c,request_id,user_id,_quantities(candidates[0]))
