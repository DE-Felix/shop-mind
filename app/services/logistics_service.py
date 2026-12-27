from datetime import UTC

from sqlalchemy import select

from app.database.mysql import logistics, orders


def shipment_rows(conn, user_id, order_id):
    query = (
        select(orders.c.status, logistics.c.tracking_no, logistics.c.progress, logistics.c.updated_at)
        .select_from(orders.outerjoin(logistics))
        .where(orders.c.user_id == user_id, orders.c.order_id == order_id)
        .order_by(logistics.c.updated_at.desc())
    )
    rows = conn.execute(query).mappings().all()
    if not rows:
        return None
    return {
        "status": rows[0].status,
        "packages": [
            {"tracking_no": row.tracking_no, "progress": row.progress,
             "updated_at": row.updated_at.replace(tzinfo=UTC).isoformat()}
            for row in rows if row.tracking_no
        ],
    }
