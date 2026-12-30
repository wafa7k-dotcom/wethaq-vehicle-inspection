"""مثيل واحد مشترك لـ Limiter - يُستورد من main.py وأي راوتر يحتاج تحديد معدّل طلبات."""

from slowapi import Limiter
from slowapi.util import get_remote_address

limiter = Limiter(key_func=get_remote_address)
