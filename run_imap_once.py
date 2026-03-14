#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import os
import argparse
import imaplib
import email
import email.policy
import re
from fund_etl import load_config, setup_logger, make_engine, init_db, parse_eml_bytes, write_report, ingest_results, ensure_dir

def connect(cfg):
    e = cfg["email"]
    mail = imaplib.IMAP4_SSL(e["imap_server"], e.get("imap_port", 993))
    mail.login(e["username"], e["password"])
    mail.select(e.get("mailbox", "INBOX"), readonly=True)
    return mail

def main():
    ap = argparse.ArgumentParser(description="Fetch latest N emails via IMAP and parse NAV.")
    ap.add_argument("--config", default="config.json", help="config.json path")
    ap.add_argument("--limit", type=int, default=20, help="Fetch latest N emails (default 20)")
    ap.add_argument("--db", choices=["sqlite", "mysql", "none"], default=None, help="Override db backend")
    ap.add_argument("--no-ingest", action="store_true", help="Do not write to DB, only output report")
    ap.add_argument("--save-raw", action="store_true", help="Save raw .eml into data/raw_eml/")
    args = ap.parse_args()

    cfg_path = args.config
    if not os.path.exists(cfg_path):
        if os.path.exists("config.example.json"):
            cfg_path = "config.example.json"
        else:
            raise FileNotFoundError("config.json not found and no config.example.json")
    cfg = load_config(cfg_path)

    if args.db:
        if args.db == "none":
            cfg["db"]["backend"] = "sqlite"
        else:
            cfg["db"]["backend"] = args.db

    os.makedirs("data", exist_ok=True)
    logger = setup_logger("data/imap_test.log")

    mail = connect(cfg)

    try:
        status, data = mail.search(None, "ALL")
        if status != "OK":
            raise RuntimeError("IMAP SEARCH failed")
        ids = data[0].split() if data and data[0] else []
        ids = ids[-args.limit:]  # last N
        logger.info(f"IMAP fetch: total ids={len(ids)} (latest {args.limit})")

        raw_dir = cfg.get("etl", {}).get("raw_eml_dir", "data/raw_eml")
        ensure_dir(raw_dir)

        results = []
        ok_cnt = 0
        fail_cnt = 0

        # Helper to process one email
        def process_one(mid_str, eml_data):
            nonlocal ok_cnt, fail_cnt
            raw_path = None
            if args.save_raw or cfg.get("etl", {}).get("save_raw_eml", True):
                raw_path = os.path.join(raw_dir, f"{mid_str}.eml")
                # Avoid re-downloading/re-writing if exists? No, always overwrite to be safe or maybe check?
                # Just write.
                with open(raw_path, "wb") as f:
                    f.write(eml_data)
            
            r = parse_eml_bytes(eml_data, cfg, raw_eml_path=raw_path, logger=logger)
            results.append(r)
            if r.get("ok"):
                ok_cnt += 1
                logger.info(f"PASS: {r.get('meta',{}).get('subject','')[:80]}")
            else:
                fail_cnt += 1
                logger.warning(f"FAIL: {r.get('meta',{}).get('subject','')[:80]} -> {r.get('error','')}")

        # Batch fetch
        ids_to_process = ids[::-1]
        batch_size = 20
        
        for i in range(0, len(ids_to_process), batch_size):
            batch = ids_to_process[i : i + batch_size]
            batch_str = ",".join([x.decode() if isinstance(x, bytes) else str(x) for x in batch])
            
            logger.info(f"Fetching batch {i//batch_size + 1}/{len(ids_to_process)//batch_size + 1} (ids: {batch[0]}..{batch[-1]})")
            
            try:
                status, data = mail.fetch(batch_str, "(RFC822)")
                if status != "OK":
                    logger.warning(f"Batch fetch failed for {batch_str}, falling back to sequential.")
                    # Fallback
                    for mid in batch:
                        status_s, data_s = mail.fetch(mid, "(RFC822)")
                        if status_s == "OK":
                             mid_s = mid.decode() if isinstance(mid, bytes) else str(mid)
                             process_one(mid_s, data_s[0][1])
                        else:
                             fail_cnt += 1
                    continue
                
                # Parse batch results
                # data is list of (header, body) tuples and ')' strings
                for part in data:
                    if isinstance(part, tuple):
                        header = part[0]
                        body = part[1]
                        # header e.g. b'123 (RFC822 {size}'
                        # extract ID
                        m = re.match(rb"^(\d+)\s", header)
                        if m:
                            mid_str = m.group(1).decode()
                            process_one(mid_str, body)
                        else:
                            # Fallback if regex fails (unlikely)
                            logger.warning(f"Could not parse ID from header: {header[:50]}")
                            
            except Exception as e:
                logger.error(f"Batch processing exception: {e}")
                fail_cnt += len(batch)

        report_dir = cfg.get("etl", {}).get("report_dir", "data/reports")
        out_json = write_report(report_dir, "imap_test", results)
        logger.info(f"Report written: {out_json}")

        if not args.no_ingest:
            engine = make_engine(cfg)
            init_db(engine)
            stats = ingest_results(engine, results, logger)
            logger.info(f"DB ingest stats: {stats}")

        print("\n=== SUMMARY ===")
        print(f"Fetched: {len(ids)}")
        print(f"PASS:    {ok_cnt}")
        print(f"FAIL:    {fail_cnt}")
        print(f"Report:  {out_json}")

    finally:
        try:
            mail.logout()
        except Exception:
            pass

if __name__ == "__main__":
    main()
