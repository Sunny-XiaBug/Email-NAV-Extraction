#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st


SHOWCASE_DIR = Path("showcase")
EMAILS_PATH = SHOWCASE_DIR / "demo_emails.json"
NAV_PATH = SHOWCASE_DIR / "demo_nav.csv"
KPI_PATH = SHOWCASE_DIR / "demo_kpis.json"

VIEW_LABELS = {
    "overview": "公开演示总览",
    "emails": "解析邮件",
    "detail": "邮件明细",
    "anomalies": "异常与边界",
}

STATUS_COLORS = {
    "成功": "#0f766e",
    "失败": "#b42318",
    "已入库": "#1d4ed8",
}


st.set_page_config(
    page_title="私募投研邮件解析公开演示版",
    layout="wide",
    initial_sidebar_state="expanded",
)


def inject_styles() -> None:
    st.markdown(
        """
        <style>
        :root {
          --ink: #132238;
          --muted: #5a6b82;
          --brand: #b6462d;
          --brand-soft: #f6d4c5;
          --surface: rgba(255, 255, 255, 0.9);
          --line: rgba(19, 34, 56, 0.1);
          --shadow: 0 20px 45px rgba(20, 38, 66, 0.08);
        }
        .stApp {
          background:
            radial-gradient(circle at top left, rgba(182, 70, 45, 0.12), transparent 34%),
            radial-gradient(circle at top right, rgba(19, 34, 56, 0.12), transparent 30%),
            linear-gradient(180deg, #f8f4ef 0%, #eef2f7 100%);
          color: var(--ink);
        }
        [data-testid="stHeader"], footer {
          visibility: hidden;
        }
        .hero-card, .metric-card, .panel-card {
          background: var(--surface);
          border: 1px solid var(--line);
          border-radius: 24px;
          box-shadow: var(--shadow);
        }
        .hero-card {
          padding: 1.4rem 1.6rem;
          margin-bottom: 1.2rem;
        }
        .hero-kicker {
          display: inline-block;
          font-size: 0.84rem;
          letter-spacing: 0.12em;
          color: var(--brand);
          text-transform: uppercase;
          margin-bottom: 0.6rem;
        }
        .hero-title {
          font-family: "Songti SC", "Noto Serif CJK SC", serif;
          font-size: 2rem;
          line-height: 1.2;
          margin: 0 0 0.4rem 0;
        }
        .hero-desc {
          color: var(--muted);
          font-size: 1rem;
          margin: 0;
        }
        .metric-card {
          padding: 1rem 1.1rem;
          min-height: 138px;
        }
        .metric-label {
          color: var(--muted);
          font-size: 0.92rem;
          margin-bottom: 0.35rem;
        }
        .metric-value {
          font-size: 2rem;
          font-weight: 700;
          color: var(--ink);
          margin-bottom: 0.2rem;
        }
        .metric-note {
          color: var(--muted);
          font-size: 0.88rem;
        }
        .panel-card {
          padding: 1rem 1rem 0.2rem 1rem;
          margin-bottom: 1rem;
        }
        .status-pill {
          display: inline-block;
          padding: 0.28rem 0.7rem;
          border-radius: 999px;
          font-size: 0.82rem;
          font-weight: 600;
          color: white;
          background: var(--brand);
        }
        .meta-grid {
          display: grid;
          grid-template-columns: repeat(4, minmax(0, 1fr));
          gap: 0.9rem;
          margin-top: 0.8rem;
        }
        .meta-item {
          padding: 0.9rem 1rem;
          border-radius: 18px;
          background: rgba(255, 255, 255, 0.75);
          border: 1px solid var(--line);
        }
        .meta-label {
          color: var(--muted);
          font-size: 0.84rem;
          margin-bottom: 0.35rem;
        }
        .meta-value {
          font-size: 1rem;
          font-weight: 600;
          color: var(--ink);
          word-break: break-word;
        }
        .attachment-list {
          display: flex;
          flex-wrap: wrap;
          gap: 0.5rem;
          margin-top: 0.9rem;
        }
        .attachment-chip {
          background: rgba(182, 70, 45, 0.08);
          color: var(--brand);
          border: 1px solid rgba(182, 70, 45, 0.14);
          border-radius: 999px;
          padding: 0.35rem 0.7rem;
          font-size: 0.84rem;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


@st.cache_data(show_spinner=False)
def load_demo_data() -> tuple[list[dict], pd.DataFrame, dict]:
    if not EMAILS_PATH.exists() or not NAV_PATH.exists() or not KPI_PATH.exists():
        raise FileNotFoundError("showcase 目录缺少 demo_emails.json、demo_nav.csv 或 demo_kpis.json。")
    emails_payload = json.loads(EMAILS_PATH.read_text(encoding="utf-8"))
    emails = emails_payload.get("emails") or []
    nav_df = pd.read_csv(NAV_PATH)
    if not nav_df.empty:
        for column in ["email_day", "trading_day"]:
            if column in nav_df.columns:
                nav_df[column] = pd.to_datetime(nav_df[column], errors="coerce")
    kpis = json.loads(KPI_PATH.read_text(encoding="utf-8"))
    return emails, nav_df, kpis


def format_metric(label: str, value: str, note: str) -> str:
    return f"""
    <div class="metric-card">
      <div class="metric-label">{label}</div>
      <div class="metric-value">{value}</div>
      <div class="metric-note">{note}</div>
    </div>
    """


def hero_block(summary: dict) -> None:
    span = summary.get("date_span") or {}
    st.markdown(
        f"""
        <div class="hero-card">
          <div class="hero-kicker">Private Research Email Parsing Showcase</div>
          <div class="hero-title">私募投研邮件解析公开演示版</div>
          <p class="hero-desc">
            用脱敏后的真实结构数据，展示邮件净值抽取、结构化沉淀、异常追踪与结果复盘。
            覆盖邮件时间范围 {span.get("email_start", "—")} 至 {span.get("email_end", "—")}。
          </p>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_metric_row(summary: dict) -> None:
    cols = st.columns(4)
    metrics = [
        ("演示邮件量", f"{summary.get('email_count', 0):,}", "邮件级解析结果"),
        ("成功率", f"{summary.get('success_rate', 0.0) * 100:.1f}%", "公开版保留真实结构分布"),
        ("结构化净值行", f"{summary.get('structured_nav_count', 0):,}", "用于总览与趋势分析"),
        ("覆盖产品数", f"{summary.get('distinct_products', 0):,}", "跨邮件稳定映射后的产品实体"),
    ]
    for column, metric in zip(cols, metrics):
        column.markdown(format_metric(*metric), unsafe_allow_html=True)


def get_current_view() -> str:
    current_view = st.query_params.get("view", "overview")
    return current_view if current_view in VIEW_LABELS else "overview"


def set_view(view: str, email_id: str | None = None) -> None:
    st.query_params["view"] = view
    if email_id:
        st.query_params["email_id"] = email_id
    elif "email_id" in st.query_params:
        del st.query_params["email_id"]


def render_sidebar(emails: list[dict], current_view: str) -> tuple[str, str]:
    st.sidebar.markdown("## 演示导航")
    selected_label = st.sidebar.radio(
        "页面",
        options=list(VIEW_LABELS.values()),
        index=list(VIEW_LABELS.keys()).index(current_view),
    )
    selected_view = next(key for key, label in VIEW_LABELS.items() if label == selected_label)
    if selected_view != current_view:
        set_view(selected_view)
        current_view = selected_view

    email_options = {item["email_id"]: f"{item['email_id']} · {item['subject_alias']}" for item in emails}
    default_email_id = st.query_params.get("email_id", "")
    if default_email_id not in email_options and emails:
        default_email_id = emails[0]["email_id"]
    selected_email_id = default_email_id
    if emails:
        selected_email_id = st.sidebar.selectbox(
            "示例邮件",
            options=list(email_options.keys()),
            index=list(email_options.keys()).index(default_email_id),
            format_func=lambda key: email_options[key],
        )
        if selected_email_id != default_email_id:
            set_view(current_view, selected_email_id)

    st.sidebar.markdown("---")
    st.sidebar.caption("数据来源：`showcase/demo_emails.json` + `showcase/demo_nav.csv`")
    st.sidebar.caption("当前界面不依赖真实 IMAP、真实附件与真实数据库。")
    return current_view, selected_email_id


def render_overview(emails: list[dict], nav_df: pd.DataFrame, kpis: dict) -> None:
    st.title("公开演示总览")
    hero_block(kpis.get("summary") or {})
    render_metric_row(kpis.get("summary") or {})

    charts = kpis.get("charts") or {}
    source_df = pd.DataFrame(charts.get("source_distribution") or [])
    channel_df = pd.DataFrame(charts.get("channel_distribution") or [])
    daily_df = pd.DataFrame(charts.get("daily_email_trend") or [])
    if not daily_df.empty:
        daily_df["date"] = pd.to_datetime(daily_df["date"], errors="coerce")

    left, right = st.columns([1.1, 0.9])
    with left:
        st.markdown('<div class="panel-card">', unsafe_allow_html=True)
        st.subheader("邮件解析趋势")
        if daily_df.empty:
            st.info("暂无趋势数据。")
        else:
            fig = px.area(
                daily_df,
                x="date",
                y=["success_count", "failure_count"],
                color_discrete_map={
                    "success_count": STATUS_COLORS["成功"],
                    "failure_count": STATUS_COLORS["失败"],
                },
            )
            fig.update_layout(
                height=360,
                margin=dict(l=10, r=10, t=30, b=10),
                legend_title_text="邮件状态",
                paper_bgcolor="rgba(0,0,0,0)",
                plot_bgcolor="rgba(0,0,0,0)",
            )
            st.plotly_chart(fig, use_container_width=True)
        st.markdown("</div>", unsafe_allow_html=True)

    with right:
        st.markdown('<div class="panel-card">', unsafe_allow_html=True)
        st.subheader("解析来源分布")
        if source_df.empty:
            st.info("暂无来源分布。")
        else:
            fig = px.bar(
                source_df.head(8),
                x="count",
                y="label",
                orientation="h",
                color="count",
                color_continuous_scale=["#f6d4c5", "#b6462d"],
            )
            fig.update_layout(
                height=360,
                margin=dict(l=10, r=10, t=30, b=10),
                coloraxis_showscale=False,
                yaxis_title="",
                xaxis_title="邮件命中次数",
                paper_bgcolor="rgba(0,0,0,0)",
                plot_bgcolor="rgba(0,0,0,0)",
            )
            st.plotly_chart(fig, use_container_width=True)
        st.markdown("</div>", unsafe_allow_html=True)

    lower_left, lower_right = st.columns([1, 1])
    with lower_left:
        st.markdown('<div class="panel-card">', unsafe_allow_html=True)
        st.subheader("投递类型分布")
        if channel_df.empty:
            st.info("暂无投递类型数据。")
        else:
            fig = px.pie(
                channel_df,
                names="label",
                values="count",
                hole=0.55,
                color_discrete_sequence=["#b6462d", "#da7f5d", "#f2b38f", "#4a6280", "#6b88a8"],
            )
            fig.update_layout(height=360, margin=dict(l=10, r=10, t=30, b=10))
            st.plotly_chart(fig, use_container_width=True)
        st.markdown("</div>", unsafe_allow_html=True)

    with lower_right:
        st.markdown('<div class="panel-card">', unsafe_allow_html=True)
        st.subheader("入库样例预览")
        preview_df = nav_df.copy()
        if preview_df.empty:
            st.info("暂无结构化数据。")
        else:
            preview_df = preview_df.sort_values(["trading_day", "product_code"], ascending=[False, True]).head(12)
            preview_df["trading_day"] = preview_df["trading_day"].dt.strftime("%Y-%m-%d")
            st.dataframe(
                preview_df[["product_code", "product_name", "trading_day", "nav", "sum_nav", "source"]],
                width="stretch",
                hide_index=True,
                height=345,
            )
        st.markdown("</div>", unsafe_allow_html=True)


def render_emails(emails: list[dict]) -> None:
    st.title("解析邮件")
    if not emails:
        st.warning("暂无邮件级演示数据。")
        return

    email_df = pd.DataFrame([
        {
            "email_id": item["email_id"],
            "email_day": item["email_day"],
            "status": item["status"],
            "channel_label": item["channel_label"],
            "sender_alias": item["sender_alias"],
            "subject_alias": item["subject_alias"],
            "record_count": item["record_count"],
            "attachment_count": item["attachment_count"],
            "source_summary": " / ".join(item["source_tags"]),
        }
        for item in emails
    ])
    email_df["email_day"] = pd.to_datetime(email_df["email_day"], errors="coerce")

    filter_col1, filter_col2, filter_col3, filter_col4 = st.columns(4)
    with filter_col1:
        status_filter = st.multiselect("状态", sorted(email_df["status"].dropna().unique()), default=sorted(email_df["status"].dropna().unique()))
    with filter_col2:
        channel_filter = st.multiselect("投递类型", sorted(email_df["channel_label"].dropna().unique()), default=sorted(email_df["channel_label"].dropna().unique()))
    with filter_col3:
        source_options = sorted(email_df["source_summary"].dropna().unique())
        source_filter = st.multiselect("来源摘要", source_options, default=source_options)
    with filter_col4:
        keyword = st.text_input("关键词", placeholder="按邮件标题或发送方筛选")

    date_min = email_df["email_day"].min().date()
    date_max = email_df["email_day"].max().date()
    date_range = st.slider("日期范围", min_value=date_min, max_value=date_max, value=(date_min, date_max))

    filtered = email_df[
        email_df["status"].isin(status_filter)
        & email_df["channel_label"].isin(channel_filter)
        & email_df["source_summary"].isin(source_filter)
        & email_df["email_day"].between(pd.Timestamp(date_range[0]), pd.Timestamp(date_range[1]))
    ]
    if keyword:
        mask = filtered["subject_alias"].str.contains(keyword, case=False, na=False) | filtered["sender_alias"].str.contains(keyword, case=False, na=False)
        filtered = filtered[mask]

    st.caption(f"当前筛选命中 {len(filtered):,} 封演示邮件。")
    view_col, jump_col = st.columns([3, 1])
    with view_col:
        table_df = filtered.copy()
        table_df["email_day"] = table_df["email_day"].dt.strftime("%Y-%m-%d")
        st.dataframe(table_df, width="stretch", hide_index=True, height=560)
    with jump_col:
        if not filtered.empty:
            jump_id = st.selectbox(
                "跳转明细",
                options=filtered["email_id"].tolist(),
                format_func=lambda email_id: f"{email_id} · {filtered.set_index('email_id').loc[email_id, 'subject_alias'][:18]}",
            )
            if st.button("打开邮件明细", width="stretch"):
                set_view("detail", jump_id)
                st.rerun()


def render_detail(emails: list[dict], selected_email_id: str) -> None:
    st.title("邮件明细")
    if not emails:
        st.warning("暂无邮件级演示数据。")
        return

    selected = next((item for item in emails if item["email_id"] == selected_email_id), emails[0])
    status_color = STATUS_COLORS.get(selected["status"], "#b6462d")
    attachments_html = "".join(
        f'<span class="attachment-chip">{name}</span>' for name in selected["attachment_names"]
    ) or '<span class="attachment-chip">无附件</span>'

    st.markdown(
        f"""
        <div class="hero-card">
          <span class="status-pill" style="background:{status_color}">{selected['status']}</span>
          <div class="hero-title" style="font-size:1.6rem; margin-top:0.8rem;">{selected['subject_alias']}</div>
          <p class="hero-desc">这是一封脱敏后的演示邮件，用于展示邮件级结构化抽取、附件补全和异常追踪。</p>
          <div class="meta-grid">
            <div class="meta-item"><div class="meta-label">邮件编号</div><div class="meta-value">{selected['email_id']}</div></div>
            <div class="meta-item"><div class="meta-label">邮件日期</div><div class="meta-value">{selected['email_day'] or '未知日期'}</div></div>
            <div class="meta-item"><div class="meta-label">发送方</div><div class="meta-value">{selected['sender_alias']}</div></div>
            <div class="meta-item"><div class="meta-label">投递类型</div><div class="meta-value">{selected['channel_label']}</div></div>
          </div>
          <div class="meta-grid">
            <div class="meta-item"><div class="meta-label">记录条数</div><div class="meta-value">{selected['record_count']}</div></div>
            <div class="meta-item"><div class="meta-label">附件数量</div><div class="meta-value">{selected['attachment_count']}</div></div>
            <div class="meta-item"><div class="meta-label">来源摘要</div><div class="meta-value">{' / '.join(selected['source_tags']) or '未知来源'}</div></div>
            <div class="meta-item"><div class="meta-label">异常说明</div><div class="meta-value">{selected['error_type']}</div></div>
          </div>
          <div class="attachment-list">{attachments_html}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    detail_df = pd.DataFrame(selected["records"])
    left, right = st.columns([1.3, 0.7])
    with left:
        st.markdown('<div class="panel-card">', unsafe_allow_html=True)
        st.subheader("抽取结果")
        if detail_df.empty:
            st.info("这封邮件没有命中结构化记录，适合在异常页查看。")
        else:
            st.dataframe(detail_df, width="stretch", hide_index=True, height=460)
        st.markdown("</div>", unsafe_allow_html=True)

    with right:
        st.markdown('<div class="panel-card">', unsafe_allow_html=True)
        st.subheader("来源构成")
        if detail_df.empty:
            st.info("暂无来源构成。")
        else:
            source_df = detail_df.groupby("source", as_index=False).size()
            fig = px.pie(
                source_df,
                names="source",
                values="size",
                hole=0.58,
                color_discrete_sequence=["#b6462d", "#f0ad82", "#4a6280", "#8aa4bf"],
            )
            fig.update_layout(height=330, margin=dict(l=10, r=10, t=30, b=10))
            st.plotly_chart(fig, use_container_width=True)
        st.markdown("</div>", unsafe_allow_html=True)


def render_anomalies(emails: list[dict]) -> None:
    st.title("异常与边界")
    if not emails:
        st.warning("暂无异常演示数据。")
        return

    anomalies = [item for item in emails if item["status"] == "失败"]
    complex_cases = sorted(
        emails,
        key=lambda item: (item["attachment_count"], item["record_count"]),
        reverse=True,
    )[:12]

    metric_col1, metric_col2, metric_col3 = st.columns(3)
    metric_col1.markdown(
        format_metric("失败邮件", f"{len(anomalies):,}", "未抽取到记录或未命中可展示数据"),
        unsafe_allow_html=True,
    )
    metric_col2.markdown(
        format_metric(
            "复杂邮件峰值",
            f"{max((item['record_count'] for item in emails), default=0):,}",
            "单封邮件最大记录条数",
        ),
        unsafe_allow_html=True,
    )
    metric_col3.markdown(
        format_metric(
            "附件峰值",
            f"{max((item['attachment_count'] for item in emails), default=0):,}",
            "单封邮件最大附件数量",
        ),
        unsafe_allow_html=True,
    )

    left, right = st.columns([0.9, 1.1])
    with left:
        st.markdown('<div class="panel-card">', unsafe_allow_html=True)
        st.subheader("异常类型分布")
        anomaly_df = pd.DataFrame(anomalies)
        if anomaly_df.empty:
            st.success("本批次没有失败邮件。")
        else:
            error_df = anomaly_df.groupby("error_type", as_index=False).size()
            fig = px.bar(
                error_df,
                x="size",
                y="error_type",
                orientation="h",
                color="size",
                color_continuous_scale=["#ffd6cc", "#b42318"],
            )
            fig.update_layout(
                height=320,
                margin=dict(l=10, r=10, t=30, b=10),
                coloraxis_showscale=False,
                xaxis_title="异常邮件数",
                yaxis_title="",
                paper_bgcolor="rgba(0,0,0,0)",
                plot_bgcolor="rgba(0,0,0,0)",
            )
            st.plotly_chart(fig, use_container_width=True)
        st.markdown("</div>", unsafe_allow_html=True)

    with right:
        st.markdown('<div class="panel-card">', unsafe_allow_html=True)
        st.subheader("高复杂度邮件")
        complex_df = pd.DataFrame([
            {
                "email_id": item["email_id"],
                "邮件日期": item["email_day"],
                "邮件标题": item["subject_alias"],
                "记录条数": item["record_count"],
                "附件数量": item["attachment_count"],
                "状态": item["status"],
            }
            for item in complex_cases
        ])
        st.dataframe(complex_df, width="stretch", hide_index=True, height=360)
        st.markdown("</div>", unsafe_allow_html=True)

    if anomalies:
        st.markdown('<div class="panel-card">', unsafe_allow_html=True)
        st.subheader("失败邮件样例")
        sample_df = pd.DataFrame([
            {
                "email_id": item["email_id"],
                "邮件日期": item["email_day"],
                "投递类型": item["channel_label"],
                "发送方": item["sender_alias"],
                "异常说明": item["error_type"],
                "附件数量": item["attachment_count"],
                "标题": item["subject_alias"],
            }
            for item in anomalies
        ])
        st.dataframe(sample_df, width="stretch", hide_index=True, height=360)
        st.markdown("</div>", unsafe_allow_html=True)


def main() -> None:
    inject_styles()
    try:
        emails, nav_df, kpis = load_demo_data()
    except FileNotFoundError as exc:
        st.error(str(exc))
        st.info("请先运行 `python3 scripts/sanitize_demo_data.py` 生成公开演示数据。")
        return

    current_view = get_current_view()
    current_view, selected_email_id = render_sidebar(emails, current_view)

    if current_view == "overview":
        render_overview(emails, nav_df, kpis)
    elif current_view == "emails":
        render_emails(emails)
    elif current_view == "detail":
        render_detail(emails, selected_email_id)
    else:
        render_anomalies(emails)


if __name__ == "__main__":
    main()
