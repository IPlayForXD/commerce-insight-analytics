from __future__ import annotations

from datetime import datetime, timedelta

import pandas as pd


def sample_tables(days: int = 21, orders_per_day: int = 3) -> dict[str, pd.DataFrame]:
    start = datetime(2018, 1, 1)
    product_count = 3
    orders = []
    items = []
    payments = []
    reviews = []
    products = [
        {
            "product_id": f"P{index}",
            "product_category_name": f"cat_{index}",
            "product_name_lenght": 30 + index,
            "product_description_lenght": 100 + index,
            "product_photos_qty": 2 + index,
            "product_weight_g": 500,
            "product_length_cm": 20,
            "product_height_cm": 10,
            "product_width_cm": 15,
        }
        for index in range(product_count)
    ]
    sellers = [
        {
            "seller_id": f"S{index}",
            "seller_zip_code_prefix": 10000 + index,
            "seller_city": "city",
            "seller_state": "SP",
        }
        for index in range(product_count)
    ]
    customers = []
    for day in range(days):
        timestamp = start + timedelta(days=day)
        for sequence in range(orders_per_day):
            order_id = f"O{day:03d}{sequence}"
            customer_id = f"C{day:03d}{sequence}"
            product_id = f"P{sequence % product_count}"
            price = 100 + sequence * 20 + day
            status = "delivered"
            orders.append(
                {
                    "order_id": order_id,
                    "customer_id": customer_id,
                    "order_status": status,
                    "order_purchase_timestamp": timestamp,
                    "order_approved_at": timestamp,
                    "order_delivered_carrier_date": timestamp
                    + timedelta(days=1),
                    "order_delivered_customer_date": timestamp
                    + timedelta(days=3),
                    "order_estimated_delivery_date": timestamp
                    + timedelta(days=5 + day % 3),
                }
            )
            customers.append(
                {
                    "customer_id": customer_id,
                    "customer_unique_id": f"U{customer_id}",
                    "customer_zip_code_prefix": 20000 + day,
                    "customer_city": "city",
                    "customer_state": "SP",
                }
            )
            items.append(
                {
                    "order_id": order_id,
                    "order_item_id": 1,
                    "product_id": product_id,
                    "seller_id": f"S{sequence % product_count}",
                    "shipping_limit_date": timestamp + timedelta(days=2),
                    "price": price,
                    "freight_value": 8 + sequence,
                }
            )
            payments.append(
                {
                    "order_id": order_id,
                    "payment_sequential": 1,
                    "payment_type": "credit_card",
                    "payment_installments": 1,
                    "payment_value": price + 8 + sequence,
                }
            )
            reviews.append(
                {
                    "review_id": f"R{day:03d}{sequence}",
                    "order_id": order_id,
                    "review_score": 4 + (sequence % 2),
                    "review_comment_title": "",
                    "review_comment_message": "",
                    "review_creation_date": timestamp + timedelta(days=4),
                    "review_answer_timestamp": timestamp + timedelta(days=5),
                }
            )
    category_names = ["health_beauty", "telephony", "pet_shop"]
    translations = pd.DataFrame(
        {
            "product_category_name": [
                f"cat_{index}" for index in range(product_count)
            ],
            "product_category_name_english": [
                category_names[index % len(category_names)]
                for index in range(product_count)
            ],
        }
    )
    products[-1]["product_category_name"] = None
    return {
        "orders": pd.DataFrame(orders),
        "items": pd.DataFrame(items),
        "payments": pd.DataFrame(payments),
        "reviews": pd.DataFrame(reviews),
        "products": pd.DataFrame(products),
        "sellers": pd.DataFrame(sellers),
        "customers": pd.DataFrame(customers),
        "translations": translations,
    }

