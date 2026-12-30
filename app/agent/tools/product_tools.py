from langchain_core.tools import tool

from app.services.product_service import product_rows


# 三个工具共享查询服务。推荐只取有货商品，对比和库存查询包含缺货颜色，便于解释同款不同 SKU 的差异。
def product_tools(engine):
    @tool
    def search_products(keyword: str = "", max_price_yuan: int | None = None) -> list:
        """按商品名、型号或类别查询有货商品。预算输入整数元，price_fen 返回分。"""
        budget = None if max_price_yuan is None else max_price_yuan * 100
        with engine.connect() as conn:
            return product_rows(conn, keyword=keyword, max_price_fen=budget)

    @tool
    def compare_products(product_ids: list[str]) -> list:
        """按商品 ID 对比规格、普通模式续航、价格（分）和各颜色库存，包括缺货款。"""
        with engine.connect() as conn:
            return product_rows(conn, product_ids=product_ids, in_stock=False)

    @tool
    def check_inventory(product_id: str) -> list:
        """按商品 ID 查询各 SKU 的当前可售数量。"""
        with engine.connect() as conn:
            rows = product_rows(conn, product_ids=[product_id], in_stock=False)
            return [{k: row[k] for k in ("sku_id", "color", "available")} for row in rows]

    return [search_products, compare_products, check_inventory]
