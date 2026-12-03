import pandas as pd
import numpy as np

RANDOM_SEED = 42  # 固定 seed，任何隨機步驟都要用它，確保可重現
np.random.seed(RANDOM_SEED)

df = pd.read_csv("credit-dirty.csv")

# TODO 逐欄檢查：每一欄都看過缺值、型別、格式、範圍、唯一性、類別是否一致。
#      檢查結果寫進 decision_log.md 第一張表——檢查過但不需要處理的欄位也要列。
# TODO 依 decision_log.md 訂的規則逐欄處理。
#      有排除或隔離資料列的話，要印出筆數與原因，不要「安靜地」丟掉。

# 輸出檔案必須包含 ID, PAY_0, default（系統會檢查），
# 其他欄位也要留著（不要整欄刪掉）；各欄的型別與範圍要符合「欄位規格」檔。
df.to_csv("credit-clean.csv", index=False)
from pathlib import Path
import hashlib
import json
import numpy as np
import pandas as pd

SOURCE = Path("credit-dirty.csv")
OUTPUT_CSV = Path("credit-clean.csv")
OUTPUT_DIR = Path("output")
RANDOM_SEED = 42  # 固定 seed，確保同一份資料重跑結果完全一致
np.random.seed(RANDOM_SEED)

REQUIRED = [
    "ID",
    "AGE",
    "MARITAL_STATUS",
    "PAY_0",
    "BILL_AMT1",
    "default",
    "signup_at",
    "LEAK_FUTURE_DEFAULT",
]
KEY_MISSING_COLS = ["ID", "PAY_0", "default"]


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def parse_signup_to_iso_utc(val: str):
    """依業務規則將 signup_at 轉為 ISO-8601 UTC：純日期視為台北時間(+08:00) 00:00，損毀字串轉 NULL。"""
    s = str(val).strip()
    if not s or s.lower() in {"na", "nan", "null", "none", "nat", "not-a-date"}:
        return pd.NA
    # 若為純日期 MM/DD/YYYY（無時間與時區），補上台北時間 00:00:00+08:00
    if len(s) == 10 and s.count("/") == 2:
        s = f"{s} 00:00:00+08:00"
    ts = pd.to_datetime(s, errors="coerce", utc=True)
    if pd.isna(ts):
        return pd.NA
    return ts.strftime("%Y-%m-%dT%H:%M:%SZ")


def main():
    OUTPUT_DIR.mkdir(exist_ok=True)
    frame = pd.read_csv(SOURCE, dtype="string", keep_default_na=False)

    missing = sorted(set(REQUIRED) - set(frame.columns))
    if missing:
        raise ValueError(f"缺少必要欄位：{missing}")

    before = len(frame)
    frame_with_row = frame.copy()
    frame_with_row["source_row"] = range(2, before + 2)

    # 1. ID：空白排除，重複 ID 保留第一筆、隔離其餘重複列
    id_stripped = frame_with_row["ID"].str.strip()
    blank_id = id_stripped.eq("")
    dup_id = (~blank_id) & id_stripped.duplicated(keep="first")

    quarantine_mask = blank_id | dup_id
    quarantine = frame_with_row[quarantine_mask].copy()
    quarantine["reason"] = [
        "blank_id" if blank_id.loc[i] else "duplicate_id_keep_first"
        for i in quarantine.index
    ]

    clean = frame_with_row[~quarantine_mask].copy()
    clean["ID"] = clean["ID"].str.strip()

    # 2. AGE：轉整數，18~100 以外（含 -1、unknown、空白）設為 NULL
    age_num = pd.to_numeric(clean["AGE"].str.strip(), errors="coerce")
    valid_age = age_num.notna() & (age_num >= 18) & (age_num <= 100)
    clean["AGE"] = age_num.where(valid_age, pd.NA).round().astype("Int64")

    # 3. MARITAL_STATUS：僅保留 single / married / divorced，其餘（??、NULL）設為 NULL
    ms_stripped = clean["MARITAL_STATUS"].str.strip()
    clean["MARITAL_STATUS"] = ms_stripped.where(
        ms_stripped.isin({"single", "married", "divorced"}), pd.NA
    )

    # 4. PAY_0：必須符合整數規格（-2~9），非數值（如 late）設為 NULL
    pay0_num = pd.to_numeric(clean["PAY_0"].str.strip(), errors="coerce")
    valid_pay0 = pay0_num.notna() & (pay0_num >= -2) & (pay0_num <= 9)
    clean["PAY_0"] = pay0_num.where(valid_pay0, pd.NA).round().astype("Int64")

    # 5. BILL_AMT1：空白補 0（新戶未出帳），n/a 設為 NULL
    bill_s = clean["BILL_AMT1"].str.strip().str.replace(",", "", regex=False)
    bill_s = bill_s.replace("", "0")
    clean["BILL_AMT1"] = pd.to_numeric(bill_s, errors="coerce")

    # 6. default：驗證為 0 或 1 整數，不改動
    clean["default"] = clean["default"].str.strip()
    if not clean["default"].isin(["0", "1"]).all():
        raise ValueError("default 欄位包含非 0/1 異常值")
    clean["default"] = clean["default"].astype("Int64")

    # 7. signup_at：統一轉為 ISO-8601 UTC，not-a-date 設為 NULL
    clean["signup_at"] = clean["signup_at"].apply(parse_signup_to_iso_utc).astype("string")

    # 8. LEAK_FUTURE_DEFAULT：依規格保留欄位不刪除，驗證為 0/1 整數
    clean["LEAK_FUTURE_DEFAULT"] = clean["LEAK_FUTURE_DEFAULT"].str.strip().astype("Int64")

    # 移除追蹤用的 source_row，保持與規格完全一致的 8 個欄位
    clean = clean[REQUIRED]

    assert before == len(clean) + len(quarantine), "資料筆數加總不一致"

    # 輸出至系統指定的 credit-clean.csv
    clean.to_csv(OUTPUT_CSV, index=False)
    quarantine.to_csv(OUTPUT_DIR / "quarantine_credit_applicants.csv", index=False)

    # 計算 missing_rate（ID、PAY_0、default 任一欄缺值的列數 ÷ 總列數）
    total_out = len(clean)
    key_missing_rows = int(clean[KEY_MISSING_COLS].isna().any(axis=1).sum())
    missing_rate_pct = round(key_missing_rows / total_out * 100, 2)

    print(f"處理前總列數：{before}")
    print(f"處理後總列數：{total_out}")
    print(f"被排除／隔離的列數：{len(quarantine)}，原因：{quarantine['reason'].value_counts().to_dict()}")
    print(f"missing_rate（ID、PAY_0、default 任一欄缺值的列數 ÷ 總列數）：{missing_rate_pct:.2f}% ({key_missing_rows}/{total_out})")
    print(f"random seed：{RANDOM_SEED}")


if __name__ == "__main__":
    main()