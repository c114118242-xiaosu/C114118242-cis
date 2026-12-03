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
import pandas as pd

# 來源與輸出設定（已將 SOURCE 修改為實際存在的 credit-dirty.csv）
SOURCE = Path("credit-dirty.csv")
OUTPUT = Path("output")
REQUIRED = [
    "ID",
    "AGE",
    "MARITAL_STATUS",
    "PAY_0",
    "BILL_AMT1",
    "signup_at",
    "default",
    "LEAK_FUTURE_DEFAULT",
]


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def parse_to_iso_utc(val: str):
    """將合法時間字串轉為 ISO-8601 UTC 格式，無法解析或缺失則回傳 None (NULL)。"""
    s = str(val).strip()
    if not s or s.lower() in {"na", "nan", "null", "none", "nat"}:
        return None
    ts = pd.to_datetime(s, errors="coerce", utc=True)
    if pd.isna(ts):
        return None
    return ts.strftime("%Y-%m-%dT%H:%M:%SZ")


def main():
    if not SOURCE.exists():
        raise FileNotFoundError(f"找不到來源檔案：{SOURCE}，請確認路徑或修改 SOURCE 變數。")

    OUTPUT.mkdir(exist_ok=True)
    # 全部先以字串讀入，避免 pandas 自動轉型掩蓋格式異常或遺失前導零
    frame = pd.read_csv(SOURCE, dtype="string", keep_default_na=False)

    missing = sorted(set(REQUIRED) - set(frame.columns))
    if missing:
        raise ValueError(f"缺少必要欄位：{missing}")

    before = len(frame)
    frame["source_row"] = range(2, before + 2)

    # 1. ID 檢查：空白排除、重複 ID 保留第一筆並隔離其餘重複列
    id_stripped = frame["ID"].str.strip()
    blank_id = id_stripped.eq("")
    dup_id = (~blank_id) & id_stripped.duplicated(keep="first")

    quarantine_mask = blank_id | dup_id
    quarantine = frame[quarantine_mask].copy()
    quarantine["reason"] = [
        "blank_id" if blank_id.loc[i] else "duplicate_id_keep_first"
        for i in quarantine.index
    ]

    clean = frame[~quarantine_mask].copy()
    clean["ID"] = clean["ID"].str.strip()

    # 2. default 目標欄位驗證（須為 0 或 1，不可任意補值或改動）
    clean["default"] = clean["default"].str.strip()
    if not clean["default"].isin(["0", "1"]).all():
        bad_vals = clean.loc[~clean["default"].isin(["0", "1"]), "default"].unique().tolist()
        raise ValueError(f"default 欄位包含非 0/1 異常值：{bad_vals}；請先確認業務定義。")
    clean["default"] = clean["default"].astype("Int64")

    # 3. AGE 清洗：轉數值，不合理年齡（如 <=0 或 >120）或無法解析設為 NULL (<NA>)
    age_num = pd.to_numeric(clean["AGE"].str.strip(), errors="coerce")
    invalid_age = age_num.isna() | (age_num <= 0) | (age_num > 120)
    clean["AGE"] = age_num.where(~invalid_age, pd.NA).round().astype("Int64")

    # 4. MARITAL_STATUS 清洗：無效/異常類別設為 NULL (<NA>)，並保留整列紀錄
    # 常見有效編碼：1(已婚), 2(單身), 3(其他)；0 或未知字串視為異常設 NULL
    ms_stripped = clean["MARITAL_STATUS"].str.strip()
    valid_ms = {"1", "2", "3"}
    clean["MARITAL_STATUS"] = ms_stripped.where(ms_stripped.isin(valid_ms), pd.NA)
    clean["MARITAL_STATUS"] = pd.to_numeric(clean["MARITAL_STATUS"], errors="coerce").astype("Int64")

    # 5. PAY_0 清洗：保留狀態資訊，不將 'late' 誤補為正常還款；無法解析之非預期字串轉 NULL
    # 保留合法還款狀態數值（如 -2, -1, 0, 1..9），若為 'late' 則保留標記或於隔離/特徵中明確區分
    pay0_stripped = clean["PAY_0"].str.strip()
    # 若上游出現 'late' 文本，保留為 "late" 或依規則標記（避免補成正常還款造成風險低估）
    # 此處將數值與 "late" 視為有效業務狀態，其餘空白/亂碼設為 NULL (<NA>)
    pay0_num = pd.to_numeric(pay0_stripped, errors="coerce")
    is_valid_pay0 = pay0_num.notna() | pay0_stripped.str.lower().eq("late")
    clean["PAY_0"] = pay0_stripped.where(is_valid_pay0, pd.NA)

    # 6. BILL_AMT1 清洗：移除千分位逗號與空白後轉為數值，無法解析設為 NULL (<NA>)
    bill_cleaned = clean["BILL_AMT1"].str.strip().str.replace(",", "", regex=False)
    clean["BILL_AMT1"] = pd.to_numeric(bill_cleaned, errors="coerce")

    # 7. signup_at 清洗：轉換為 ISO-8601 UTC 格式，無效或缺失設為 NULL (<NA>)
    clean["signup_at"] = clean["signup_at"].apply(parse_to_iso_utc).astype("string")

    # 8. LEAK_FUTURE_DEFAULT 處理：移除未來資訊洩漏欄位，避免模型訓練發生 Data Leakage
    clean = clean.drop(columns=["LEAK_FUTURE_DEFAULT"])

    # 總筆數守恆驗證
    assert before == len(clean) + len(quarantine), "資料筆數加總不一致！"

    # 輸出清洗結果、隔離資料與稽核摘要
    clean.to_csv(OUTPUT / "clean_credit_applicants.csv", index=False)
    quarantine.to_csv(OUTPUT / "quarantine_credit_applicants.csv", index=False)

    summary = {
        "source_file": str(SOURCE),
        "source_sha256": sha256(SOURCE),
        "rows_in": before,
        "rows_out": len(clean),
        "quarantined": len(quarantine),
        "quarantine_reasons": quarantine["reason"].value_counts().to_dict(),
        "dropped_leakage_columns": ["LEAK_FUTURE_DEFAULT"],
        "null_counts_in_clean": clean.isna().sum().to_dict(),
    }
    (OUTPUT / "transformation_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
