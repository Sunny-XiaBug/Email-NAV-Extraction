#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""Generate safe demo data for the public Streamlit showcase."""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import json
import sqlite3
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from typing import Any


SHOWCASE_SALT = "email-nav-showcase-v1"

NAME_PREFIXES = [
    "沐衡",
    "澄观",
    "知微",
    "栖远",
    "合序",
    "简川",
    "曜石",
    "观澜",
    "衡远",
    "清樾",
    "岚岳",
    "序章",
]

STRATEGY_WORDS = [
    "量化",
    "对冲",
    "指数增强",
    "多策略",
    "全天候",
    "复合",
    "成长",
    "价值",
    "稳健",
    "增强",
    "精选",
    "配置",
]

CHANNEL_LABELS = [
    ("资产净值公告", "资产公告推送"),
    ("基金净值", "基金净值播报"),
    ("产品净值", "产品净值播报"),
    ("净值表", "净值表投递"),
    ("估值", "估值表投递"),
]

SHARE_SUFFIXES = [
    "A类",
    "B类",
    "C类",
    "D类",
    "A级",
    "B级",
    "C级",
    "D级",
    "A份额",
    "B份额",
    "C份额",
    "D份额",
    "分级A",
    "分级B",
    "分级C",
    "分级D",
]


def stable_digest(namespace: str, value: str) -> str:
    text = f"{SHOWCASE_SALT}|{namespace}|{value.strip()}".encode("utf-8", errors="ignore")
    return hashlib.sha256(text).hexdigest()


def infer_decimal_places(value: Any) -> int:
    try:
        dec = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return 4
    exponent = dec.as_tuple().exponent
    if exponent >= 0:
        return 4
    return max(4, min(8, -exponent))


def quantize_float(value: float, places: int) -> float:
    quantum = Decimal("1." + ("0" * places))
    return float(Decimal(str(value)).quantize(quantum, rounding=ROUND_HALF_UP))


def anonymize_number(value: Any, product_key: str) -> float | None:
    if value in (None, ""):
        return None
    try:
        original = float(value)
    except (TypeError, ValueError):
        return None
    if original == 0:
        return 0.0

    digest = stable_digest("nav", product_key)
    scale = 0.82 + (int(digest[:4], 16) % 3300) / 10000.0
    shift = 0.08 + (int(digest[4:8], 16) % 2100) / 10000.0
    transformed = max(0.0, original * scale + shift)
    return quantize_float(transformed, infer_decimal_places(original))


def detect_share_suffix(*raw_values: str) -> str:
    merged = " ".join(v or "" for v in raw_values)
    for suffix in SHARE_SUFFIXES:
        if suffix in merged:
            return suffix
    return ""


def alias_product(raw_reg_code: str, raw_fund_name: str) -> dict[str, str]:
    product_key = raw_reg_code or raw_fund_name or "UNKNOWN_PRODUCT"
    digest = stable_digest("product", product_key)
    prefix = NAME_PREFIXES[int(digest[:2], 16) % len(NAME_PREFIXES)]
    strategy = STRATEGY_WORDS[int(digest[2:4], 16) % len(STRATEGY_WORDS)]
    serial = int(digest[4:8], 16) % 99 + 1
    suffix = detect_share_suffix(raw_reg_code, raw_fund_name)
    fund_name = f"{prefix}{strategy}演示{serial}号私募证券投资基金"
    if suffix:
        fund_name = f"{fund_name}{suffix}"
    return {
        "product_key": product_key,
        "reg_code": f"DMO-{digest[8:14].upper()}",
        "fund_name": fund_name,
    }


def alias_sender(raw_sender: str) -> str:
    digest = stable_digest("sender", raw_sender or "UNKNOWN_SENDER")
    return f"发送方-{digest[:6].upper()}"


def alias_attachment_name(index: int, raw_name: str) -> str:
    ext = Path(raw_name or "").suffix.lower() or ".dat"
    return f"演示附件_{index:02d}{ext}"


def normalize_source(raw_source: str) -> str:
    source = (raw_source or "").lower()
    if source.startswith("html-table"):
        return "HTML表格"
    if source.startswith("html-kv"):
        return "HTML键值对"
    if source.startswith("excel-table"):
        return "Excel表格"
    if source.startswith("excel-kv"):
        return "Excel键值对"
    if source.startswith("excel-scan"):
        return "Excel扫描"
    if source.startswith("pdf"):
        return "PDF文本"
    if source.startswith("text"):
        return "纯文本兜底"
    if source:
        return "其他来源"
    return "未知来源"


def classify_channel(subject: str, source_tags: list[str], attachment_count: int) -> str:
    merged = subject or ""
    for keyword, label in CHANNEL_LABELS:
        if keyword in merged:
            return label
    if "Excel表格" in source_tags or "Excel键值对" in source_tags or "Excel扫描" in source_tags:
        return "附件解析邮件"
    if "HTML表格" in source_tags or "HTML键值对" in source_tags:
        return "正文结构化邮件"
    if attachment_count:
        return "附件投递邮件"
    return "常规邮件"


def build_subject_alias(
    channel_label: str,
    email_day: str,
    record_count: int,
    sample_product_name: str | None,
    status: str,
) -> str:
    if status == "失败":
        return f"【{channel_label}】演示邮件解析未命中 - {email_day or '未知日期'}"
    if record_count <= 1 and sample_product_name:
        return f"【{channel_label}】{sample_product_name}净值更新 - {email_day or '未知日期'}"
    return f"【{channel_label}】{record_count}条演示净值记录汇总 - {email_day or '未知日期'}"


def normalize_day(raw_value: str) -> str:
    value = (raw_value or "").strip()
    if not value:
        return ""
    try:
        if "T" in value:
            return dt.datetime.fromisoformat(value.replace("Z", "+00:00")).date().isoformat()
        return dt.date.fromisoformat(value[:10]).isoformat()
    except ValueError:
        return value[:10]


def load_report(path: Path) -> list[dict[str, Any]]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(raw, list):
        return raw
    if isinstance(raw, dict):
        if isinstance(raw.get("results"), list):
            return raw["results"]
        if isinstance(raw.get("items"), list):
            return raw["items"]
    raise ValueError(f"Unsupported report structure: {path}")


def discover_latest_report() -> Path | None:
    candidates = sorted(Path("data/reports").glob("*.json"))
    return candidates[-1] if candidates else None


def discover_sqlite() -> Path | None:
    candidates = [Path("data/test.sqlite"), Path("data/fund_etl.sqlite")]
    for path in candidates:
        if path.exists():
            return path
    return None


def load_sqlite_rows(sqlite_path: Path) -> list[dict[str, Any]]:
    query = """
    SELECT
      fi.reg_code AS reg_code,
      fi.fund_name AS fund_name,
      fn.trading_day AS trading_day,
      fn.nav AS nav,
      fn.sum_nav AS sum_nav,
      fn.source AS source,
      fn.email_date AS email_date
    FROM fund_nav fn
    JOIN fund_info fi ON fi.fund_id = fn.fund_id
    ORDER BY fn.trading_day, fi.reg_code
    """
    with sqlite3.connect(sqlite_path) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(query).fetchall()
    return [dict(row) for row in rows]


def sanitize_report_rows(report_rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    prepared: list[tuple[tuple[str, str, str], dict[str, Any]]] = []
    for item in report_rows:
        meta = item.get("meta") or {}
        sort_key = (
            meta.get("date", "") or "",
            meta.get("subject", "") or "",
            meta.get("sender", "") or "",
        )
        prepared.append((sort_key, item))

    prepared.sort(key=lambda pair: pair[0])

    demo_emails: list[dict[str, Any]] = []
    flattened_rows: list[dict[str, Any]] = []

    for index, (_, item) in enumerate(prepared, start=1):
        meta = item.get("meta") or {}
        raw_records = item.get("records") or []
        raw_attachment_names = item.get("attachments_saved") or []
        email_day = normalize_day(meta.get("date", ""))

        demo_records: list[dict[str, Any]] = []
        source_tags: list[str] = []
        for rec in raw_records:
            product = alias_product(rec.get("reg_code", ""), rec.get("fund_name", ""))
            source_label = normalize_source(rec.get("source", ""))
            source_tags.append(source_label)
            demo_record = {
                "product_code": product["reg_code"],
                "product_name": product["fund_name"],
                "trading_day": normalize_day(rec.get("trading_day", "")),
                "nav": anonymize_number(rec.get("nav"), product["product_key"]),
                "sum_nav": anonymize_number(rec.get("sum_nav"), product["product_key"]),
                "source": source_label,
                "parse_hint": "包含附件补全" if rec.get("notes") else "常规命中",
            }
            demo_records.append(demo_record)

        unique_sources = sorted(set(source_tags))
        attachment_aliases = [
            alias_attachment_name(i + 1, attachment_name)
            for i, attachment_name in enumerate(raw_attachment_names)
        ]
        status = "成功" if item.get("ok") else "失败"
        error_type = "正常" if status == "成功" else (item.get("error") or "解析失败")
        channel_label = classify_channel(meta.get("subject", ""), unique_sources, len(attachment_aliases))
        sender_alias = alias_sender(meta.get("sender", ""))
        sample_product_name = demo_records[0]["product_name"] if demo_records else None
        subject_alias = build_subject_alias(
            channel_label=channel_label,
            email_day=email_day,
            record_count=len(demo_records),
            sample_product_name=sample_product_name,
            status=status,
        )
        email_id = f"EML-{index:04d}"

        demo_email = {
            "email_id": email_id,
            "email_day": email_day,
            "status": status,
            "error_type": error_type,
            "channel_label": channel_label,
            "sender_alias": sender_alias,
            "subject_alias": subject_alias,
            "attachment_count": len(attachment_aliases),
            "attachment_names": attachment_aliases,
            "record_count": len(demo_records),
            "source_tags": unique_sources,
            "records": demo_records,
        }
        demo_emails.append(demo_email)

        for record in demo_records:
            flattened_rows.append({
                "email_id": email_id,
                "email_day": email_day,
                "status": status,
                "channel_label": channel_label,
                "sender_alias": sender_alias,
                "subject_alias": subject_alias,
                **record,
            })

    return demo_emails, flattened_rows


def sanitize_sqlite_rows(sqlite_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    demo_rows: list[dict[str, Any]] = []
    for row in sqlite_rows:
        product = alias_product(row.get("reg_code", ""), row.get("fund_name", ""))
        demo_rows.append({
            "email_id": "",
            "email_day": normalize_day(row.get("email_date", "")),
            "status": "已入库",
            "channel_label": "结构化净值表",
            "sender_alias": "",
            "subject_alias": "结构化净值记录",
            "product_code": product["reg_code"],
            "product_name": product["fund_name"],
            "trading_day": normalize_day(row.get("trading_day", "")),
            "nav": anonymize_number(row.get("nav"), product["product_key"]),
            "sum_nav": anonymize_number(row.get("sum_nav"), product["product_key"]),
            "source": normalize_source(row.get("source", "")),
            "parse_hint": "结构化结果",
        })
    return demo_rows


def build_kpis(
    demo_emails: list[dict[str, Any]],
    demo_nav_rows: list[dict[str, Any]],
    report_path: Path | None,
    sqlite_path: Path | None,
) -> dict[str, Any]:
    success_count = sum(1 for item in demo_emails if item["status"] == "成功")
    failure_count = sum(1 for item in demo_emails if item["status"] == "失败")
    email_days = [item["email_day"] for item in demo_emails if item["email_day"]]
    trading_days = [row["trading_day"] for row in demo_nav_rows if row.get("trading_day")]

    source_counter = Counter()
    channel_counter = Counter()
    error_counter = Counter()
    attachment_hist = Counter()
    daily_email = defaultdict(lambda: {"date": "", "email_count": 0, "success_count": 0, "failure_count": 0, "record_count": 0})
    for item in demo_emails:
        channel_counter[item["channel_label"]] += 1
        error_counter[item["error_type"]] += 1
        attachment_hist[str(item["attachment_count"])] += 1
        day_key = item["email_day"] or "未知日期"
        bucket = daily_email[day_key]
        bucket["date"] = day_key
        bucket["email_count"] += 1
        bucket["record_count"] += item["record_count"]
        if item["status"] == "成功":
            bucket["success_count"] += 1
        else:
            bucket["failure_count"] += 1
        for source_tag in item["source_tags"]:
            source_counter[source_tag] += 1

    recommended_detail = next(
        (item["email_id"] for item in demo_emails if item["status"] == "成功" and item["record_count"] >= 5),
        demo_emails[0]["email_id"] if demo_emails else "",
    )
    recommended_anomaly = next(
        (item["email_id"] for item in demo_emails if item["status"] == "失败"),
        demo_emails[0]["email_id"] if demo_emails else "",
    )

    return {
        "generated_at": dt.datetime.now().isoformat(timespec="seconds"),
        "report_source": str(report_path) if report_path else "",
        "sqlite_source": str(sqlite_path) if sqlite_path else "",
        "summary": {
            "email_count": len(demo_emails),
            "success_email_count": success_count,
            "failure_email_count": failure_count,
            "success_rate": round(success_count / len(demo_emails), 4) if demo_emails else 0.0,
            "parsed_record_count": sum(item["record_count"] for item in demo_emails),
            "structured_nav_count": len(demo_nav_rows),
            "distinct_products": len({row["product_code"] for row in demo_nav_rows if row.get("product_code")}),
            "date_span": {
                "email_start": min(email_days) if email_days else "",
                "email_end": max(email_days) if email_days else "",
                "trading_start": min(trading_days) if trading_days else "",
                "trading_end": max(trading_days) if trading_days else "",
            },
            "max_attachment_count": max((item["attachment_count"] for item in demo_emails), default=0),
            "max_record_count": max((item["record_count"] for item in demo_emails), default=0),
        },
        "charts": {
            "source_distribution": [
                {"label": label, "count": count}
                for label, count in source_counter.most_common()
            ],
            "channel_distribution": [
                {"label": label, "count": count}
                for label, count in channel_counter.most_common()
            ],
            "error_distribution": [
                {"label": label, "count": count}
                for label, count in error_counter.most_common()
            ],
            "attachment_distribution": [
                {"label": label, "count": count}
                for label, count in sorted(attachment_hist.items(), key=lambda item: int(item[0]))
            ],
            "daily_email_trend": sorted(daily_email.values(), key=lambda item: item["date"]),
        },
        "recommended_ids": {
            "detail_email_id": recommended_detail,
            "anomaly_email_id": recommended_anomaly,
        },
    }


def write_csv(rows: list[dict[str, Any]], output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "email_id",
        "email_day",
        "status",
        "channel_label",
        "sender_alias",
        "subject_alias",
        "product_code",
        "product_name",
        "trading_day",
        "nav",
        "sum_nav",
        "source",
        "parse_hint",
    ]
    with output_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def write_json(payload: dict[str, Any], output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate public demo data for the Streamlit showcase.")
    parser.add_argument("--report-json", type=Path, default=None, help="ETL report JSON path.")
    parser.add_argument("--sqlite-path", type=Path, default=None, help="SQLite path for structured NAV records.")
    parser.add_argument("--output-dir", type=Path, default=Path("showcase"), help="Output directory.")
    args = parser.parse_args()

    report_path = args.report_json or discover_latest_report()
    sqlite_path = args.sqlite_path or discover_sqlite()

    if not report_path and not sqlite_path:
        raise SystemExit("No report JSON or SQLite source found. Please pass --report-json and/or --sqlite-path.")

    demo_emails: list[dict[str, Any]] = []
    demo_nav_rows: list[dict[str, Any]] = []

    if report_path:
        report_rows = load_report(report_path)
        demo_emails, flattened_rows = sanitize_report_rows(report_rows)
        demo_nav_rows = flattened_rows

    if sqlite_path:
        sqlite_rows = load_sqlite_rows(sqlite_path)
        sqlite_demo_rows = sanitize_sqlite_rows(sqlite_rows)
        if sqlite_demo_rows:
            demo_nav_rows = sqlite_demo_rows

    kpis = build_kpis(demo_emails, demo_nav_rows, report_path, sqlite_path)

    output_dir = args.output_dir
    write_json({"generated_at": kpis["generated_at"], "emails": demo_emails}, output_dir / "demo_emails.json")
    write_csv(demo_nav_rows, output_dir / "demo_nav.csv")
    write_json(kpis, output_dir / "demo_kpis.json")

    print(f"Demo emails: {len(demo_emails)}")
    print(f"Demo NAV rows: {len(demo_nav_rows)}")
    print(f"Output directory: {output_dir}")


if __name__ == "__main__":
    main()
