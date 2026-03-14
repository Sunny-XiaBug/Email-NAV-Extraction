#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import os
import glob
import argparse
from fund_etl import load_config, setup_logger, make_engine, init_db, parse_eml_file, write_report, ingest_results

def main():
    ap = argparse.ArgumentParser(description="Parse local .eml files (small batch test).")
    ap.add_argument("--config", default="config.json", help="config.json path (default: ./config.json)")
    ap.add_argument("--input", required=True, help="Folder containing .eml files, or a single .eml path")
    ap.add_argument("--limit", type=int, default=20, help="Only parse first N .eml (default 20)")
    ap.add_argument("--db", choices=["sqlite", "mysql", "none"], default=None, help="Override db backend")
    ap.add_argument("--no-ingest", action="store_true", help="Do not write to DB, only output report")
    args = ap.parse_args()

    cfg_path = args.config
    if not os.path.exists(cfg_path):
        # fallback
        if os.path.exists("config.example.json"):
            cfg_path = "config.example.json"
        else:
            raise FileNotFoundError("config.json not found and no config.example.json")

    cfg = load_config(cfg_path)

    if args.db:
        if args.db == "none":
            cfg["db"]["backend"] = "sqlite"  # still needed for engine, but we won't ingest
        else:
            cfg["db"]["backend"] = args.db

    log_path = "data/local_test.log"
    os.makedirs("data", exist_ok=True)
    logger = setup_logger(log_path)

    # Collect .eml paths
    if os.path.isdir(args.input):
        emls = sorted(glob.glob(os.path.join(args.input, "*.eml")))
    else:
        emls = [args.input]

    emls = emls[: args.limit]

    logger.info(f"Local test: total eml files to parse = {len(emls)}")

    results = []
    ok_files = []
    fail_files = []

    for p in emls:
        try:
            r = parse_eml_file(p, cfg, logger)
            r["raw_eml_path"] = p
            results.append(r)
            if r.get("ok"):
                ok_files.append(p)
                logger.info(f"PASS: {os.path.basename(p)} -> {len(r.get('records', []))} record(s)")
            else:
                fail_files.append((p, r.get("error", "")))
                logger.warning(f"FAIL: {os.path.basename(p)} -> {r.get('error', '')}")
        except Exception as e:
            fail_files.append((p, str(e)))
            logger.exception(f"FAIL (exception): {os.path.basename(p)}")

    # report
    report_dir = cfg.get("etl", {}).get("report_dir", "data/reports")
    out_json = write_report(report_dir, "local_test", results)
    logger.info(f"Report written: {out_json}")

    # ingest
    if not args.no_ingest:
        engine = make_engine(cfg)
        init_db(engine)
        stats = ingest_results(engine, results, logger)
        logger.info(f"DB ingest stats: {stats}")

    # print summary
    print("\n=== SUMMARY ===")
    print(f"Parsed: {len(emls)}")
    print(f"PASS:   {len(ok_files)}")
    print(f"FAIL:   {len(fail_files)}")
    if fail_files:
        print("\nFailed list:")
        for p, reason in fail_files:
            print(f"- {os.path.basename(p)} :: {reason}")
    print(f"\nReport: {out_json}")

if __name__ == "__main__":
    main()
