"""业务数据库连接与表结构。金额使用人民币分，时间统一存 UTC。"""

from sqlalchemy import (
    JSON, URL, CheckConstraint, Column, DateTime, ForeignKey, Integer, MetaData,
    String, Table, Text, create_engine, func,
)

from app import config


# 统一构造连接 URL 并设置数据库会话时区。服务层按 UTC 读写，涉及北京时间的业务在查询边界换算。
def create_db():
    if not config.DB_PASSWORD:
        raise RuntimeError("请在项目 .env 设置 SHOP_DB_PASSWORD")
    url = URL.create("mysql+pymysql", username=config.DB_USER, password=config.DB_PASSWORD,
                     host=config.DB_HOST, port=int(config.DB_PORT), database=config.DB_NAME,
                     query={"charset": "utf8mb4"})
    return create_engine(url, pool_pre_ping=True, pool_timeout=10, connect_args={
        "connect_timeout": 5, "read_timeout": 10, "write_timeout": 10,
        "init_command": "SET time_zone = '+00:00'",
    })


metadata = MetaData()
users = Table(
    "users", metadata,
    Column("user_id", String(40), primary_key=True),
    Column("nickname", String(64), nullable=False),
)
preferences = Table(
    "user_preferences", metadata,
    Column("user_id", ForeignKey("users.user_id"), primary_key=True),
    Column("data", JSON, nullable=False),
)
products = Table(
    "products", metadata,
    Column("product_id", String(40), primary_key=True),
    Column("name", String(128), nullable=False),
    Column("category", String(64), nullable=False),
    Column("noise_mode", String(80), nullable=False),
    Column("battery_hours", Integer, nullable=False),
)
skus = Table(
    "product_skus", metadata,
    Column("sku_id", String(64), primary_key=True),
    Column("product_id", ForeignKey("products.product_id"), nullable=False),
    Column("color", String(32), nullable=False),
    Column("price_fen", Integer, nullable=False),
    CheckConstraint("price_fen >= 0"),
)
inventory = Table(
    "inventory", metadata,
    Column("sku_id", ForeignKey("product_skus.sku_id"), primary_key=True),
    Column("available", Integer, nullable=False),
    CheckConstraint("available >= 0"),
)
orders = Table(
    "orders", metadata,
    Column("order_id", String(40), primary_key=True),
    Column("user_id", ForeignKey("users.user_id"), nullable=False, index=True),
    Column("status", String(32), nullable=False),
    Column("created_at", DateTime, nullable=False),
    Column("delivered_at", DateTime),
)
items = Table(
    "order_items", metadata,
    Column("order_id", ForeignKey("orders.order_id"), primary_key=True),
    Column("sku_id", ForeignKey("product_skus.sku_id"), primary_key=True),
    Column("quantity", Integer, nullable=False),
    Column("unit_price_fen", Integer, nullable=False),
    CheckConstraint("quantity > 0 AND unit_price_fen >= 0"),
)
logistics = Table(
    "logistics", metadata,
    Column("tracking_no", String(64), primary_key=True),
    Column("order_id", ForeignKey("orders.order_id"), nullable=False),
    Column("progress", String(200), nullable=False),
    Column("updated_at", DateTime, nullable=False),
)
conversations = Table(
    "conversations", metadata,
    Column("conversation_id", String(64), primary_key=True),
    Column("user_id", ForeignKey("users.user_id"), nullable=False, index=True),
    Column("created_at", DateTime, nullable=False, server_default=func.current_timestamp()),
)
messages = Table(
    "messages", metadata,
    Column("message_id", Integer, primary_key=True),
    Column("conversation_id", ForeignKey("conversations.conversation_id"), nullable=False),
    Column("role", String(16), nullable=False),
    Column("content", Text, nullable=False),
    Column("created_at", DateTime, nullable=False, server_default=func.current_timestamp()),
)
# 一轮记录同时关联问题与答案。会话 ID 和请求号构成主键，断线重试可以找到这一轮保存的事件。
turns = Table(
    "chat_turns", metadata,
    Column("conversation_id", ForeignKey("conversations.conversation_id"), primary_key=True),
    Column("request_id", String(36), primary_key=True),
    Column("question_id", ForeignKey("messages.message_id"), nullable=False),
    Column("answer_id", ForeignKey("messages.message_id"), nullable=False, unique=True),
    Column("state", JSON, nullable=False),
    Column("events", JSON, nullable=False),
)

# 一张确认卡只能产生一条记录。退货还按订单行去重，工单允许多个 NULL。
cases = Table(
    "support_cases", metadata,
    Column("case_id", String(40), primary_key=True),
    Column("conversation_id", ForeignKey("conversations.conversation_id"), nullable=False),
    Column("user_id", ForeignKey("users.user_id"), nullable=False, index=True),
    Column("action_id", String(36), unique=True, nullable=False),
    Column("kind", String(16), nullable=False),
    Column("active_item", String(96), unique=True),
    Column("details", JSON, nullable=False),
    Column("status", String(20), nullable=False),
    Column("created_at", DateTime, nullable=False, server_default=func.current_timestamp()),
)
