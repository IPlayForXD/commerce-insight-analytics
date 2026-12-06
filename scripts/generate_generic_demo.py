from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "data" / "examples" / "generic_business_demo.csv"


def main() -> None:
    rng = np.random.default_rng(20261206)
    rows = []
    start = date(2026, 1, 1)
    categories = [("家居收纳", 1.15), ("数码配件", 1.35), ("美妆工具", 0.95)]
    regions = ["杭州", "上海", "北京", "深圳"]
    channels = ["自然流量", "活动会场", "内容种草"]
    for day in range(120):
        current = start + timedelta(days=day)
        for category, trend in categories:
            for region in regions:
                sales = (
                    260
                    * trend
                    * (1 + day / 240)
                    * rng.uniform(0.75, 1.25)
                )
                rows.append(
                    {
                        "日期": current.isoformat(),
                        "订单号": f"D{day:03d}-{category}-{region}",
                        "商品": f"{category}商品{day % 8 + 1}",
                        "类目": category,
                        "地区": region,
                        "渠道": channels[day % len(channels)],
                        "销售额": round(sales, 2),
                        "数量": int(max(1, sales / rng.uniform(80, 160))),
                        "成本": round(sales * rng.uniform(0.45, 0.67), 2),
                    }
                )
    frame = pd.DataFrame(rows)
    frame.loc[5, "地区"] = None
    frame = pd.concat([frame, frame.sample(8, random_state=7)], ignore_index=True)
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(OUTPUT, index=False, encoding="utf-8-sig")
    print({"output": str(OUTPUT), "rows": len(frame), "columns": len(frame.columns)})


if __name__ == "__main__":
    main()

