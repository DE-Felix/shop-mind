from sqlalchemy import select

from app.database.mysql import inventory, products, skus


def product_rows(conn, *, keyword="", max_price_fen=None, product_ids=None, in_stock=True):
    query = (
        select(products, skus.c.sku_id, skus.c.color, skus.c.price_fen, inventory.c.available)
        .select_from(products.join(skus).join(inventory))
        .order_by(skus.c.price_fen, skus.c.sku_id)
    )
    if keyword.strip():
        term = keyword.strip()
        query = query.where(
            products.c.name.contains(term, autoescape=True)
            | products.c.category.contains(term, autoescape=True)
            | products.c.product_id.contains(term, autoescape=True)
        )
    if max_price_fen is not None:
        if max_price_fen < 0:
            raise ValueError("价格上限不能为负")
        query = query.where(skus.c.price_fen <= max_price_fen)
    if product_ids is not None:
        query = query.where(products.c.product_id.in_(product_ids))
    if in_stock:
        query = query.where(inventory.c.available > 0)
    return [dict(row) for row in conn.execute(query.limit(50)).mappings()]
