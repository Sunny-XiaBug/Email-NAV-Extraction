#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
fund_etl.py

一个“能跑起来、易改造”的邮件净值ETL最小实现：
- 支持解析 .eml（HTML正文 + 附件）
- 三类结构：水平表格 / 垂直键值对 / 仅附件
- 附件支持：xlsx/xls/zip/pdf（pdf按文本正则兜底）
- 支持 SQLite（本地无密码）和 MySQL（上线用）
- 输出：入库 + 生成解析报告（pass/fail + 详情）
"""

from __future__ import annotations

import os
import re
import io
import json
import csv
import time
import shutil
import zipfile
import logging
import datetime as dt
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

import email
import email.policy
import email.header
import email.utils

from dateutil import parser as dateparser

import pandas as pd
from bs4 import BeautifulSoup

from sqlalchemy import (
    create_engine, String, Integer, Date, DateTime, Float, Text,
    UniqueConstraint, ForeignKey, select
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, Session, relationship
from sqlalchemy.exc import IntegrityError


# -----------------------------
# 配置 & 日志
# -----------------------------

def load_config(path: str) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def ensure_dir(p: str) -> None:
    os.makedirs(p, exist_ok=True)


def setup_logger(log_path: str) -> logging.Logger:
    logger = logging.getLogger("fund_etl")
    logger.setLevel(logging.INFO)

    fmt = logging.Formatter("%(asctime)s - %(levelname)s - %(message)s")

    # 避免重复添加 handler
    if not any(isinstance(h, logging.FileHandler) and getattr(h, "baseFilename", "") == os.path.abspath(log_path)
               for h in logger.handlers):
        fh = logging.FileHandler(log_path, encoding="utf-8")
        fh.setFormatter(fmt)
        logger.addHandler(fh)

    if not any(isinstance(h, logging.StreamHandler) for h in logger.handlers):
        sh = logging.StreamHandler()
        sh.setFormatter(fmt)
        logger.addHandler(sh)

    return logger


# -----------------------------
# DB（SQLite / MySQL）
# -----------------------------

class Base(DeclarativeBase):
    pass


class FundInfo(Base):
    __tablename__ = "fund_info"

    fund_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    reg_code: Mapped[str] = mapped_column(String(64), unique=True, index=True)  # 产品代码/备案代码
    fund_name: Mapped[str] = mapped_column(String(255), default="")
    custodian: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)

    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=dt.datetime.utcnow)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime, default=dt.datetime.utcnow, onupdate=dt.datetime.utcnow)

    navs: Mapped[List["FundNav"]] = relationship(back_populates="fund")


class FundNav(Base):
    __tablename__ = "fund_nav"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    fund_id: Mapped[int] = mapped_column(Integer, ForeignKey("fund_info.fund_id"), index=True)
    trading_day: Mapped[dt.date] = mapped_column(Date, index=True)

    nav: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    sum_nav: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    source: Mapped[str] = mapped_column(String(32), default="unknown")  # html/excel/pdf/...
    sender: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    email_subject: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    email_date: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)

    raw_eml_path: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=dt.datetime.utcnow)

    fund: Mapped["FundInfo"] = relationship(back_populates="navs")

    __table_args__ = (
        UniqueConstraint("fund_id", "trading_day", name="uq_fund_day"),
    )


def make_engine(cfg: Dict[str, Any]):
    backend = cfg["db"]["backend"].lower()
    if backend == "sqlite":
        sqlite_path = cfg["db"].get("sqlite_path", "data/fund_etl.sqlite")
        ensure_dir(os.path.dirname(sqlite_path) or ".")
        url = f"sqlite:///{sqlite_path}"
        return create_engine(url, future=True)
    elif backend == "mysql":
        m = cfg["db"]["mysql"]
        # mysql+pymysql://user:pass@host:port/db?charset=utf8mb4
        url = (
            f"mysql+pymysql://{m['user']}:{m['password']}"
            f"@{m['host']}:{m['port']}/{m['database']}?charset={m.get('charset','utf8mb4')}"
        )
        return create_engine(url, future=True, pool_pre_ping=True)
    else:
        raise ValueError(f"Unsupported db.backend: {backend}")


def init_db(engine) -> None:
    Base.metadata.create_all(engine)


def upsert_fund_info(session: Session, reg_code: str, fund_name: str, custodian: Optional[str] = None) -> int:
    reg_code = (reg_code or "").strip()
    fund_name = (fund_name or "").strip()

    # 先查
    existing = session.execute(select(FundInfo).where(FundInfo.reg_code == reg_code)).scalar_one_or_none()
    if existing:
        changed = False
        if fund_name and existing.fund_name != fund_name:
            existing.fund_name = fund_name
            changed = True
        if custodian and existing.custodian != custodian:
            existing.custodian = custodian
            changed = True
        if changed:
            session.add(existing)
        return existing.fund_id

    # 再插
    obj = FundInfo(reg_code=reg_code, fund_name=fund_name, custodian=custodian)
    session.add(obj)
    session.flush()  # 拿到自增ID
    return obj.fund_id


def upsert_fund_nav(session: Session, fund_id: int, trading_day: dt.date,
                    nav: Optional[float], sum_nav: Optional[float],
                    meta: Dict[str, Any]) -> Tuple[bool, str]:
    """
    return (created_or_updated, action)
    action: inserted/updated/skipped
    """
    stmt = select(FundNav).where(FundNav.fund_id == fund_id, FundNav.trading_day == trading_day)
    existing = session.execute(stmt).scalar_one_or_none()
    if existing:
        # 若新值为空，不覆盖旧值；若新值非空，覆盖
        changed = False
        if nav is not None and (existing.nav is None or abs(existing.nav - nav) > 1e-12):
            existing.nav = nav
            changed = True
        if sum_nav is not None and (existing.sum_nav is None or abs(existing.sum_nav - sum_nav) > 1e-12):
            existing.sum_nav = sum_nav
            changed = True

        # meta 字段（尽量保留最新）
        for k in ["source", "sender", "email_subject", "email_date", "raw_eml_path", "notes"]:
            v = meta.get(k)
            if v and getattr(existing, k) != v:
                setattr(existing, k, v)
                changed = True

        if changed:
            session.add(existing)
            return True, "updated"
        return False, "skipped"

    obj = FundNav(
        fund_id=fund_id,
        trading_day=trading_day,
        nav=nav,
        sum_nav=sum_nav,
        source=meta.get("source", "unknown"),
        sender=meta.get("sender"),
        email_subject=meta.get("email_subject"),
        email_date=meta.get("email_date"),
        raw_eml_path=meta.get("raw_eml_path"),
        notes=meta.get("notes"),
    )
    session.add(obj)
    return True, "inserted"


# -----------------------------
# 解析工具函数
# -----------------------------

ALIASES = {
    "date": ["日期", "净值日期", "估值日期", "Date", "NAV Date", "净值日", "业务日期"],
    "reg_code": [
        "产品代码", "产品编号", "备案号", "协会备案代码", "协会备案编码", "备案代码",
        "基金代码", "资产代码", "产品代码：", "代码", "Code", "Fund Code", "Asset Code",
        "Fund Filling Code", "Filling Code", "RegCode", "分级基金代码",
    ],
    "fund_name": ["产品名称", "基金名称", "资产名称", "Fund Name", "产品名称：", "基金简称", "产品简称"],
    # 注意：不要把 "NAV" 当作唯一别名——很多日期列也会包含 "NAV As Of Date"，会误把年份(2026)当净值
    "nav": [
        "单位净值", "产品单位净值", "单位净值（元）", "单位净值：",
        "份额净值", "基金份额净值", "资产份额净值", "每份净值",
        "NAV/Share", "NAV per Share", "Unit NAV", "Unit Net Value",
        "资产份额净值(元)",
        # 兜底：仍保留 "NAV"，但会用“最长匹配优先”的列选择逻辑来避免误匹配到日期列
        "NAV",
    ],
    "sum_nav": [
        "累计单位净值", "产品累计单位净值", "累计净值", "累计单位净值：",
        "份额累计净值", "基金份额累计净值", "资产份额累计净值", "累计份额净值",
        "Accumulated NAV/Share", "Accumulated NAV",
        "资产份额累计净值(元)",
    ],
}

RE_FLOAT = re.compile(r"[-+]?\d+(?:,\d{3})*(?:\.\d+)?")
RE_DATE_YMD = re.compile(r"(\d{4})[年/\-\.](\d{1,2})[月/\-\.](\d{1,2})")
RE_CODE = re.compile(r"\b[A-Z]{2,}\d{2,}\b")


def decode_header_value(v: Optional[str]) -> str:
    if not v:
        return ""
    parts = email.header.decode_header(v)
    out = []
    for text, enc in parts:
        if isinstance(text, bytes):
            out.append(text.decode(enc or "utf-8", errors="replace"))
        else:
            out.append(text)
    return "".join(out)


def parse_email_date(v: str) -> str:
    try:
        d = email.utils.parsedate_to_datetime(v)
        return d.isoformat()
    except Exception:
        return v or ""


def normalize_number(x: Any) -> Optional[float]:
    if x is None:
        return None
    if isinstance(x, (int, float)) and not pd.isna(x):
        return float(x)
    s = str(x).strip()
    # 防御：如果误把日期列当成净值列（例如 2026-01-23），避免提取出年份 2026
    if re.search(r"\b\d{4}[-/\.]\d{1,2}[-/\.]\d{1,2}\b", s) or RE_DATE_YMD.search(s):
        return None
    if not s or s.lower() in {"nan", "none", "null"}:
        return None
    m = RE_FLOAT.search(s)
    if not m:
        return None
    val = m.group(0).replace(",", "")
    try:
        return float(val)
    except Exception:
        return None


def normalize_date(x: Any) -> Optional[dt.date]:
    if x is None:
        return None
    if isinstance(x, dt.date) and not isinstance(x, dt.datetime):
        return x
    s = str(x).strip()
    if not s or s.lower() in {"nan", "none", "null"}:
        return None
    # 先匹配中文/常见格式
    m = RE_DATE_YMD.search(s)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        try:
            return dt.date(y, mo, d)
        except Exception:
            return None
    # 再用 dateutil
    try:
        d = dateparser.parse(s, fuzzy=True)
        if d:
            return d.date()
    except Exception:
        return None
    return None


def _norm_key(s: str) -> str:
    """用于列名/别名匹配的轻量归一化。"""
    return (
        (s or "")
        .strip()
        .lower()
        .replace(" ", "")
        .replace("\u3000", "")
    )


def _find_col(df: pd.DataFrame, alias_list: List[str], avoid_keywords: Optional[List[str]] = None) -> Optional[Any]:
    """
    在 df.columns 中找最像的列。
    规则：最长别名匹配优先（避免 "NAV" 误匹配到 "NAV As Of Date"）。
    """
    best_col = None
    best_len = 0

    avoid_keywords = avoid_keywords or []
    avoid_norms = [_norm_key(x) for x in avoid_keywords if x]

    for col in df.columns:
        col_norm = _norm_key(str(col))
        if avoid_norms and any(a in col_norm for a in avoid_norms):
            continue
        for a in alias_list:
            a_norm = _norm_key(str(a))
            if not a_norm:
                continue
            if a_norm in col_norm:
                if len(a_norm) > best_len:
                    best_len = len(a_norm)
                    best_col = col

    return best_col


def _guess_from_subject(subject: str) -> Tuple[Optional[str], Optional[str]]:
    """
    尝试从 subject 里猜 reg_code 和 fund_name。
    """
    reg = None
    name = None
    m = RE_CODE.search(subject or "")
    if m:
        reg = m.group(0)

    # 常见：..._基金名称_20260123
    # 或 “xxx私募证券投资基金” 这种片段
    if subject:
        m2 = re.search(r"([^\[_\]]{2,}?(?:私募证券投资基金|基金|产品))", subject)
        if m2:
            name = m2.group(1).strip(" _-—")
    return reg, name


@dataclass
class ExtractRecord:
    reg_code: str
    fund_name: str
    trading_day: dt.date
    nav: Optional[float]
    sum_nav: Optional[float]
    source: str
    notes: str = ""


# -----------------------------
# HTML 解析（水平表格 / 垂直键值对）
# -----------------------------

def extract_from_html(html: str, fallback_reg: Optional[str], fallback_name: Optional[str],
                      prefer_latest_row: bool = True) -> List[ExtractRecord]:
    records: List[ExtractRecord] = []
    if not html:
        return records

    from io import StringIO
    try:
        dfs = pd.read_html(StringIO(html))
    except Exception:
        dfs = []

    for df in dfs:
        if df.empty:
            continue

        # 1) 垂直键值对：两列多行
        if df.shape[1] == 2 and df.shape[0] >= 6:
            kv = {}
            for _, row in df.iterrows():
                k = str(row.iloc[0]).strip().strip(":：")
                v = str(row.iloc[1]).strip()
                kv[k] = v

            # 抽取
            reg = None
            name = None
            day = None
            nav = None
            sum_nav = None

            # reg_code
            for k, v in kv.items():
                if any(a.strip(":：") in k for a in ALIASES["reg_code"]):
                    reg = v
                if any(a.strip(":：") in k for a in ALIASES["fund_name"]):
                    name = v

            for k, v in kv.items():
                if any(a.strip(":：") in k for a in ALIASES["date"]):
                    day = normalize_date(v)
                if any(a.strip(":：") in k for a in ALIASES["nav"]):
                    nav = normalize_number(v)
                if any(a.strip(":：") in k for a in ALIASES["sum_nav"]):
                    sum_nav = normalize_number(v)

                # 补充：有些表里日期单独占一行/一格，没有Key（例如第一列是 2026-01-23，第二列为空）
                if not day:
                    d_key = normalize_date(k)
                    if d_key:
                        day = d_key

            reg = (reg or fallback_reg or "").strip()
            name = (name or fallback_name or "").strip()

            if day and reg and name and (nav is not None or sum_nav is not None):
                if sum_nav is None:
                    sum_nav = nav
                records.append(ExtractRecord(reg, name, day, nav, sum_nav, "html-kv"))
            continue

        # 2) 水平表格：多列
        # 尝试找列
        date_col = _find_col(df, ALIASES["date"])
        nav_col = _find_col(df, ALIASES["nav"], avoid_keywords=["日期", "date", "asofdate", "navdate"])
        sum_col = _find_col(df, ALIASES["sum_nav"], avoid_keywords=["日期", "date", "asofdate", "navdate"])
        code_col = _find_col(df, ALIASES["reg_code"])
        name_col = _find_col(df, ALIASES["fund_name"])

        # 有些表格列名就是 0,1,2；那就把第一行当表头尝试一次
        if date_col is None and nav_col is None and df.shape[0] >= 2:
            maybe_header = df.iloc[0].tolist()
            df2 = df.copy()
            df2.columns = [str(x) for x in maybe_header]
            df2 = df2.iloc[1:].reset_index(drop=True)
            date_col = _find_col(df2, ALIASES["date"])
            nav_col = _find_col(df2, ALIASES["nav"], avoid_keywords=["日期", "date", "asofdate", "navdate"])
            sum_col = _find_col(df2, ALIASES["sum_nav"], avoid_keywords=["日期", "date", "asofdate", "navdate"])
            code_col = _find_col(df2, ALIASES["reg_code"])
            name_col = _find_col(df2, ALIASES["fund_name"])
            df = df2

        if date_col is None or (nav_col is None and sum_col is None):
            continue

        # 行级抽取
        tmp: List[ExtractRecord] = []
        for _, row in df.iterrows():
            day = normalize_date(row.get(date_col))
            if not day:
                continue

            reg = str(row.get(code_col)).strip() if code_col else (fallback_reg or "")
            name = str(row.get(name_col)).strip() if name_col else (fallback_name or "")

            nav = normalize_number(row.get(nav_col)) if nav_col else None
            sum_nav = normalize_number(row.get(sum_col)) if sum_col else None
            if sum_nav is None:
                sum_nav = nav

            reg = (reg or "").strip()
            name = (name or "").strip()

            if reg and name and (nav is not None or sum_nav is not None):
                tmp.append(ExtractRecord(reg, name, day, nav, sum_nav, "html-table"))

        if tmp:
            if prefer_latest_row:
                # 关键修复：一封邮件/一张表里可能同时包含多个产品（多行、多产品代码）。
                # 旧逻辑只保留“最新一行”，会导致只解析出第一行/丢产品。
                # 新逻辑：按 reg_code（优先）/fund_name 分组，每个产品保留最新净值。
                best_by_key: Dict[str, ExtractRecord] = {}
                for r in tmp:
                    key = (r.reg_code or r.fund_name or "").strip()
                    if not key:
                        continue
                    if key not in best_by_key or r.trading_day > best_by_key[key].trading_day:
                        best_by_key[key] = r
                records.extend(best_by_key.values())
            else:
                records.extend(tmp)

    return records


# -----------------------------
# Excel / ZIP / PDF 附件解析
# -----------------------------

def _scan_text_for_fields(text: str) -> Tuple[Optional[dt.date], Optional[float], Optional[float]]:
    """
    从一坨文本里正则找：日期、单位净值、累计净值。
    关键修复：
    - 避免“表头关键词 + 紧跟日期”导致把年份(2026)误当成净值
    - 对疑似年份/超大整数做过滤
    """
    if not text:
        return None, None, None

    s = str(text)
    s = s.replace("\u3000", " ")
    s = re.sub(r"[ \t\r\f\v]+", " ", s)
    s = re.sub(r"\n+", "\n", s)

    def _is_year_like(v: Optional[float]) -> bool:
        if v is None:
            return False
        if abs(v) > 1000000:
            return True
        if float(v).is_integer() and 1900 <= int(v) <= 2100:
            return True
        if abs(v) >= 1000 and float(v).is_integer():
            return True
        return False

    def _pick_number_after_label(label_pattern: str) -> Optional[float]:
        """
        在 label 后面找一个“更像净值”的数字：
        - 跳过紧跟“年/月/日/ - / /”的数字（日期）
        - 跳过疑似年份(1900-2100)和超大整数(>=1000)
        """
        for m in re.finditer(label_pattern, s, flags=re.IGNORECASE):
            start = m.end()
            window = s[start:start + 120]  # 够用
            # 抓所有数字候选，逐个验证
            for nm in re.finditer(r"([-+]?\d+(?:,\d{3})*(?:\.\d+)?)", window):
                raw = nm.group(1)
                try:
                    val = float(raw.replace(",", ""))
                except Exception:
                    continue

                # 看看该数字后面是不是日期符号（年 / 月 / 日 或 - / .）
                tail = window[nm.end():nm.end() + 2]
                if tail.startswith(("年", "月", "日", "-", "/", ".")):
                    continue

                if _is_year_like(val):
                    continue

                return val
        return None

    # ---- 日期：优先找“带标签”的日期；否则在全文找最后一个 yyyy-mm-dd / yyyy年mm月dd ----
    day = None
    m = re.search(
        r"(净值日期|估值日期|业务日期|日期)\s*[:：]?\s*([0-9]{4}[-/\.年][0-9]{1,2}[-/\.月][0-9]{1,2})",
        s
    )
    if m:
        day = normalize_date(m.group(2))
    if not day:
        # 兜底：取全文最后一个日期
        all_dates = list(RE_DATE_YMD.finditer(s))
        if all_dates:
            last = all_dates[-1]
            day = normalize_date(last.group(0))
        else:
            m2 = re.search(r"\b(\d{4}[-/\.]\d{1,2}[-/\.]\d{1,2})\b", s)
            if m2:
                day = normalize_date(m2.group(1))

    # ---- 净值：尽量只在“像键值对”的场景命中，避免表头误命中 ----
    nav = _pick_number_after_label(
        r"(单位净值|产品单位净值|基金份额净值|份额净值|资产份额净值|每份净值)\s*[:：=]?\s*"
    )
    sum_nav = _pick_number_after_label(
        r"(累计单位净值|产品累计单位净值|累计净值|份额累计净值|基金份额累计净值|资产份额累计净值|累计份额净值)\s*[:：=]?\s*"
    )

    # 再做一次过滤（双保险）
    if _is_year_like(nav):
        nav = None
    if _is_year_like(sum_nav):
        sum_nav = None

    return day, nav, sum_nav


def extract_from_excel_bytes(content: bytes, filename: str,
                             fallback_reg: Optional[str], fallback_name: Optional[str]) -> List[ExtractRecord]:
    """
    关键修复：
    1) 先按“当前列名就是表头”的方式解析（read_excel 默认 header=0，很多 .xls 就是这种）
       ——避免你现在那种“先扫全文命中表头 -> 把年份2026当净值 -> 直接continue 导致只出一行/还错”的情况
    2) 对“多日期同一产品”的表：不再强制只取最新一行，保留全部日期（按 reg_code+trading_day 去重）
    """
    records: List[ExtractRecord] = []
    filename = filename or ""

    # zip：递归解包
    if filename.lower().endswith(".zip"):
        try:
            zf = zipfile.ZipFile(io.BytesIO(content))
            for name in zf.namelist():
                data = zf.read(name)
                records.extend(extract_from_excel_bytes(data, name, fallback_reg, fallback_name))
        except Exception:
            pass
        return records

    # pdf：兜底
    if filename.lower().endswith(".pdf"):
        try:
            import pdfplumber  # optional
            with pdfplumber.open(io.BytesIO(content)) as pdf:
                texts = []
                for page in pdf.pages[:2]:
                    texts.append(page.extract_text() or "")
            day, nav, sum_nav = _scan_text_for_fields("\n".join(texts))
            reg = fallback_reg or ""
            name = fallback_name or ""
            if day and (nav is not None or sum_nav is not None) and reg and name:
                if sum_nav is None:
                    sum_nav = nav
                records.append(ExtractRecord(reg, name, day, nav, sum_nav, "pdf"))
        except Exception:
            pass
        return records

    # excel
    is_xlsx = filename.lower().endswith((".xlsx", ".xlsm", ".xltx", ".xltm"))
    is_xls = filename.lower().endswith(".xls")

    if not (is_xlsx or is_xls):
        return records

    # 少数机构会把 xlsx 误命名成 xls，这里按文件头做一次签名修正。
    sig = content[:8]
    if sig.startswith(b"PK\x03\x04"):
        is_xlsx = True
        is_xls = False

    try:
        if is_xlsx:
            sheets = pd.read_excel(io.BytesIO(content), sheet_name=None, engine="openpyxl")
        else:
            try:
                import xlrd  # noqa: F401
            except ModuleNotFoundError:
                return records
            sheets = pd.read_excel(io.BytesIO(content), sheet_name=None, engine="xlrd")
    except Exception as e:
        logging.getLogger("fund_etl").warning(f"Excel read failed for {filename}: {e}")
        return records

    def _source_priority(src: str) -> int:
        if src.startswith("excel-table:"):
            return 3
        if src.startswith("excel-kv:"):
            return 2
        if src.startswith("excel-scan:"):
            return 1
        return 0

    def _choose_better(a: ExtractRecord, b: ExtractRecord) -> ExtractRecord:
        # 谁信息更“像净值记录”就保留谁
        score_a = _source_priority(a.source) + (1 if a.nav is not None else 0) + (1 if a.sum_nav is not None else 0)
        score_b = _source_priority(b.source) + (1 if b.nav is not None else 0) + (1 if b.sum_nav is not None else 0)
        return a if score_a >= score_b else b

    # 全局去重：同一产品+同一天只保留一条“更好”的
    dedup: Dict[Tuple[str, dt.date], ExtractRecord] = {}

    for sheet_name, df in sheets.items():
        if df is None or df.empty:
            continue

        # -------- 1) 优先：按“当前列名就是表头”解析（最常见） --------
        date_col = _find_col(df, ALIASES["date"])
        nav_col = _find_col(df, ALIASES["nav"], avoid_keywords=["日期", "date", "asofdate", "navdate"])
        sum_col = _find_col(df, ALIASES["sum_nav"], avoid_keywords=["日期", "date", "asofdate", "navdate"])
        code_col = _find_col(df, ALIASES["reg_code"])
        name_col = _find_col(df, ALIASES["fund_name"])

        if date_col and (nav_col or sum_col):
            for _, row in df.iterrows():
                day = normalize_date(row.get(date_col))
                if not day:
                    continue

                reg = str(row.get(code_col)).strip() if code_col else (fallback_reg or "")
                name = str(row.get(name_col)).strip() if name_col else (fallback_name or "")

                nav = normalize_number(row.get(nav_col)) if nav_col else None
                sum_nav = normalize_number(row.get(sum_col)) if sum_col else None
                if sum_nav is None:
                    sum_nav = nav

                reg = (reg or "").strip()
                name = (name or "").strip()
                if not (reg and name and (nav is not None or sum_nav is not None)):
                    continue

                r = ExtractRecord(reg, name, day, nav, sum_nav, f"excel-table:{sheet_name}")
                k = (r.reg_code, r.trading_day)
                dedup[k] = _choose_better(dedup[k], r) if k in dedup else r

            # 这个 sheet 已经按表格解析到东西了，就不再用“扫全文/kv/再猜表头”这些高风险兜底
            continue

        # -------- 2) 兜底：整体文本扫描（只适合键值对/公告类，不适合大表） --------
        flat_text = " ".join([str(x) for x in df.to_numpy().flatten() if str(x) != "nan"])
        day, nav, sum_nav = _scan_text_for_fields(flat_text)
        if day and (nav is not None or sum_nav is not None):
            reg = (fallback_reg or "").strip()
            name = (fallback_name or "").strip()
            if reg and name:
                if sum_nav is None:
                    sum_nav = nav
                r = ExtractRecord(reg, name, day, nav, sum_nav, f"excel-scan:{sheet_name}")
                k = (r.reg_code, r.trading_day)
                dedup[k] = _choose_better(dedup[k], r) if k in dedup else r

        # -------- 3) 垂直键值对布局 --------
        if df.shape[1] in (2, 3) and df.shape[0] >= 8:
            df2 = df.copy()
            if df2.shape[1] == 3:
                df2 = df2[[df2.columns[0], df2.columns[-1]]]
            df2.columns = ["k", "v"]
            kv = {}
            for _, row in df2.iterrows():
                k0 = str(row["k"]).strip().strip(":：")
                v0 = str(row["v"]).strip()
                if not k0 or k0.lower() in {"nan", "none"}:
                    continue
                kv[k0] = v0

            reg = None
            name = None
            day = None
            nav = None
            sum_nav = None

            for k0, v0 in kv.items():
                if any(a.strip(":：") in k0 for a in ALIASES["reg_code"]):
                    reg = v0
                if any(a.strip(":：") in k0 for a in ALIASES["fund_name"]):
                    name = v0
                if any(a.strip(":：") in k0 for a in ALIASES["date"]):
                    day = normalize_date(v0)
                if any(a.strip(":：") in k0 for a in ALIASES["nav"]):
                    nav = normalize_number(v0)
                if any(a.strip(":：") in k0 for a in ALIASES["sum_nav"]):
                    sum_nav = normalize_number(v0)
                if not day:
                    d_key = normalize_date(k0)
                    if d_key:
                        day = d_key

            reg = (reg or fallback_reg or "").strip()
            name = (name or fallback_name or "").strip()
            if day and reg and name and (nav is not None or sum_nav is not None):
                if sum_nav is None:
                    sum_nav = nav
                r = ExtractRecord(reg, name, day, nav, sum_nav, f"excel-kv:{sheet_name}")
                k = (r.reg_code, r.trading_day)
                dedup[k] = _choose_better(dedup[k], r) if k in dedup else r
                continue

        # -------- 4) 最后兜底：把第一行当表头再试一次（应对 header=None 的奇葩表） --------
        if df.shape[0] >= 2:
            df3 = df.copy()
            df3.columns = [str(x) for x in df3.iloc[0].tolist()]
            df3 = df3.iloc[1:].reset_index(drop=True)

            date_col = _find_col(df3, ALIASES["date"])
            nav_col = _find_col(df3, ALIASES["nav"], avoid_keywords=["日期", "date", "asofdate", "navdate"])
            sum_col = _find_col(df3, ALIASES["sum_nav"], avoid_keywords=["日期", "date", "asofdate", "navdate"])
            code_col = _find_col(df3, ALIASES["reg_code"])
            name_col = _find_col(df3, ALIASES["fund_name"])

            if date_col and (nav_col or sum_col):
                for _, row in df3.iterrows():
                    day = normalize_date(row.get(date_col))
                    if not day:
                        continue
                    reg = str(row.get(code_col)).strip() if code_col else (fallback_reg or "")
                    name = str(row.get(name_col)).strip() if name_col else (fallback_name or "")
                    nav = normalize_number(row.get(nav_col)) if nav_col else None
                    sum_nav = normalize_number(row.get(sum_col)) if sum_col else None
                    if sum_nav is None:
                        sum_nav = nav
                    reg = (reg or "").strip()
                    name = (name or "").strip()
                    if reg and name and (nav is not None or sum_nav is not None):
                        r = ExtractRecord(reg, name, day, nav, sum_nav, f"excel-table:{sheet_name}")
                        k = (r.reg_code, r.trading_day)
                        dedup[k] = _choose_better(dedup[k], r) if k in dedup else r

    # 输出：保留所有日期（按产品+日期去重后），按 reg_code、trading_day 排序
    out = list(dedup.values())
    out.sort(key=lambda x: (x.reg_code, x.trading_day))
    return out


# -----------------------------
# .eml 解析入口：HTML优先 + 附件兜底
# -----------------------------

def parse_eml_bytes(eml_bytes: bytes,
                    cfg: Dict[str, Any],
                    raw_eml_path: Optional[str] = None,
                    logger: Optional[logging.Logger] = None) -> Dict[str, Any]:
    """
    return dict:
      - ok: bool
      - meta: {subject, sender, date, message_id}
      - records: list[dict]
      - attachments_saved: list[path]
      - error: str
    """
    logger = logger or logging.getLogger("fund_etl")

    msg = email.message_from_bytes(eml_bytes, policy=email.policy.default)

    subject = decode_header_value(msg.get("Subject"))
    sender = decode_header_value(msg.get("From"))
    date_raw = msg.get("Date", "")
    email_date = parse_email_date(date_raw)
    message_id = (msg.get("Message-ID") or "").strip()

    fallback_reg, fallback_name = _guess_from_subject(subject)

    meta = {
        "subject": subject,
        "sender": sender,
        "date": email_date,
        "message_id": message_id,
    }

    # 读取HTML正文
    html = ""
    text_plain = ""
    for part in msg.walk():
        if part.is_multipart():
            continue
        ctype = part.get_content_type()
        disp = part.get_content_disposition()
        if disp == "attachment":
            continue
        try:
            payload = part.get_content()
        except Exception:
            payload = part.get_payload(decode=True) or b""
            payload = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
        if ctype == "text/html":
            html = payload
        elif ctype == "text/plain":
            text_plain = payload

    prefer_latest = bool(cfg.get("etl", {}).get("prefer_latest_row", True))

    # 先解析正文
    records = extract_from_html(html, fallback_reg, fallback_name, prefer_latest_row=prefer_latest)

    # 若正文没拿到，则从 plain text 兜底扫一把
    if not records and text_plain:
        day, nav, sum_nav = _scan_text_for_fields(text_plain)
        if day and (nav is not None or sum_nav is not None) and fallback_reg and fallback_name:
            if sum_nav is None:
                sum_nav = nav
            records = [ExtractRecord(fallback_reg, fallback_name, day, nav, sum_nav, "text")]

    # 保存并解析附件（无论正文是否有记录，都解析：用于补全、兜底）
    att_dir = cfg.get("etl", {}).get("attachments_dir", "data/attachments")
    ensure_dir(att_dir)
    attachments_saved = []

    attachment_records: List[ExtractRecord] = []
    for part in msg.walk():
        if part.is_multipart():
            continue
        if part.get_content_disposition() != "attachment":
            continue
        fname = part.get_filename() or "attachment.bin"
        fname = decode_header_value(fname)
        data = part.get_payload(decode=True) or b""
        safe_name = re.sub(r"[\\/:*?\"<>|]+", "_", fname)
        out_path = os.path.join(att_dir, safe_name)
        # 防止覆盖：同名加时间戳
        if os.path.exists(out_path):
            stem, ext = os.path.splitext(safe_name)
            out_path = os.path.join(att_dir, f"{stem}_{int(time.time())}{ext}")
        with open(out_path, "wb") as f:
            f.write(data)
        attachments_saved.append(out_path)

        # 解析附件
        attachment_records.extend(extract_from_excel_bytes(data, fname, fallback_reg, fallback_name))

    # 合并：以正文为主；若正文记录缺 sum_nav / nav，用附件补
    merged: Dict[Tuple[str, dt.date], ExtractRecord] = {}
    for r in attachment_records:
        merged[(r.reg_code, r.trading_day)] = r
    for r in records:
        key = (r.reg_code, r.trading_day)
        if key in merged:
            a = merged[key]
            # 补空值
            nav = r.nav if r.nav is not None else a.nav
            sum_nav = r.sum_nav if r.sum_nav is not None else a.sum_nav
            merged[key] = ExtractRecord(r.reg_code, r.fund_name or a.fund_name, r.trading_day, nav, sum_nav, r.source,
                                        notes=(r.notes or "") + ((" | " + a.source) if a.source else ""))
        else:
            merged[key] = r

    final_records = list(merged.values())
    final_records.sort(key=lambda x: (x.reg_code, x.trading_day))

    ok = len(final_records) > 0

    out_records = []
    for r in final_records:
        out_records.append({
            "reg_code": r.reg_code,
            "fund_name": r.fund_name,
            "trading_day": r.trading_day.isoformat(),
            "nav": r.nav,
            "sum_nav": r.sum_nav,
            "source": r.source,
            "notes": r.notes,
        })

    return {
        "ok": ok,
        "meta": meta,
        "records": out_records,
        "attachments_saved": attachments_saved,
        "error": "" if ok else "no_records_extracted",
        "raw_eml_path": raw_eml_path,
    }


def parse_eml_file(path: str, cfg: Dict[str, Any], logger: logging.Logger) -> Dict[str, Any]:
    with open(path, "rb") as f:
        eml_bytes = f.read()
    return parse_eml_bytes(eml_bytes, cfg, raw_eml_path=path, logger=logger)


# -----------------------------
# 报告输出
# -----------------------------

def write_report(report_dir: str, run_name: str, results: List[Dict[str, Any]]) -> str:
    ensure_dir(report_dir)
    ts = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    out_json = os.path.join(report_dir, f"{run_name}_{ts}.json")
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)

    # 也输出一个汇总CSV（每条净值记录一行）
    out_csv = os.path.join(report_dir, f"{run_name}_{ts}.csv")
    with open(out_csv, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=[
            "email_subject", "sender", "email_date",
            "reg_code", "fund_name", "trading_day", "nav", "sum_nav", "source", "notes"
        ])
        w.writeheader()
        for r in results:
            meta = r.get("meta", {})
            for rec in r.get("records", []):
                w.writerow({
                    "email_subject": meta.get("subject", ""),
                    "sender": meta.get("sender", ""),
                    "email_date": meta.get("date", ""),
                    "reg_code": rec.get("reg_code", ""),
                    "fund_name": rec.get("fund_name", ""),
                    "trading_day": rec.get("trading_day", ""),
                    "nav": rec.get("nav", ""),
                    "sum_nav": rec.get("sum_nav", ""),
                    "source": rec.get("source", ""),
                    "notes": rec.get("notes", ""),
                })
    return out_json


# -----------------------------
# 入库（session级）
# -----------------------------

def ingest_results(engine, results: List[Dict[str, Any]], logger: logging.Logger) -> Dict[str, int]:
    stats = {"fund_info_upsert": 0, "nav_inserted": 0, "nav_updated": 0, "nav_skipped": 0, "nav_failed": 0}

    with Session(engine) as session:
        for item in results:
            if not item.get("ok"):
                continue
            meta = item.get("meta", {})
            for rec in item.get("records", []):
                try:
                    reg = rec["reg_code"]
                    name = rec["fund_name"]
                    day = normalize_date(rec["trading_day"])
                    nav = rec.get("nav")
                    sum_nav = rec.get("sum_nav")
                    if not (reg and name and day):
                        stats["nav_failed"] += 1
                        continue

                    fund_id = upsert_fund_info(session, reg, name, custodian=None)
                    stats["fund_info_upsert"] += 1

                    changed, action = upsert_fund_nav(
                        session, fund_id, day, nav, sum_nav,
                        meta={
                            "source": rec.get("source", "unknown"),
                            "sender": meta.get("sender"),
                            "email_subject": meta.get("subject"),
                            "email_date": meta.get("date"),
                            "raw_eml_path": item.get("raw_eml_path"),
                            "notes": rec.get("notes", ""),
                        }
                    )
                    if action == "inserted":
                        stats["nav_inserted"] += 1
                    elif action == "updated":
                        stats["nav_updated"] += 1
                    else:
                        stats["nav_skipped"] += 1

                except Exception as e:
                    logger.error(f"入库失败: {e} | rec={rec}")
                    stats["nav_failed"] += 1

        session.commit()

    return stats
