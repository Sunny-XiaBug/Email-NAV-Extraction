import pandas as pd
import os

file_path = "data/attachments/SGH866_资产净值公告_致衍梧桐树2号私募证券投资基金_[2026-01-23]_1769395071.xls"

if not os.path.exists(file_path):
    print(f"File not found: {file_path}")
    exit(1)

print(f"Reading {file_path}...")

try:
    # Try reading with default engine (xlrd for xls usually)
    df = pd.read_excel(file_path)
    print("Successfully read file.")
    print("Columns:", df.columns.tolist())
    print("First 20 rows:")
    print(df.head(20))
    
    # Check if there are multiple sheets
    xl = pd.ExcelFile(file_path)
    print("Sheet names:", xl.sheet_names)
    
except Exception as e:
    print(f"Error reading excel: {e}")
