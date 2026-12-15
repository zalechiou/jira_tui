> # See https://jira-key.vercel.app/ 

# Jira TUI

使用 [Textual](https://textual.textualize.io/) 框架打造的終端機 Jira 儀表板，支援 Issue 瀏覽、編輯與 Epic 管理。

## 功能

- **樹狀瀏覽** — Issue 依 Project / Epic / Sprint 階層分組
- **Epic 一覽** — 每張卡片直接顯示所屬 Epic 與 Epic 的 due date
- **即時編輯** — 在 TUI 中直接修改日期（月曆對話框）、Story Points、時間預估、狀態
- **JQL 查詢** — 自訂 JQL 搜尋，分頁載入結果
- **Epic 快速設定** — 列出卡片，單張或批次設定/清除 Epic
- **Assignee 切換** — 快速檢視不同成員的 Issues

## 安裝

需要 Python 3.12+ 與 [uv](https://docs.astral.sh/uv/)。

```bash
git clone <repo-url> && cd jira_tui
cp .env.example .env
# 編輯 .env 填入你的 Jira 設定
uv sync
```

## 設定

在 `.env` 中填入：

```
JIRA_HOST=https://your-domain.atlassian.net
JIRA_USER=your-email@example.com
JIRA_TOKEN=your-api-token
```

API Token 可在 [Atlassian 帳號安全設定](https://id.atlassian.com/manage-profile/security/api-tokens) 建立。

## 執行

```bash
uv run -m jira_tui
```

## 快捷鍵

畫面底部只列出最常用的幾個鍵；在任何分頁按 `?` 可叫出完整的快捷鍵說明（目前分頁的說明會排在最前面）。

### 全域

| 鍵 | 功能 |
|---|---|
| `?` | 快捷鍵說明 |
| `r` | 重新整理 |
| `q` | 離開 |

### Issues 分頁

每張卡片的列尾會顯示所屬 `Epic` 的 key 與 `Epic Due`；Epic 沒有 due date，或 due date 已過而 Epic 尚未完成時以紅色標示。按 `G` 可開啟 Epic 選單查看各 Epic 的標題，並改掛或清除。

**瀏覽**

| 鍵 | 功能 |
|---|---|
| `space` | 展開/收合節點 |
| `c` | 展開/收合同層節點 |
| `C` | 展開/收合全部 |
| `-` / `=` | 縮小/放大 Summary 欄寬 |

**欄位顯示切換**

| 鍵 | 功能 |
|---|---|
| `s` | Status |
| `p` | Story Points |
| `e` | A/TOEst（原始預估工時） |
| `w` | A/Spent（已花費工時） |
| `d` | Start / Due |
| `g` | Epic / Epic Due |

**編輯**

| 鍵 | 功能 |
|---|---|
| `S` | 用月曆對話框設定 Start Date |
| `D` | 用月曆對話框設定 Due Date |
| `Ctrl+S` | 連續設定日期：Start → Due → 同層下一張卡 |
| `P` | 編輯 Story Points |
| `E` | 編輯 Time Estimate |
| `T` | 變更 Status |
| `W` | 填寫 Spent Time（花費時間、日期、說明），新增一筆 worklog |
| `G` | 開啟 Epic 選單（顯示 Epic key 與標題），設定或清除 Epic |
| `m` | 移動/重新排序 Issue |
| `l` | 替 Sub-task 新增 worklog |

`W` 的花費時間格式為 `Xd Xh Xm`（`1d` = 8h，可用小數如 `1.5h`，純數字視為小時）。日期是今天時，worklog 的開始時間為「現在往前推花費時間」；填過去的日期則從當天 09:00 起算。填寫後 A/Spent 會就地更新（含往上各層 parent），不會重新載入整棵樹。

**月曆對話框**

| 鍵 | 功能 |
|---|---|
| `←` `→` / `↑` `↓` | 游標移動一天 / 一週 |
| `[` `]` | 上個月 / 下個月 |
| `{` `}` | 前一年 / 後一年 |
| `t` | 跳回今天 |
| `Enter` | 確認 |
| `x` | 清除日期 |
| `Esc` | 取消 |

青色區段是套用游標後的 Start–Due 期間，藍底是今天。對 Epic 那一列按 `S` / `D` 編輯的是 Epic 自己的日期。

### Epic 分頁

依 JQL 列出可掛 Epic 的卡（Epic 本身與 Sub-task 會被濾掉），第一次切到分頁時才載入。

| 鍵 | 功能 |
|---|---|
| `e` / `Enter` | 設定 Epic（有標記時套用到所有已標記的卡） |
| `S` / `D` | 編輯游標所在卡片的 Epic 的 Start / Due Date（`YYYY-MM-DD`，留空清除） |
| `space` | 標記/取消標記並移到下一列 |
| `a` | 全選/取消全選 |
| `n` | 只顯示沒有 Epic 的卡 |
| `/` | 編輯 JQL（Enter 搜尋、Esc 離開輸入框） |

`Epic Status` 欄顯示該卡 Epic 的狀態；`Epic Start` / `Epic Due` 欄顯示 Epic 的日期：未設定與已過期的 Due 會以紅色標示；Start 不能晚於 Due。

Epic 選擇視窗可輸入 key 或 summary 過濾，`↑` `↓` 選擇、`Enter` 確認；候選為卡片所屬專案中未完成的 Epic。

## 技術

- [Textual](https://textual.textualize.io/) — TUI 框架
- [httpx](https://www.python-httpx.org/) — HTTP 客戶端
- [pydantic-settings](https://docs.pydantic.dev/latest/concepts/pydantic_settings/) — 環境變數設定管理
