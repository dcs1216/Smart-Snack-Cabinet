"""推播月結帳單。

    python monthly_bill.py            # 本月
    python monthly_bill.py 2026-12    # 指定月份
"""
import sys

import db
import line_client
from messages import monthly_summary

if __name__ == "__main__":
    db.init_db()
    month = sys.argv[1] if len(sys.argv) > 1 else db.current_month()
    line_client.push([{"type": "text", "text": monthly_summary(month)}])
