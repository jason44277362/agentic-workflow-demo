# agentic-workflow-demo

用 [GitHub Agentic Workflows](https://github.com/github/gh-aw)（`gh aw`）讓 AI 代理在 GitHub Actions 裡維護 repo。任務用 Markdown 白話描述，編譯後由 GitHub Actions 執行。

東海大學「自由開源軟體」課程期末專案。

## 功能

| 工作流程 | 觸發方式 | AI 做的事 | 允許的寫入動作 |
|---|---|---|---|
| [`repo-status`](.github/workflows/repo-status.md) | 每天一次、手動 | 整理 repo 近況，寫成報告 | 開一個 issue |
| [`issue-triage`](.github/workflows/issue-triage.md) | 有人開新 issue | 判斷是錯誤、功能建議或提問，並用繁體中文回覆 | 貼一個標籤、留一則言 |

`repo-status` 改自官方範例 [githubnext/agentics](https://github.com/githubnext/agentics)，`issue-triage` 是我們自己寫的。

## 運作方式

```mermaid
flowchart LR
    A[".md<br/>白話任務＋設定"] -->|gh aw compile| B[".lock.yml<br/>Actions 工作流程"]
    B --> C["activation<br/>檢查設定與金鑰"]
    C --> D["agent<br/>AI 分析，只能讀"]
    D --> E["detection<br/>檢查 AI 的產出"]
    E --> F["safe_outputs<br/>執行允許的寫入"]
    F --> G["conclusion<br/>確認任務完成"]
```

執行 AI 的階段只有讀取權限。AI 想寫入時只能提出申請，由後面的 `safe_outputs` 依設定執行，所以它無法直接修改程式碼。

人只需要維護 `.md`（約 60 行）。`.lock.yml`（約 2,200 行）由工具產生，不要手動修改。

## 使用的工具

| 項目 | 內容 |
|---|---|
| 工作流程工具 | `gh aw` v1.4.8（MIT 授權） |
| 執行環境 | GitHub Actions |
| 主要 AI | Gemini CLI，模型 `gemini-3.5-flash-lite`（免費方案） |
| `issue-triage` 的安全檢查 | Copilot CLI 接 `gemini-3.1-flash-lite` |
| 開發環境 | Windows WSL（Ubuntu） |

## 安裝與執行

需要 Linux、macOS 或 WSL，以及 [GitHub CLI](https://cli.github.com/)。

1. Fork 這個 repo，在 Actions 分頁啟用工作流程，再到 Settings 開啟 Issues。

2. 登入並安裝 `gh aw`：

   ```bash
   gh auth login --scopes repo,workflow
   gh extension install github/gh-aw
   ```

3. 下載你的 fork：

   ```bash
   gh repo clone <你的帳號>/agentic-workflow-demo
   cd agentic-workflow-demo
   gh repo set-default <你的帳號>/agentic-workflow-demo
   ```

4. 在 [Google AI Studio](https://aistudio.google.com) 建立 API 金鑰，存成 repo secret：

   ```bash
   gh secret set GEMINI_API_KEY
   ```

   金鑰只放在 secret，不要寫進檔案或 commit。

5. 執行 repo 狀態報告：

   ```bash
   gh aw run repo-status
   ```

6. 測試 issue 分類，開一個 issue 即可：

   ```bash
   gh issue create --title "登入按鈕按了沒反應" --body "按下登入按鈕後畫面沒有變化。"
   ```

`issue-triage` 只處理有 repo 寫入權限的人開的 issue。

### 修改工作流程

編輯 `.md` 後重新編譯，兩個檔案要一起 commit：

```bash
gh aw compile issue-triage
git add .github/workflows
git commit -m "說明這次的修改"
git push
```

如果新增了 secret，編譯時會要求確認。檢查過用途後，再加上 `--approve`。

### 停用每日報告

```bash
gh aw disable repo-status
```

## 實作紀錄

2026-12-23，`repo-status` 執行到第五次才成功：

| 次數 | 設定 | 結果 | 原因與處理 |
|---|---|---|---|
| 1 | Copilot Free，預設設定 | 失敗，錯誤碼 78 | `no_route`，自動選模型時找不到可用的模型。加上 `model-routing: false` |
| 2 | 關閉自動選模型 | 失敗，錯誤碼 1 | 未深入追查，改換模型來源 |
| 3 | 東海大學 LLM API | 失敗，HTTP 403 | 本機連得到，但 GitHub 的雲端機器被 Cloudflare 要求真人驗證。改用 Gemini |
| 4 | Gemini | 失敗 | 報告寫好了，但送出用的 `safeoutputs` 指令被擋。把它加入 `bash` 允許清單 |
| 5 | Gemini＋放行 `safeoutputs` | **成功** | 產生 [issue #6](https://github.com/jason44277362/agentic-workflow-demo/issues/6) |

第 3 次的連線問題由 [`test-thu-api.yml`](.github/workflows/test-thu-api.yml) 確認。

`issue-triage` 的測試：

| Issue | 內容 | 結果 |
|---|---|---|
| [#7](https://github.com/jason44277362/agentic-workflow-demo/issues/7) | 登入按鈕沒反應 | 正確判斷為 `bug` 並留言，但標籤被系統取消。當時安全檢查無法完成，之後改用 Gemini 執行檢查 |

## 已知限制

- **速度慢**：Gemini 免費方案有流量限制。#7 整個流程約 12 分鐘，其中約 5 分鐘在等待額度。
- **綠勾不代表結果正確**：#7 的執行顯示成功，標籤卻沒有貼上，仍要檢查實際產出。
- **`repo-status` 的安全檢查尚未修好**：檢查失敗時報告仍會送出，但上方會顯示警告。
- **AI 可能寫錯**：issue #6 的報告寫有 7 筆 commit，卻只列出 6 筆。
- **Gemini 引擎已被 `gh aw` 標為棄用**：目前仍可使用，日後可能要更換。

## 專案結構

```text
.github/workflows/
├── repo-status.md           # 狀態報告：任務與設定
├── repo-status.lock.yml     # 編譯產生
├── issue-triage.md          # issue 分類：任務與設定
├── issue-triage.lock.yml    # 編譯產生
└── test-thu-api.yml         # 測試 GitHub 能否連到東海 LLM API
```

## 參考資料

- [iThome：GitHub Actions 引入 AI 代理工作流程](https://www.ithome.com.tw/news/173970)
- [GitHub Agentic Workflows 文件](https://github.github.io/gh-aw/)
- [GitHub Blog：Automate repository tasks with GitHub Agentic Workflows](https://github.blog/ai-and-ml/automate-repository-tasks-with-github-agentic-workflows/)
