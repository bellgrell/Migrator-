"""生成用于演示的电商库迁移数据，并注入一组典型迁移缺陷。

源库与目标库都是 SQLite，但审计逻辑与连接器无关——换成 MySQL/PostgreSQL
时检查流程完全一致。缺陷覆盖：漏行、改字段、多行、重复业务键、孤儿记录、
结构漂移、空值、分区缺口与多余表。
"""
from __future__ import annotations

import datetime as dt
import os
import random
import sqlite3
from typing import Dict, List, Tuple

DEMO_JOB_NAME = "示例：电商订单库迁移审计"
SCHEMA_SOURCE = {
    "customers": """
        CREATE TABLE customers (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            email TEXT NOT NULL,
            phone TEXT,
            city TEXT,
            created_at TEXT NOT NULL
        )""",
    "products": """
        CREATE TABLE products (
            id INTEGER PRIMARY KEY,
            sku TEXT NOT NULL,
            name TEXT NOT NULL,
            category TEXT,
            brand TEXT,
            price REAL NOT NULL,
            stock INTEGER NOT NULL,
            created_at TEXT NOT NULL
        )""",
    "orders": """
        CREATE TABLE orders (
            id INTEGER PRIMARY KEY,
            order_no TEXT NOT NULL,
            customer_id INTEGER NOT NULL,
            status TEXT NOT NULL,
            total_amount REAL NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )""",
    "order_items": """
        CREATE TABLE order_items (
            id INTEGER PRIMARY KEY,
            order_id INTEGER NOT NULL,
            product_id INTEGER NOT NULL,
            quantity INTEGER NOT NULL,
            unit_price REAL NOT NULL,
            created_at TEXT NOT NULL
        )""",
    "payments": """
        CREATE TABLE payments (
            id INTEGER PRIMARY KEY,
            order_id INTEGER NOT NULL,
            txn_ref TEXT NOT NULL,
            method TEXT NOT NULL,
            amount REAL,
            paid_at TEXT NOT NULL
        )""",
    "coupons": """
        CREATE TABLE coupons (
            id INTEGER PRIMARY KEY,
            code TEXT NOT NULL,
            discount REAL NOT NULL,
            expires_at TEXT NOT NULL
        )""",
}

CITIES = ["上海", "北京", "杭州", "深圳", "成都", "武汉", "南京", "广州"]
SURNAMES = ["王", "李", "张", "刘", "陈", "杨", "赵", "黄", "周", "吴"]
GIVEN = ["伟", "芳", "娜", "敏", "静", "磊", "洋", "勇", "艳", "杰", "涛", "明"]
CATEGORIES = ["数码", "家居", "服饰", "美妆", "食品", "图书"]
BRANDS = ["北辰", "云雀", "山岚", "远帆", "青禾", "拾光"]
PRODUCT_WORDS = ["无线耳机", "机械键盘", "保温杯", "香薰蜡烛", "帆布包", "跑步鞋", "咖啡豆", "台灯", "笔记本", "面膜"]
STATUSES = ["pending", "paid", "shipped", "completed", "cancelled"]
METHODS = ["alipay", "wechat", "card"]


def _iso(day: dt.datetime, hour: int = 10, minute: int = 0) -> str:
    return day.replace(hour=hour, minute=minute, second=0, microsecond=0).strftime("%Y-%m-%d %H:%M:%S")


def _build_source(path: str, rng: random.Random) -> Dict[str, List[tuple]]:
    if os.path.exists(path):
        os.remove(path)
    conn = sqlite3.connect(path)
    for ddl in SCHEMA_SOURCE.values():
        conn.execute(ddl)
    start = dt.datetime(2024, 5, 1)

    customers: List[tuple] = []
    for cid in range(1, 201):
        created = start - dt.timedelta(days=rng.randint(0, 120))
        customers.append(
            (
                cid,
                rng.choice(SURNAMES) + rng.choice(GIVEN),
                f"user{cid:04d}@example.com",
                f"13{rng.randint(100000000, 999999999)}",
                rng.choice(CITIES),
                _iso(created),
            )
        )
    conn.executemany("INSERT INTO customers VALUES (?,?,?,?,?,?)", customers)

    products: List[tuple] = []
    for pid in range(1, 41):
        products.append(
            (
                pid,
                f"SKU-{pid:04d}",
                rng.choice(PRODUCT_WORDS) + f" {rng.choice(['Pro', 'Air', 'Mini', 'Max'])}",
                rng.choice(CATEGORIES),
                rng.choice(BRANDS),
                round(rng.uniform(19, 899), 2),
                rng.randint(10, 500),
                _iso(start - dt.timedelta(days=rng.randint(30, 200))),
            )
        )
    conn.executemany("INSERT INTO products VALUES (?,?,?,?,?,?,?,?)", products)

    orders: List[tuple] = []
    items: List[tuple] = []
    payments: List[tuple] = []
    item_id = 0
    payment_id = 0
    for oid in range(1, 1201):
        created = start + dt.timedelta(days=rng.randint(0, 59), hours=rng.randint(0, 12))
        customer_id = rng.randint(1, 200)
        status = rng.choices(STATUSES, weights=[1, 4, 3, 4, 1])[0]
        chosen = rng.sample(range(1, 41), rng.randint(1, 4))
        line_total = 0.0
        for pid in chosen:
            item_id += 1
            quantity = rng.randint(1, 3)
            unit_price = round(products[pid - 1][5] * rng.choice([1.0, 1.0, 0.9]), 2)
            line_total += quantity * unit_price
            items.append(
                (
                    item_id,
                    oid,
                    pid,
                    quantity,
                    unit_price,
                    _iso(created, created.hour, created.minute),
                )
            )
        total = round(line_total, 2)
        order_no = f"SO{created:%Y%m%d}{oid:05d}"
        orders.append(
            (
                oid,
                order_no,
                customer_id,
                status,
                total,
                _iso(created, created.hour, created.minute),
                _iso(created, created.hour, created.minute),
            )
        )
        if status != "cancelled" and rng.random() < 0.92:
            payment_id += 1
            method = rng.choice(METHODS)
            payments.append(
                (
                    payment_id,
                    oid,
                    f"TXN{created:%Y%m%d}{payment_id:07d}",
                    method,
                    total if rng.random() > 0.03 else None,
                    _iso(created, min(23, created.hour + 1), created.minute),
                )
            )

    conn.executemany("INSERT INTO orders VALUES (?,?,?,?,?,?,?)", orders)
    conn.executemany("INSERT INTO order_items VALUES (?,?,?,?,?,?)", items)
    conn.executemany("INSERT INTO payments VALUES (?,?,?,?,?,?)", payments)
    for cid in range(1, 31):
        conn.execute(
            "INSERT INTO coupons VALUES (?,?,?,?)",
            (cid, f"CP{cid:04d}", round(rng.uniform(5, 50), 2), _iso(start + dt.timedelta(days=180))),
        )
    conn.commit()
    conn.close()
    return {
        "customers": customers,
        "products": products,
        "orders": orders,
        "items": items,
        "payments": payments,
    }


def _build_target(path: str, data: Dict[str, List[tuple]], rng: random.Random) -> None:
    if os.path.exists(path):
        os.remove(path)
    conn = sqlite3.connect(path)
    for name in ("customers", "orders", "order_items", "payments"):
        ddl = SCHEMA_SOURCE[name]
        if name == "products":
            continue
        conn.execute(ddl)
    # 结构漂移：目标库 products 漏掉 brand 字段
    conn.execute(
        """CREATE TABLE products (
            id INTEGER PRIMARY KEY,
            sku TEXT NOT NULL,
            name TEXT NOT NULL,
            category TEXT,
            price REAL NOT NULL,
            stock INTEGER NOT NULL,
            created_at TEXT NOT NULL
        )"""
    )
    conn.execute(
        """CREATE TABLE legacy_orders_archive (
            id INTEGER PRIMARY KEY,
            payload TEXT,
            archived_at TEXT
        )"""
    )
    conn.execute("INSERT INTO legacy_orders_archive VALUES (1, 'legacy batch', '2024-06-30 02:00:00')")

    customers = list(data["customers"])
    removed_customers = {7, 42}
    customers = [row for row in customers if row[0] not in removed_customers]
    customers = [
        (row[0], row[1], row[2], "13900000000" if row[0] == 15 else row[3], row[4], row[5])
        for row in customers
    ]
    for offset, cid in enumerate((9001, 9002, 9003), start=1):
        customers.append(
            (cid, f"影子客户{offset}", f"ghost{offset}@example.com", f"1380000000{offset}", "深圳", _iso(dt.datetime(2024, 6, 1)))
        )
    # 重复业务键：与 3 号客户邮箱相同
    duplicate_email = data["customers"][2][2]
    customers.append((9004, "重复邮箱客户", duplicate_email, "13700000000", "北京", _iso(dt.datetime(2024, 6, 2))))
    conn.executemany("INSERT INTO customers VALUES (?,?,?,?,?,?)", customers)

    products = []
    for row in data["products"]:
        pid, sku, name, category, brand, price, stock, created = row
        if pid in (5, 12):
            stock = max(0, stock - 37)
        products.append((pid, sku, name, category, price, stock, created))
    conn.executemany("INSERT INTO products VALUES (?,?,?,?,?,?,?)", products)

    removed_orders = {101, 102, 103, 214, 315, 416, 517, 618, 719, 820, 921, 1120}
    orders = [row for row in data["orders"] if row[0] not in removed_orders]
    # 2024-06-18 当天全部漏迁，制造分区缺口
    orders = [row for row in orders if not str(row[5]).startswith("2024-06-18")]
    changed_status = {110, 220, 330, 440, 550}
    changed_total = {660, 770}
    migrated_orders = []
    for row in orders:
        oid, order_no, customer_id, status, total, created, _updated = row
        if oid in changed_status:
            status = "completed" if status != "completed" else "paid"
        if oid in changed_total:
            total = round(total + 9.99, 2)
        # 迁移过程统一刷新了 updated_at —— 任务里把它配置为忽略列
        migrated_orders.append(
            (oid, order_no, customer_id, status, total, created, "2024-07-01 03:00:00")
        )
    orphan_order = (
        99001,
        "SO2024070199001",
        999999,
        "paid",
        199.0,
        "2024-07-01 09:00:00",
        "2024-07-01 09:00:00",
    )
    duplicate_order = (
        99002,
        data["orders"][99][1],
        12,
        "paid",
        88.0,
        "2024-07-01 09:10:00",
        "2024-07-01 09:10:00",
    )
    migrated_orders.extend([orphan_order, duplicate_order])
    conn.executemany("INSERT INTO orders VALUES (?,?,?,?,?,?,?)", migrated_orders)

    items = list(data["items"])
    missing_item_ids = set(rng.sample([row[0] for row in items], 3))
    changed_quantity = set(rng.sample([row[0] for row in items if row[0] not in missing_item_ids], 4))
    items = [row for row in items if row[0] not in missing_item_ids]
    migrated_items = [
        (
            row[0],
            row[1],
            row[2],
            row[3] + 2 if row[0] in changed_quantity else row[3],
            row[4],
            row[5],
        )
        for row in items
    ]
    migrated_items.append(
        (990001, 101, 3, 1, 29.9, "2024-07-01 09:20:00")
    )
    conn.executemany("INSERT INTO order_items VALUES (?,?,?,?,?,?)", migrated_items)

    payments = list(data["payments"])
    removed_payment = {p for p in (10, 200, 350) if p <= len(payments)}
    payments = [row for row in payments if row[0] not in removed_payment]
    migrated_payments = []
    for row in payments:
        pid, order_id, txn_ref, method, amount, paid_at = row
        if pid == 66:
            amount = None
        migrated_payments.append((pid, order_id, txn_ref, method, amount, paid_at))
    # 迁移重复装载：同一 txn_ref 被写入两次
    original = next(row for row in payments if row[0] == 500)
    migrated_payments.append(
        (990002, original[1], original[2], original[3], original[4], original[5])
    )
    conn.executemany("INSERT INTO payments VALUES (?,?,?,?,?,?)", migrated_payments)

    conn.commit()
    conn.close()


def _table_configs() -> List[dict]:
    common = ["presence", "schema", "count", "hash", "columns", "duplicates", "relations", "diff"]
    return [
        {
            "name": "customers",
            "pk": ["id"],
            "unique_keys": [["email"]],
            "checks": common,
        },
        {
            "name": "products",
            "pk": ["id"],
            "unique_keys": [["sku"]],
            "checks": common,
        },
        {
            "name": "orders",
            "pk": ["id"],
            "unique_keys": [["order_no"]],
            "ignore_columns": ["updated_at"],
            "partition": {"column": "created_at", "grain": "day"},
            "relations": [
                {"columns": ["customer_id"], "ref_table": "customers", "ref_columns": ["id"]}
            ],
            "checks": common + ["partition"],
        },
        {
            "name": "order_items",
            "pk": ["id"],
            "relations": [
                {"columns": ["order_id"], "ref_table": "orders", "ref_columns": ["id"]},
                {"columns": ["product_id"], "ref_table": "products", "ref_columns": ["id"]},
            ],
            "checks": common,
        },
        {
            "name": "payments",
            "pk": ["id"],
            "unique_keys": [["txn_ref"]],
            "relations": [
                {"columns": ["order_id"], "ref_table": "orders", "ref_columns": ["id"]}
            ],
            "checks": common,
        },
    ]


def seed_demo(
    base_dir: str,
    data_dir: str,
    job_name: str = DEMO_JOB_NAME,
) -> Tuple[dict, dict]:
    """生成演示库，返回 (job_config, info)。"""
    demo_dir = os.path.join(data_dir, "demo")
    os.makedirs(demo_dir, exist_ok=True)
    source_path = os.path.join(demo_dir, "source.db")
    target_path = os.path.join(demo_dir, "target.db")
    rng = random.Random(20240601)
    data = _build_source(source_path, rng)
    _build_target(target_path, data, rng)

    def rel(path: str) -> str:
        value = os.path.relpath(path, base_dir)
        return path if value.startswith("..") else value

    job = {
        "name": job_name,
        "source": {"type": "sqlite", "path": rel(source_path)},
        "target": {"type": "sqlite", "path": rel(target_path)},
        "options": {
            "sample_limit": 30,
            "redact": True,
            "diff_max_rows": 50000,
            "inventory": True,
            "ignore_tables": ["*_staging", "*_tmp", "*_temp", "*_backup", "*_bak", "sqlite_*"],
        },
        "tables": _table_configs(),
    }
    info = {
        "source": job["source"]["path"],
        "target": job["target"]["path"],
        "tables": len(job["tables"]),
        "source_rows": len(data["customers"])
        + len(data["products"])
        + len(data["orders"])
        + len(data["items"])
        + len(data["payments"]),
    }
    return job, info
