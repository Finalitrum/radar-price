# 標錯價雷達

每小時掃描酷澎、PChome 24h、momo的商品價格，累積價格歷史，標出疑似標錯價、歷史新低、大降價。網頁放在GitHub Pages，排程用GitHub Actions，全部免費。

## 檔案結構

```
.github/workflows/scan.yml   每小時排程：抓價格 → 存回repo → 部署網頁
scraper/config.json          關鍵字、分類、每平台上限、標籤門檻(要改都改這裡)
scraper/scrape.py            爬蟲主程式
scraper/labels.py            價格歷史與標籤判斷
scraper/requirements.txt     Python套件
data/history.json            價格歷史(自動更新，一行一件商品)
docs/                        網頁(index.html、style.css、app.js)
docs/data/latest.json        網頁讀的最新資料(自動更新)
```

## 部署步驟

1. **建立repo**：登入GitHub → 右上角「+」→ New repository → 名稱自訂(例如 `price-radar`)→ 選 **Public** → Create repository。
   - 免費帳號只有Public repo能用GitHub Pages；Public repo的Actions分鐘數也不收費。
2. **上傳檔案**：在新repo頁面點「uploading an existing file」，把這個資料夾**裡面的全部內容**拖進去(包含 `.github` 資料夾)→ Commit changes。
   - 上傳後確認repo裡看得到 `.github/workflows/scan.yml`；沒有的話，點 Add file → Create new file，檔名輸入 `.github/workflows/scan.yml`，貼上檔案內容。
3. **開Actions寫入權限**：Settings → Actions → General → 最下面 Workflow permissions → 選 **Read and write permissions** → Save。
4. **開Pages**：Settings → Pages → Build and deployment 的 Source 選 **GitHub Actions**。
5. **第一次手動執行**：上方 Actions 分頁 →(若出現提示，按「I understand my workflows, go ahead and enable them」)→ 左側「掃描價格並更新網頁」→ Run workflow。
6. 大約5－10分鐘跑完後，網址是 `https://你的帳號.github.io/repo名稱/`(也會顯示在 Settings → Pages)。之後每小時第7分(UTC)自動執行。

## 改掃描的商品

編輯 `scraper/config.json` 的 `categories`：左邊是網頁上的分類名稱，右邊是搜尋關鍵字。存檔後會自動重跑一次。

- `max_items_per_platform`：每平台每次最多幾件(預設300)。
- `per_keyword`：每個關鍵字每平台取幾件(預設13，23個關鍵字×13≈300件)。
- `exclude_title_patterns`：標題含這些字就排除(預設：會員價、領券價、券後價、WOW、折價券價)。

## 標籤怎麼判斷

| 標籤 | 條件 | 剛開始多久後才會出現 |
|---|---|---|
| 疑似標錯價 | 相鄰兩次掃描(間隔90分鐘內)價格掉到一半以下，且現在仍是低價；標籤保留6小時 | 第2次掃描起 |
| 歷史新低 | 低於近30天的最低價 | 該商品追蹤滿3天 |
| 大降價 | 比近7天常見價(出現時間最久的價格)低40%以上 | 該商品追蹤滿24小時 |

- 「原價/常見價」欄：滿24小時顯示常見價；之前PChome顯示平台標的原價，momo和酷澎顯示暫無資料。
- 降幅＝(常見價或原價－現價)÷常見價或原價；疑似標錯價則取跟前一次價格比的降幅。
- 價格一律是列表上的一般價。PChome的領券資訊是另外的欄位，不會混進價格；momo列表標「下單再折」的，用的是折扣前的價格。

## 資料來源

- PChome：官方網站的公開搜尋API。
- momo：搜尋結果頁(用無頭瀏覽器讀取)。
- 酷澎：酷澎擋爬蟲(2026/12/13實測回應403)，改用FindPrice比價網的公開資料，只取標示「Coupang 酷澎」的商品；價格區間、多選項商品、分期每期價都排除。購買按鈕經FindPrice轉址到酷澎。網頁頁尾會標明來源。
- 抓不到的平台不會補資料，網頁會顯示暫無資料。

## 抓不到資料時

- Actions 分頁點進失敗的那次執行，看「抓價格」步驟的紀錄，每個關鍵字抓到幾件都會列出來。
- 若某平台一件都沒抓到，執行頁面下方會有 `debug-pages` 檔案(當時的網頁原始碼)，保留3天，可以拿來調整 `scrape.py` 裡的解析規則。
- 網站改版就可能要調整解析規則，這類爬蟲需要偶爾維護。

## 注意事項

- **服務條款**：自動抓取可能違反各平台的服務條款。程式已設低頻(每小時一次、每次請求間隔2.5－5秒、每平台最多300件)，是否使用由你自行判斷。
- **排程會延遲**：GitHub在高負載時會延後排程，實際更新可能晚幾分鐘到十幾分鐘，倒數歸零後稍等即可。
- **60天規則**：Public repo連續60天沒有活動，GitHub會自動停用排程；停用後到Actions分頁重新啟用即可。
- 收藏和隱藏存在你的瀏覽器(localStorage)，換瀏覽器或清除網站資料會不見。
