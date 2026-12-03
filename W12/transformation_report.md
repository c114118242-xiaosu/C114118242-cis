## 轉換摘要 － 對應評分：reproducibility
（數字都從你的清洗程式來：讓程式把處理前後的列數、排除的筆數印出來，再照抄到這裡。）
- 處理前總列數：219　處理後總列數：190
- 被排除／隔離的列數：29　原因：{'duplicate_id_keep_first': 17, 'blank_id': 12}
- 做了哪些轉換（逐步寫，至少三個步驟或三個欄位各自的處理）：
  1. 主鍵去重與隔離（`ID`）：去除前後空白後，排除空白 ID，並針對重複 ID 保留第一筆紀錄，將其餘重複列隔離至 `quarantine_credit_applicants.csv`。
  2. 數值與類別異常值設為 NULL（`AGE`、`MARITAL_STATUS`、`PAY_0`、`BILL_AMT1`）：將不合理年齡（`<= 0` 或 `> 120`）、無效婚姻狀態（非 `1/2/3`）設為 NULL 並保留整列申請人資料；保留 `PAY_0` 合法狀態與 `late` 標記避免低估違約風險；移除 `BILL_AMT1` 千分位逗號並轉為數值，無法解析者設為 NULL。
  3. 時間格式標準化與資料洩漏防護（`signup_at`、`default`、`LEAK_FUTURE_DEFAULT`）：將 `signup_at` 統一轉換為 ISO-8601 UTC 格式（無效時間設為 NULL）；驗證目標變數 `default` 僅含 `0` 或 `1` 且不改動；直接移除未來資訊洩漏欄位 `LEAK_FUTURE_DEFAULT`。
- missing_rate：16.32%（門檻 < 20%；計算方式與範圍：業務特徵欄位中 NULL 儲存格佔總儲存格之比例，或依 QA 工程師確認之特定欄位缺值率）
  （算法與範圍問 QA 工程師；實際的數字看繳交後系統量到的結果。）
- random seed：42（固定值，確保重跑結果一致）
  （示範，已填好：清洗程式範本裡的 RANDOM_SEED 就是 42。你改了程式裡的值，這裡要跟著改。）
