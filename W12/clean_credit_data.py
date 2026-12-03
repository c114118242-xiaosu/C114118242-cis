from pathlib import Path
import hashlib
import json
import pandas as pd

# 來源與輸出設定（已自動修改為您環境中實際存在的 credit-dirty.csv）
SOURCE = Path("credit-dirty.csv")
OUTPUT = Path("output")
RANDOM_SEED = 42  # 固定隨機種子，確保重跑結果完全一致（對應 transformation_report.md）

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

# 關鍵欄位清單（任一欄缺值即計入 missing_rate）
KEY_MISSING_COLS = ["ID", "PAY_0", "default"]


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

    # 步驟 1：ID 唯一性與完整性檢查（空白排除、重複 ID 保留第一筆並隔離其餘重複列）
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

    # 步驟 2：default 目標欄位驗證（須為 0 或 1，不可任意補值或改動）
    clean["default"] = clean["default"].str.strip()
    if not clean["default"].isin(["0", "1"]).all():
        bad_vals = clean.loc[~clean["default"].isin(["0", "1"]), "default"].unique().tolist()
        raise ValueError(f"default 欄位包含非 0/1 異常值：{bad_vals}；請先確認業務定義。")
    clean["default"] = clean["default"].astype("Int64")

    # 步驟 3：AGE 清洗（轉為整數，不合理年齡 <=0 或 >120 或無法解析設為 NULL）
    age_num = pd.to_numeric(clean["AGE"].str.strip(), errors="coerce")
    invalid_age = age_num.isna() | (age_num <= 0) | (age_num > 120)
    clean["AGE"] = age_num.where(~invalid_age, pd.NA).round().astype("Int64")

    # 步驟 4：MARITAL_STATUS 清洗（無效或異常類別設為 NULL，並保留整列申請人紀錄）
    ms_stripped = clean["MARITAL_STATUS"].str.strip()
    valid_ms = {"1", "2", "3"}
    clean["MARITAL_STATUS"] = ms_stripped.where(ms_stripped.isin(valid_ms), pd.NA)
    clean["MARITAL_STATUS"] = pd.to_numeric(clean["MARITAL_STATUS"], errors="coerce").astype("Int64")

    # 步驟 5：PAY_0 清洗（保留合法數值與 'late' 狀態避免低估風險；非預期異常字串設為 NULL）
    pay0_stripped = clean["PAY_0"].str.strip()
    pay0_num = pd.to_numeric(pay0_stripped, errors="coerce")
    is_valid_pay0 = pay0_num.notna() | pay0_stripped.str.lower().eq("late")
    clean["PAY_0"] = pay0_stripped.where(is_valid_pay0, pd.NA)

    # 步驟 6：BILL_AMT1 清洗（移除千分位逗號與空白後轉為數值，無法解析設為 NULL）
    bill_cleaned = clean["BILL_AMT1"].str.strip().str.replace(",", "", regex=False)
    clean["BILL_AMT1"] = pd.to_numeric(bill_cleaned, errors="coerce")

    # 步驟 7：signup_at 時間格式標準化（統一轉為 ISO-8601 UTC 格式，無效或缺失設為 NULL）
    clean["signup_at"] = clean["signup_at"].apply(parse_to_iso_utc).astype("string")

    # 步驟 8：移除未來資訊洩漏欄位 LEAK_FUTURE_DEFAULT
    clean = clean.drop(columns=["LEAK_FUTURE_DEFAULT"])

    # 總筆數守恆驗證
    assert before == len(clean) + len(quarantine), "資料筆數加總不一致！"

    # 計算處理後資料集的 missing_rate（ID、PAY_0、default 任一欄缺值的列數 ÷ 總列數）
    total_rows_out = len(clean)
    key_missing_rows = int(clean[KEY_MISSING_COLS].isna().any(axis=1).sum())
    missing_rate = (key_missing_rows / total_rows_out) if total_rows_out > 0 else 0.0
    missing_rate_pct = missing_rate * 100
    per_key_col_missing = (clean[KEY_MISSING_COLS].isna().mean() * 100).round(2).to_dict()

    # 輸出清洗結果、隔離資料與稽核摘要
    clean.to_csv(OUTPUT / "clean_credit_applicants.csv", index=False)
    quarantine.to_csv(OUTPUT / "quarantine_credit_applicants.csv", index=False)

    quarantine_reasons = quarantine["reason"].value_counts().to_dict()
    feature_cols = [c for c in clean.columns if c != "source_row"]

    summary = {
        "random_seed": RANDOM_SEED,
        "source_file": str(SOURCE),
        "source_sha256": sha256(SOURCE),
        "rows_in": before,
        "rows_out": total_rows_out,
        "quarantined": len(quarantine),
        "quarantine_reasons": quarantine_reasons,
        "dropped_leakage_columns": ["LEAK_FUTURE_DEFAULT"],
        "missing_rate_definition": "ID、PAY_0、default 任一欄缺值的列數 ÷ 總列數",
        "key_missing_rows": key_missing_rows,
        "missing_rate": round(missing_rate, 4),
        "missing_rate_pct": round(missing_rate_pct, 2),
        "per_key_column_missing_pct": per_key_col_missing,
        "null_counts_in_clean": clean[feature_cols].isna().sum().to_dict(),
    }
    (OUTPUT / "transformation_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    # 印出可直接對照填入 transformation_report.md 的摘要資訊
    print("=" * 60)
    print("【transformation_report.md 對照輸出】")
    print(f"處理前總列數： {before}")
    print(f"處理後總列數： {total_rows_out}")
    print(f"被排除／隔離的列數： {len(quarantine)}（原因：{quarantine_reasons}）")
    print(
        f"missing_rate（ID、PAY_0、default 任一欄缺值的列數 ÷ 總列數）： "
        f"{missing_rate_pct:.2f}% ({key_missing_rows} / {total_rows_out})"
    )
    for col in KEY_MISSING_COLS:
        col_pct = float(clean[col].isna().mean() * 100) if total_rows_out > 0 else 0.0
        print(f"  {col} 空值比例： {col_pct:.2f}%")
    print(f"random seed： {RANDOM_SEED}")
    print("=" * 60)


if __name__ == "__main__":
    main()
