import copy
import math
import os
import threading
import webbrowser
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from flask import Flask, flash, redirect, render_template, request, url_for
import mysql.connector
from mysql.connector import Error

app = Flask(__name__)
app.secret_key = os.getenv("FLASK_SECRET_KEY", "change-me")

DB_CONFIG = {
    "host": os.getenv("DB_HOST", "localhost"),
    "user": os.getenv("DB_USER", "root"),
    "password": os.getenv("DB_PASSWORD", ""),
    "database": os.getenv("DB_NAME", "smart_alert_inventory"),
    "port": int(os.getenv("DB_PORT", "3306")),
}

REFERENCE_SOURCES = {
    "products": {
        "query": "SELECT product_id AS value, CONCAT(product_name, ' (', sku_code, ')') AS label FROM products ORDER BY product_name",
    },
    "category": {
        "query": "SELECT category_id AS value, category_name AS label FROM category ORDER BY category_name",
    },
    "warehouse": {
        "query": "SELECT warehouse_id AS value, CONCAT(warehouse_name, ' - ', COALESCE(location, 'No location')) AS label FROM warehouse ORDER BY warehouse_name",
    },
    "stock": {
        "query": """
            SELECT
                s.stock_id AS value,
                CONCAT(
                    'Stock #', s.stock_id, ' - ',
                    COALESCE(p.product_name, 'Unknown Product'),
                    ' @ ',
                    COALESCE(w.warehouse_name, 'Unknown Warehouse')
                ) AS label
            FROM stock s
            LEFT JOIN products p ON p.product_id = s.product_id
            LEFT JOIN warehouse w ON w.warehouse_id = s.warehouse_id
            ORDER BY s.stock_id
        """,
    },
    "suppliers": {
        "query": "SELECT supplier_id AS value, supplier_name AS label FROM suppliers ORDER BY supplier_name",
    },
    "users": {
        "query": "SELECT user_id AS value, CONCAT(username, ' (', role, ')') AS label FROM users ORDER BY username",
    },
    "orders": {
        "query": "SELECT order_id AS value, CONCAT('Order #', order_id, ' - ', status) AS label FROM purchase_orders ORDER BY order_id DESC",
    },
}

ENTITY_CONFIG = {
    "products": {
        "title": "Products",
        "table": "products",
        "pk": "product_id",
        "display_columns": ["product_id", "sku_code", "product_name", "price", "category_id"],
        "fields": [
            {"name": "product_id", "label": "Product ID", "type": "int", "required": True},
            {"name": "sku_code", "label": "SKU Code", "type": "text", "required": True},
            {"name": "product_name", "label": "Product Name", "type": "text", "required": True},
            {"name": "price", "label": "Price", "type": "decimal", "required": False},
            {"name": "category_id", "label": "Category", "type": "ref", "required": False, "ref": "category"},
        ],
    },
    "category": {
        "title": "Category",
        "table": "category",
        "pk": "category_id",
        "display_columns": ["category_id", "category_name"],
        "fields": [
            {"name": "category_id", "label": "Category ID", "type": "int", "required": True},
            {"name": "category_name", "label": "Category Name", "type": "text", "required": True},
        ],
    },
    "warehouse": {
        "title": "Warehouse",
        "table": "warehouse",
        "pk": "warehouse_id",
        "display_columns": ["warehouse_id", "warehouse_name", "location"],
        "fields": [
            {"name": "warehouse_id", "label": "Warehouse ID", "type": "int", "required": True},
            {"name": "warehouse_name", "label": "Warehouse Name", "type": "text", "required": True},
            {"name": "location", "label": "Location", "type": "text", "required": False},
        ],
    },
    "stock": {
        "title": "Stock",
        "table": "stock",
        "pk": "stock_id",
        "display_columns": [
            "stock_id",
            "product_name",
            "warehouse_name",
            "quantity",
            "reorder_level",
            "critical_level",
            "expiry_date",
            "status",
        ],
        "select_sql": """
            SELECT
                s.stock_id,
                s.product_id,
                s.warehouse_id,
                p.product_name,
                w.warehouse_name,
                s.quantity,
                s.reorder_level,
                s.critical_level,
                s.expiry_date,
                CASE
                    WHEN s.quantity <= s.critical_level THEN 'CRITICAL'
                    WHEN s.quantity <= s.reorder_level THEN 'LOW'
                    ELSE 'OK'
                END AS status
            FROM stock s
            LEFT JOIN products p ON p.product_id = s.product_id
            LEFT JOIN warehouse w ON w.warehouse_id = s.warehouse_id
        """,
        "filter_map": {
            "stock_id": "s.stock_id",
            "product_name": "p.product_name",
            "warehouse_name": "w.warehouse_name",
            "quantity": "s.quantity",
            "reorder_level": "s.reorder_level",
            "critical_level": "s.critical_level",
            "expiry_date": "s.expiry_date",
        },
        "fields": [
            {"name": "stock_id", "label": "Stock ID", "type": "int", "required": True},
            {"name": "product_id", "label": "Product", "type": "ref", "required": False, "ref": "products"},
            {"name": "warehouse_id", "label": "Warehouse", "type": "ref", "required": False, "ref": "warehouse"},
            {"name": "quantity", "label": "Quantity", "type": "int", "required": False},
            {"name": "reorder_level", "label": "Reorder Level", "type": "int", "required": True},
            {"name": "critical_level", "label": "Critical Level", "type": "int", "required": True},
            {"name": "expiry_date", "label": "Expiry Date", "type": "date", "required": False},
        ],
    },
    "alerts": {
        "title": "Alerts",
        "table": "stock_alerts",
        "pk": "alert_id",
        "display_columns": ["alert_id", "stock_id", "alert_type", "alert_date"],
        "fields": [
            {"name": "stock_id", "label": "Stock Item", "type": "ref", "required": False, "ref": "stock"},
            {
                "name": "alert_type",
                "label": "Alert Type",
                "type": "select",
                "options": ["LOW", "CRITICAL"],
                "required": True,
            },
            {"name": "alert_date", "label": "Alert Date", "type": "date", "required": True},
        ],
    },
    "transactions": {
        "title": "Transactions",
        "table": "inventory_transaction",
        "pk": "transaction_id",
        "display_columns": [
            "transaction_id",
            "stock_id",
            "user_id",
            "transaction_type",
            "quantity",
            "transaction_date",
        ],
        "fields": [
            {"name": "transaction_id", "label": "Transaction ID", "type": "int", "required": True},
            {"name": "stock_id", "label": "Stock Item", "type": "ref", "required": False, "ref": "stock"},
            {"name": "user_id", "label": "User", "type": "ref", "required": False, "ref": "users"},
            {
                "name": "transaction_type",
                "label": "Type",
                "type": "select",
                "options": ["IN", "OUT", "ADJUSTMENT"],
                "required": True,
            },
            {"name": "quantity", "label": "Quantity", "type": "int", "required": False},
            {"name": "transaction_date", "label": "Transaction Date", "type": "date", "required": True},
        ],
    },
    "orders": {
        "title": "Orders",
        "table": "purchase_orders",
        "pk": "order_id",
        "display_columns": ["order_id", "supplier_id", "order_date", "expected_delivery", "status"],
        "fields": [
            {"name": "order_id", "label": "Order ID", "type": "int", "required": True},
            {"name": "supplier_id", "label": "Supplier", "type": "ref", "required": False, "ref": "suppliers"},
            {"name": "order_date", "label": "Order Date", "type": "date", "required": True},
            {"name": "expected_delivery", "label": "Expected Delivery", "type": "date", "required": False},
            {
                "name": "status",
                "label": "Status",
                "type": "select",
                "options": ["PENDING", "APPROVED", "DELIVERED", "CANCELLED"],
                "required": True,
            },
        ],
    },
    "order_details": {
        "title": "Order Details",
        "table": "purchase_order_details",
        "pk": "order_detail_id",
        "display_columns": ["order_detail_id", "order_id", "product_id", "order_quantity"],
        "fields": [
            {"name": "order_detail_id", "label": "Order Detail ID", "type": "int", "required": True},
            {"name": "order_id", "label": "Order", "type": "ref", "required": False, "ref": "orders"},
            {"name": "product_id", "label": "Product", "type": "ref", "required": False, "ref": "products"},
            {"name": "order_quantity", "label": "Order Quantity", "type": "int", "required": False},
        ],
    },
    "suppliers": {
        "title": "Suppliers",
        "table": "suppliers",
        "pk": "supplier_id",
        "display_columns": ["supplier_id", "supplier_name", "delivery_days", "street", "city", "state", "pincode"],
        "fields": [
            {"name": "supplier_id", "label": "Supplier ID", "type": "int", "required": True},
            {"name": "supplier_name", "label": "Supplier Name", "type": "text", "required": True},
            {"name": "delivery_days", "label": "Delivery Days", "type": "int", "required": False},
            {"name": "street", "label": "Street", "type": "text", "required": False},
            {"name": "city", "label": "City", "type": "text", "required": False},
            {"name": "state", "label": "State", "type": "text", "required": False},
            {"name": "pincode", "label": "Pincode", "type": "text", "required": False},
        ],
    },
    "users": {
        "title": "Users",
        "table": "users",
        "pk": "user_id",
        "display_columns": ["user_id", "username", "role"],
        "fields": [
            {"name": "user_id", "label": "User ID", "type": "int", "required": True},
            {"name": "username", "label": "Username", "type": "text", "required": True},
            {
                "name": "role",
                "label": "Role",
                "type": "select",
                "options": ["ADMIN", "MANAGER", "STAFF"],
                "required": True,
            },
        ],
    },
}


def db():
    return mysql.connector.connect(**DB_CONFIG)


def parse_value(field, raw_value):
    value = (raw_value or "").strip()
    if not value:
        if field.get("required"):
            raise ValueError(f"{field['label']} is required")
        return None

    field_type = field.get("type", "text")

    if field_type in {"int", "ref"}:
        try:
            return int(value)
        except ValueError as exc:
            raise ValueError(f"{field['label']} must be a whole number") from exc

    if field_type == "decimal":
        try:
            return Decimal(value)
        except InvalidOperation as exc:
            raise ValueError(f"{field['label']} must be a valid number") from exc

    return value


def parse_float(raw_value, label):
    value = (raw_value or "").strip()
    if not value:
        raise ValueError(f"{label} is required")
    try:
        return float(value)
    except ValueError as exc:
        raise ValueError(f"{label} must be a valid number") from exc


def build_decision_lab(form_data=None):
    default_inputs = {
        "product_name": "",
        "daily_demand": "12",
        "lead_time_days": "5",
        "safety_days": "3",
        "current_stock": "90",
        "unit_cost": "450",
        "ordering_cost": "1200",
        "holding_rate": "18",
    }

    lab = {
        "inputs": default_inputs,
        "result": None,
        "error": None,
    }

    if not form_data:
        return lab

    inputs = {key: (form_data.get(key, default_inputs.get(key, "")) or "").strip() for key in default_inputs}
    lab["inputs"] = inputs

    try:
        product_name = inputs["product_name"] or "Selected Product"
        daily_demand = parse_float(inputs["daily_demand"], "Daily demand")
        lead_time_days = parse_float(inputs["lead_time_days"], "Lead time")
        safety_days = parse_float(inputs["safety_days"], "Safety buffer days")
        current_stock = parse_float(inputs["current_stock"], "Current stock")
        unit_cost = parse_float(inputs["unit_cost"], "Unit cost")
        ordering_cost = parse_float(inputs["ordering_cost"], "Ordering cost")
        holding_rate = parse_float(inputs["holding_rate"], "Holding rate") / 100

        if daily_demand <= 0 or lead_time_days < 0 or safety_days < 0 or current_stock < 0 or unit_cost <= 0 or ordering_cost <= 0 or holding_rate <= 0:
            raise ValueError("All numeric inputs must be positive, and stock/lead time values cannot be negative")

        safety_stock = math.ceil(daily_demand * safety_days)
        reorder_point = math.ceil((daily_demand * lead_time_days) + safety_stock)
        annual_demand = daily_demand * 365
        annual_holding_cost = unit_cost * holding_rate
        eoq = math.ceil(math.sqrt((2 * annual_demand * ordering_cost) / annual_holding_cost))
        days_of_cover = round(current_stock / daily_demand, 1)
        target_stock = reorder_point + math.ceil(daily_demand * 7)
        recommended_order = max(0, math.ceil(max(eoq, target_stock - current_stock)))
        projected_stockout_date = date.today() + timedelta(days=max(0, int(days_of_cover)))

        if current_stock <= reorder_point:
            risk_level = "High"
            action_note = "Reorder immediately to avoid disruption during lead time."
        elif days_of_cover <= (lead_time_days + safety_days + 2):
            risk_level = "Medium"
            action_note = "Monitor closely and schedule replenishment soon."
        else:
            risk_level = "Low"
            action_note = "Stock buffer is currently healthy."

        lab["result"] = {
            "product_name": product_name,
            "safety_stock": safety_stock,
            "reorder_point": reorder_point,
            "eoq": eoq,
            "days_of_cover": days_of_cover,
            "recommended_order": recommended_order,
            "risk_level": risk_level,
            "projected_stockout_date": projected_stockout_date.strftime("%Y-%m-%d"),
            "action_note": action_note,
            "annual_demand": round(annual_demand, 0),
        }
    except ValueError as exc:
        lab["error"] = str(exc)

    return lab


def get_reference_options(reference_name):
    source = REFERENCE_SOURCES.get(reference_name)
    if not source:
        return []

    conn = db()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute(source["query"])
        return cur.fetchall()
    finally:
        cur.close()
        conn.close()


def get_entity_view_config(entity):
    cfg = copy.deepcopy(ENTITY_CONFIG[entity])
    for field in cfg["fields"]:
        if field.get("type") == "ref":
            field["options"] = get_reference_options(field["ref"])
        elif field.get("type") == "select":
            field["options"] = [{"value": option, "label": option} for option in field.get("options", [])]
    return cfg


def build_entity_query(cfg):
    search = request.args.get("search", "").strip()
    column = request.args.get("column", "").strip()
    filter_value = request.args.get("value", "").strip()

    select_sql = cfg.get("select_sql") or f"SELECT {', '.join(cfg['display_columns'])} FROM {cfg['table']}"
    filter_map = cfg.get("filter_map") or {col: col for col in cfg["display_columns"] if col != "status"}

    clauses = []
    params = []

    if column and filter_value and column in filter_map:
        clauses.append(f"CAST({filter_map[column]} AS CHAR) LIKE %s")
        params.append(f"%{filter_value}%")
    elif search:
        for expression in filter_map.values():
            clauses.append(f"CAST({expression} AS CHAR) LIKE %s")
            params.append(f"%{search}%")

    query = select_sql
    if clauses:
        query += " WHERE " + " OR ".join(clauses)

    order_column = cfg["pk"]
    order_expr = filter_map.get(order_column, order_column)
    query += f" ORDER BY {order_expr} DESC"
    return query, params


def fetch_entity_rows(entity):
    cfg = ENTITY_CONFIG[entity]
    conn = db()
    cur = conn.cursor(dictionary=True)
    try:
        query, params = build_entity_query(cfg)
        cur.execute(query, params)
        return cur.fetchall()
    finally:
        cur.close()
        conn.close()


def dashboard_payload():
    conn = db()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("SELECT COUNT(*) AS total FROM products")
        products = cur.fetchone()["total"]

        cur.execute("SELECT COALESCE(SUM(quantity), 0) AS total FROM stock")
        stock = cur.fetchone()["total"]

        cur.execute("SELECT COUNT(*) AS total FROM purchase_orders")
        orders = cur.fetchone()["total"]

        cur.execute("SELECT COUNT(*) AS total FROM inventory_transaction")
        transactions = cur.fetchone()["total"]

        cur.execute("SELECT COUNT(*) AS total FROM stock WHERE quantity <= critical_level")
        critical = cur.fetchone()["total"]

        cur.execute("SELECT COUNT(*) AS total FROM stock_alerts")
        active_alerts = cur.fetchone()["total"]

        cur.execute(
            """
            SELECT COALESCE(SUM(p.price * s.quantity), 0) AS total
            FROM stock s
            LEFT JOIN products p ON p.product_id = s.product_id
            """
        )
        inventory_value = cur.fetchone()["total"] or 0

        cur.execute("SELECT COUNT(*) AS total FROM stock WHERE quantity > reorder_level")
        healthy_items = cur.fetchone()["total"]

        cur.execute(
            """
            SELECT
                s.stock_id,
                p.product_name,
                w.warehouse_name,
                s.quantity,
                s.reorder_level,
                s.critical_level
            FROM stock s
            LEFT JOIN products p ON p.product_id = s.product_id
            LEFT JOIN warehouse w ON w.warehouse_id = s.warehouse_id
            WHERE s.quantity <= s.reorder_level
            ORDER BY s.quantity ASC
            LIMIT 5
            """
        )
        low_stock_items = cur.fetchall()

        cur.execute(
            """
            SELECT
                s.stock_id,
                p.product_name,
                s.expiry_date
            FROM stock s
            LEFT JOIN products p ON p.product_id = s.product_id
            WHERE s.expiry_date IS NOT NULL
              AND s.expiry_date <= DATE_ADD(CURDATE(), INTERVAL 45 DAY)
            ORDER BY s.expiry_date ASC
            LIMIT 5
            """
        )
        expiring_items = cur.fetchall()

        cur.execute(
            """
            SELECT
                t.transaction_id,
                p.product_name,
                t.transaction_type,
                t.quantity,
                t.transaction_date
            FROM inventory_transaction t
            LEFT JOIN stock s ON s.stock_id = t.stock_id
            LEFT JOIN products p ON p.product_id = s.product_id
            ORDER BY t.transaction_date DESC, t.transaction_id DESC
            LIMIT 6
            """
        )
        recent_transactions = cur.fetchall()

        cur.execute(
            """
            SELECT
                p.product_name,
                SUM(CASE WHEN t.transaction_type = 'OUT' THEN t.quantity ELSE 0 END) AS demand_units,
                COUNT(*) AS touchpoints
            FROM inventory_transaction t
            LEFT JOIN stock s ON s.stock_id = t.stock_id
            LEFT JOIN products p ON p.product_id = s.product_id
            GROUP BY p.product_name
            ORDER BY demand_units DESC, touchpoints DESC
            LIMIT 5
            """
        )
        demand_leaders = cur.fetchall()

        cur.execute(
            """
            SELECT
                DATE_FORMAT(transaction_date, '%b %Y') AS label,
                SUM(CASE WHEN transaction_type = 'IN' THEN quantity ELSE 0 END) AS inbound,
                SUM(CASE WHEN transaction_type = 'OUT' THEN quantity ELSE 0 END) AS outbound
            FROM inventory_transaction
            GROUP BY YEAR(transaction_date), MONTH(transaction_date), DATE_FORMAT(transaction_date, '%b %Y')
            ORDER BY YEAR(transaction_date), MONTH(transaction_date)
            LIMIT 8
            """
        )
        movement_trend = cur.fetchall()

        cur.execute(
            """
            SELECT
                COALESCE(w.warehouse_name, 'Unknown Warehouse') AS label,
                COALESCE(SUM(s.quantity), 0) AS total
            FROM warehouse w
            LEFT JOIN stock s ON s.warehouse_id = w.warehouse_id
            GROUP BY w.warehouse_id, w.warehouse_name
            ORDER BY total DESC, w.warehouse_name
            """
        )
        warehouse_load = cur.fetchall()

        cur.execute(
            """
            SELECT
                COALESCE(c.category_name, 'Unassigned') AS label,
                COUNT(*) AS total
            FROM products p
            LEFT JOIN category c ON c.category_id = p.category_id
            GROUP BY c.category_name
            ORDER BY total DESC, label
            """
        )
        category_mix = cur.fetchall()

        cur.execute(
            """
            SELECT
                p.product_name,
                s.quantity,
                s.reorder_level,
                GREATEST(s.reorder_level - s.quantity, 0) AS recommended
            FROM stock s
            LEFT JOIN products p ON p.product_id = s.product_id
            WHERE s.quantity < s.reorder_level
            ORDER BY recommended DESC, s.quantity ASC
            LIMIT 5
            """
        )
        reorder_suggestions = cur.fetchall()

        cur.execute(
            """
            SELECT
                supplier_name,
                delivery_days
            FROM suppliers
            WHERE delivery_days IS NOT NULL
            ORDER BY delivery_days ASC, supplier_name
            LIMIT 5
            """
        )
        supplier_speed = cur.fetchall()

        cur.execute(
            """
            SELECT
                a.alert_type,
                a.alert_date,
                p.product_name
            FROM stock_alerts a
            LEFT JOIN stock s ON s.stock_id = a.stock_id
            LEFT JOIN products p ON p.product_id = s.product_id
            ORDER BY a.alert_date DESC, a.alert_id DESC
            LIMIT 6
            """
        )
        alert_feed = cur.fetchall()

        cur.execute("SELECT AVG(delivery_days) AS avg_days FROM suppliers WHERE delivery_days IS NOT NULL")
        supplier_avg_days = cur.fetchone()["avg_days"] or 0

        return {
            "products": products,
            "stock": stock,
            "orders": orders,
            "transactions": transactions,
            "critical": critical,
            "active_alerts": active_alerts,
            "inventory_value": inventory_value,
            "healthy_items": healthy_items,
            "low_stock_items": low_stock_items,
            "expiring_items": expiring_items,
            "recent_transactions": recent_transactions,
            "demand_leaders": demand_leaders,
            "movement_trend": movement_trend,
            "warehouse_load": warehouse_load,
            "category_mix": category_mix,
            "reorder_suggestions": reorder_suggestions,
            "supplier_speed": supplier_speed,
            "alert_feed": alert_feed,
            "supplier_avg_days": supplier_avg_days,
        }
    finally:
        cur.close()
        conn.close()


def run_analysis():
    conn = db()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("SELECT MIN(price) AS min, MAX(price) AS max, AVG(price) AS avg FROM products")
        price = cur.fetchone()

        cur.execute("SELECT MIN(quantity) AS min, MAX(quantity) AS max, AVG(quantity) AS avg FROM stock")
        stock = cur.fetchone()

        cur.execute(
            """
            SELECT p.product_name, SUM(t.quantity) AS total
            FROM inventory_transaction t
            JOIN stock s ON t.stock_id = s.stock_id
            JOIN products p ON s.product_id = p.product_id
            GROUP BY p.product_name
            ORDER BY total DESC
            LIMIT 5
            """
        )
        top_products = cur.fetchall()

        cur.execute(
            """
            SELECT c.category_name, COUNT(*) AS total
            FROM products p
            LEFT JOIN category c ON c.category_id = p.category_id
            GROUP BY c.category_name
            ORDER BY total DESC
            """
        )
        categories = cur.fetchall()

        cur.execute("SELECT COUNT(*) AS count FROM stock_alerts WHERE alert_type='LOW'")
        low_stock = cur.fetchone()

        cur.execute("SELECT COUNT(*) AS count FROM stock_alerts WHERE alert_type='CRITICAL'")
        critical = cur.fetchone()

        cur.execute("SELECT status, COUNT(*) AS total FROM purchase_orders GROUP BY status")
        order_status = cur.fetchall()

        return {
            "price": price,
            "stock": stock,
            "top_products": top_products,
            "categories": categories,
            "low_stock": low_stock,
            "critical": critical,
            "order_status": order_status,
        }
    finally:
        cur.close()
        conn.close()


def create_record(entity):
    cfg = ENTITY_CONFIG[entity]
    columns = [field["name"] for field in cfg["fields"]]
    values = [parse_value(field, request.form.get(field["name"])) for field in cfg["fields"]]
    placeholders = ", ".join(["%s"] * len(columns))
    sql = f"INSERT INTO {cfg['table']} ({', '.join(columns)}) VALUES ({placeholders})"

    conn = db()
    cur = conn.cursor()
    try:
        cur.execute(sql, values)
        conn.commit()
    finally:
        cur.close()
        conn.close()


def update_record(entity, record_id):
    cfg = ENTITY_CONFIG[entity]
    assignments = [f"{field['name']} = %s" for field in cfg["fields"]]
    values = [parse_value(field, request.form.get(field["name"])) for field in cfg["fields"]]
    values.append(record_id)
    sql = f"UPDATE {cfg['table']} SET {', '.join(assignments)} WHERE {cfg['pk']} = %s"

    conn = db()
    cur = conn.cursor()
    try:
        cur.execute(sql, values)
        conn.commit()
    finally:
        cur.close()
        conn.close()


def delete_record(entity, record_id):
    cfg = ENTITY_CONFIG[entity]
    conn = db()
    cur = conn.cursor()
    try:
        cur.execute(f"DELETE FROM {cfg['table']} WHERE {cfg['pk']} = %s", (record_id,))
        conn.commit()
    finally:
        cur.close()
        conn.close()


def render_entity(entity):
    if entity not in ENTITY_CONFIG:
        flash("Unknown entity requested.", "error")
        return redirect(url_for("dashboard"))

    cfg = get_entity_view_config(entity)
    try:
        data = fetch_entity_rows(entity)
    except Error as exc:
        data = []
        flash(f"Database error while loading {cfg['title']}: {exc}", "error")

    return render_template(
        "index.html",
        page=entity,
        entity=entity,
        entity_config=cfg,
        columns=cfg["display_columns"],
        data=data,
        entities=ENTITY_CONFIG,
    )


@app.route("/", methods=["GET", "POST"])
def dashboard():
    try:
        payload = dashboard_payload()
    except Error as exc:
        flash(f"Could not load dashboard statistics: {exc}", "error")
        payload = {
            "products": 0,
            "stock": 0,
            "orders": 0,
            "transactions": 0,
            "critical": 0,
            "active_alerts": 0,
            "inventory_value": 0,
            "healthy_items": 0,
            "low_stock_items": [],
            "expiring_items": [],
            "recent_transactions": [],
            "demand_leaders": [],
            "movement_trend": [],
            "warehouse_load": [],
            "category_mix": [],
            "reorder_suggestions": [],
            "supplier_speed": [],
            "alert_feed": [],
            "supplier_avg_days": 0,
        }

    decision_lab = build_decision_lab(request.form if request.method == "POST" else None)
    if decision_lab["error"]:
        flash(f"Decision lab input error: {decision_lab['error']}", "error")

    return render_template("index.html", page="dashboard", entities=ENTITY_CONFIG, decision_lab=decision_lab, **payload)


@app.route("/analysis")
def analysis():
    try:
        analysis_data = run_analysis()
    except Error as exc:
        flash(f"Could not load analysis: {exc}", "error")
        analysis_data = {
            "price": {"min": 0, "max": 0, "avg": 0},
            "stock": {"min": 0, "max": 0, "avg": 0},
            "top_products": [],
            "categories": [],
            "low_stock": {"count": 0},
            "critical": {"count": 0},
            "order_status": [],
        }

    return render_template("index.html", page="analysis", entities=ENTITY_CONFIG, **analysis_data)


@app.route("/manage/<entity>")
def manage_entity(entity):
    return render_entity(entity)


@app.post("/manage/<entity>/create")
def manage_create(entity):
    if entity not in ENTITY_CONFIG:
        flash("Invalid section.", "error")
        return redirect(url_for("dashboard"))

    try:
        create_record(entity)
        flash(f"{ENTITY_CONFIG[entity]['title']} record inserted successfully.", "success")
    except (Error, ValueError) as exc:
        flash(f"Insert failed: {exc}", "error")

    return redirect(url_for("manage_entity", entity=entity))


@app.post("/manage/<entity>/update/<int:record_id>")
def manage_update(entity, record_id):
    if entity not in ENTITY_CONFIG:
        flash("Invalid section.", "error")
        return redirect(url_for("dashboard"))

    try:
        update_record(entity, record_id)
        flash(f"Record #{record_id} updated successfully.", "success")
    except (Error, ValueError) as exc:
        flash(f"Update failed: {exc}", "error")

    return redirect(url_for("manage_entity", entity=entity))


@app.post("/manage/<entity>/delete/<int:record_id>")
def manage_delete(entity, record_id):
    if entity not in ENTITY_CONFIG:
        flash("Invalid section.", "error")
        return redirect(url_for("dashboard"))

    try:
        delete_record(entity, record_id)
        flash(f"Record #{record_id} deleted successfully.", "success")
    except Error as exc:
        flash(f"Delete failed: {exc}", "error")

    return redirect(url_for("manage_entity", entity=entity))


@app.route("/products")
def legacy_products():
    return redirect(url_for("manage_entity", entity="products"))


@app.route("/category")
def legacy_category():
    return redirect(url_for("manage_entity", entity="category"))


@app.route("/warehouse")
def legacy_warehouse():
    return redirect(url_for("manage_entity", entity="warehouse"))


@app.route("/stock")
def legacy_stock():
    return redirect(url_for("manage_entity", entity="stock"))


@app.route("/alerts")
def legacy_alerts():
    return redirect(url_for("manage_entity", entity="alerts"))


@app.route("/transactions")
def legacy_transactions():
    return redirect(url_for("manage_entity", entity="transactions"))


@app.route("/orders")
def legacy_orders():
    return redirect(url_for("manage_entity", entity="orders"))


@app.route("/order_details")
def legacy_order_details():
    return redirect(url_for("manage_entity", entity="order_details"))


@app.route("/suppliers")
def legacy_suppliers():
    return redirect(url_for("manage_entity", entity="suppliers"))


@app.route("/users")
def legacy_users():
    return redirect(url_for("manage_entity", entity="users"))


if __name__ == "__main__":
    threading.Timer(1.0, lambda: webbrowser.open("http://127.0.0.1:5000")).start()
    app.run(debug=os.getenv("FLASK_DEBUG") == "1")
