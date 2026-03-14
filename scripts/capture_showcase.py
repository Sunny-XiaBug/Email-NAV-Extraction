#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""Capture Streamlit showcase screenshots with Selenium + Safari."""

from __future__ import annotations

import argparse
import json
import signal
import time
from pathlib import Path
from urllib.parse import urlencode

from selenium import webdriver
from selenium.webdriver.chrome.options import Options as ChromeOptions
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait


class DriverTimeoutError(RuntimeError):
    pass


def build_url(base_url: str, **params: str) -> str:
    query = urlencode({key: value for key, value in params.items() if value})
    return f"{base_url}?{query}" if query else base_url


def load_recommended_ids(demo_kpis_path: Path) -> dict[str, str]:
    payload = json.loads(demo_kpis_path.read_text(encoding="utf-8"))
    return payload.get("recommended_ids") or {}


def _timeout_handler(_signum: int, _frame: object) -> None:
    raise DriverTimeoutError("Timed out while creating Safari WebDriver.")


def create_safari_driver(timeout_seconds: int = 12) -> webdriver.Safari:
    previous_handler = signal.getsignal(signal.SIGALRM)
    signal.signal(signal.SIGALRM, _timeout_handler)
    signal.alarm(timeout_seconds)
    try:
        driver = webdriver.Safari()
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous_handler)
    return driver


def create_chrome_driver() -> webdriver.Chrome:
    options = ChromeOptions()
    options.add_argument("--headless=new")
    options.add_argument("--window-size=1600,1700")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    chrome_binary = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
    if chrome_binary.exists():
        options.binary_location = str(chrome_binary)
    return webdriver.Chrome(options=options)


def create_driver(browser: str) -> tuple[webdriver.Remote, str]:
    if browser == "safari":
        return create_safari_driver(), "Safari"
    if browser == "chrome":
        return create_chrome_driver(), "Chrome"

    try:
        return create_safari_driver(), "Safari"
    except Exception as exc:
        print(f"Safari WebDriver unavailable: {exc}")
        return create_chrome_driver(), "Chrome"


def wait_for_page(driver: webdriver.Safari, marker_text: str) -> None:
    WebDriverWait(driver, 30).until(
        EC.presence_of_element_located((By.TAG_NAME, "body"))
    )
    WebDriverWait(driver, 30).until(
        EC.text_to_be_present_in_element((By.TAG_NAME, "body"), marker_text)
    )
    time.sleep(2)


def capture(driver: webdriver.Safari, url: str, marker_text: str, output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    driver.get(url)
    wait_for_page(driver, marker_text)
    driver.save_screenshot(str(output_path))
    print(f"Saved {output_path}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Capture Streamlit showcase screenshots.")
    parser.add_argument("--base-url", default="http://127.0.0.1:8501", help="Running Streamlit base URL.")
    parser.add_argument("--demo-kpis", type=Path, default=Path("showcase/demo_kpis.json"), help="demo_kpis.json path.")
    parser.add_argument("--output-dir", type=Path, default=Path("showcase/screenshots"), help="Screenshot output directory.")
    parser.add_argument("--browser", choices=["auto", "safari", "chrome"], default="auto", help="Browser for screenshots.")
    args = parser.parse_args()

    recommended_ids = load_recommended_ids(args.demo_kpis)
    detail_email_id = recommended_ids.get("detail_email_id", "")
    anomaly_email_id = recommended_ids.get("anomaly_email_id", "")

    driver, browser_used = create_driver(args.browser)
    driver.set_window_size(1600, 1700)
    print(f"Using {browser_used} for screenshots.")

    try:
        capture(
            driver,
            build_url(args.base_url, view="overview"),
            "公开演示总览",
            args.output_dir / "overview.png",
        )
        capture(
            driver,
            build_url(args.base_url, view="detail", email_id=detail_email_id),
            "邮件明细",
            args.output_dir / "email-detail.png",
        )
        capture(
            driver,
            build_url(args.base_url, view="anomalies", email_id=anomaly_email_id),
            "异常与边界",
            args.output_dir / "anomalies.png",
        )
    finally:
        driver.quit()


if __name__ == "__main__":
    main()
