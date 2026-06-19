import sqlite3
import pandas as pd

db_path = "tgstat_news.db"
excel_path = "tgstat_news.xlsx"

conn = sqlite3.connect(db_path)
df = pd.read_sql_query("SELECT * FROM channels", conn)
conn.close()

df.to_excel(excel_path, index=False)
print(f"✅ Done! {len(df)} rows saved to {excel_path}")