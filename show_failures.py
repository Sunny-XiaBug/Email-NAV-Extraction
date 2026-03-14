#!/usr/bin/env python3
import json
import glob
import os

def main():
    # Find latest report
    reports = glob.glob("data/reports/*.json")
    if not reports:
        print("No reports found in data/reports/")
        return
    
    latest_report = max(reports, key=os.path.getmtime)
    print(f"Reading latest report: {latest_report}")
    
    with open(latest_report, 'r', encoding='utf-8') as f:
        data = json.load(f)
        
    failures = [x for x in data if not x.get('ok')]
    
    print(f"\nFound {len(failures)} failures:\n")
    
    output_lines = []
    output_lines.append(f"Report: {latest_report}")
    output_lines.append(f"Total Failures: {len(failures)}")
    output_lines.append("-" * 80)
    
    for i, fail in enumerate(failures, 1):
        subject = fail.get('meta', {}).get('subject', 'No Subject')
        error = fail.get('error', 'Unknown Error')
        raw_path = fail.get('raw_eml_path', 'N/A')
        
        msg = f"[{i}] {subject}\n    Error: {error}\n    Raw: {raw_path}\n"
        print(msg)
        output_lines.append(msg)
        
    with open("data/failures.txt", "w", encoding="utf-8") as f:
        f.write("\n".join(output_lines))
        
    print(f"\nFull failure list saved to: data/failures.txt")

if __name__ == "__main__":
    main()