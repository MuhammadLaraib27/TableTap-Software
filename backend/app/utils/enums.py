# app/utils/enums.py

from enum import Enum

class OrderStatus(str, Enum):
    NEW = "new"
    PREPARING = "preparing"
    READY = "ready"
    SERVED = "served"
    CANCELLED = "cancelled"

class StaffRole(str, Enum):
    ADMIN = "admin"
    KITCHEN = "kitchen"
    WAITER = "waiter"   # opens/closes tables, records payments

ALLOWED_TRANSITIONS = {
    OrderStatus.NEW:       {OrderStatus.PREPARING, OrderStatus.CANCELLED},
    OrderStatus.PREPARING: {OrderStatus.READY, OrderStatus.CANCELLED},
    OrderStatus.READY:     {OrderStatus.SERVED, OrderStatus.CANCELLED},
    OrderStatus.SERVED:    set(),
    OrderStatus.CANCELLED: set(),
}

ACTIVE_STATUSES = [OrderStatus.NEW, OrderStatus.PREPARING, OrderStatus.READY]