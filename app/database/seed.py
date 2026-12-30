"""运行 python -m app.database.seed 创建开发数据。重复执行只补缺失行。"""

from datetime import UTC, datetime, timedelta

from sqlalchemy.dialects.mysql import insert

from app.database.mysql import (
    create_db, inventory, items, logistics, metadata, orders, products, skus, users,
)


# 订单日期由本次执行时间推算。重复导入遇到同一主键时保留已有行，库存变动和原订单日期也会保留。
def seed(conn):
    now = datetime.now(UTC).replace(tzinfo=None, microsecond=0)
    records = {
        users: [("demo-a", "小林"), ("demo-b", "小周"), ("demo-empty", "新顾客")],
        products: [
            ("AIR-S", "听澜 Air S", "蓝牙耳机", "主动降噪、通透、普通", 8),
            ("AIR-LITE", "听澜 Air Lite", "蓝牙耳机", "仅通话降噪", 10),
        ],
        skus: [
            ("S-BLACK", "AIR-S", "黑色", 39900),
            ("S-WHITE", "AIR-S", "白色", 39900),
            ("LITE-WHITE", "AIR-LITE", "白色", 23900),
        ],
        inventory: [("S-BLACK", 12), ("S-WHITE", 0), ("LITE-WHITE", 25)],
        orders: [
            ("A1001", "demo-a", "运输中", now - timedelta(days=1), None),
            ("A1002", "demo-a", "已签收", now - timedelta(days=6), now - timedelta(days=3)),
            ("A1003", "demo-a", "待发货", now, None),
            ("B2001", "demo-b", "已退货", now - timedelta(days=14), now - timedelta(days=10)),
            ("B2002", "demo-b", "已签收", now - timedelta(days=20), now - timedelta(days=16)),
        ],
        items: [
            ("A1001", "S-BLACK", 1, 37900), ("A1001", "LITE-WHITE", 1, 23900),
            ("A1002", "S-WHITE", 1, 39900), ("A1003", "LITE-WHITE", 2, 23900),
            ("B2001", "S-BLACK", 1, 39900), ("B2002", "LITE-WHITE", 1, 21900),
        ],
        logistics: [
            ("DEMO-101", "A1001", "包裹已抵达杭州分拨中心", now - timedelta(hours=2)),
            ("DEMO-102", "A1001", "第二个包裹已揽收", now - timedelta(hours=1)),
            ("DEMO-103", "A1002", "本人签收", now - timedelta(days=3)),
            ("DEMO-201", "B2001", "退货仓库已验收", now - timedelta(days=6)),
            ("DEMO-202", "B2002", "本人签收", now - timedelta(days=16)),
        ],
    }
    for table, rows in records.items():
        first_key = list(table.primary_key.columns)[0]
        statement = insert(table).values(rows)
        conn.execute(statement.on_duplicate_key_update({first_key.name: first_key}))


def main():
    engine = create_db()
    try:
        if not engine.url.database.endswith("_dev"):
            raise RuntimeError("示例数据只能导入名称以 _dev 结尾的开发库")
        metadata.create_all(engine)
        with engine.begin() as conn:
            seed(conn)
        print("ShopMind 开发库已初始化")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
