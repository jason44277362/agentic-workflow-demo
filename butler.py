"""GitHub 管家：浮在畫面上的小視窗，監看 AI 工作流程並核對結果。

需要 Python 3 和已登入的 GitHub CLI（gh）。
在 Windows 執行時，如果 Windows 沒有 gh，會改用 WSL 裡的 gh。
這個程式不儲存任何金鑰。
"""
import functools
import json
import queue
import shutil
import subprocess
import sys
import threading
import tkinter as tk
import webbrowser
from datetime import datetime, timezone

REPO = "jason44277362/agentic-workflow-demo"
SUMMARY_FILE = "change-summary.lock.yml"
REPORTS = {"版本更新報告": "[更新報告]", "Repo Status": "[repo-status]"}  # 工作流程名稱：報告標題開頭
TRIAGE_LABELS = {"bug", "enhancement", "question"}
ROWS = 7

BG, CARD, INK, SOFT = "#14231C", "#1F3329", "#F1F4EC", "#B9C7BD"
OK, BAD, WAIT = "#8FD3AE", "#F2A277", "#F0D58A"
FONT = "Microsoft JhengHei UI" if sys.platform == "win32" else "Noto Sans CJK TC"


# ---------- 和 GitHub 溝通 ----------

NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


@functools.lru_cache(maxsize=1)
def gh_command():
    """找一個已登入的 gh：先用本機的，Windows 上再試 WSL 裡的。"""
    choices = [["gh"]] if shutil.which("gh") else []
    if sys.platform == "win32" and shutil.which("wsl"):
        choices.append(["wsl", "-e", "gh"])
    for command in choices:
        check = subprocess.run(command + ["auth", "status"], stdin=subprocess.DEVNULL,
                               capture_output=True, timeout=60, creationflags=NO_WINDOW)
        if check.returncode == 0:
            return tuple(command)
    raise RuntimeError("找不到已登入的 gh，請先執行 gh auth login")


def gh(*args, body=None):
    done = subprocess.run(
        [*gh_command(), *args],
        input=None if body is None else json.dumps(body, ensure_ascii=True),
        stdin=subprocess.DEVNULL if body is None else None,
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=60, creationflags=NO_WINDOW)
    if done.returncode:
        lines = (done.stderr or done.stdout).strip().splitlines()
        raise RuntimeError(lines[-1] if lines else "gh 執行失敗")
    return done.stdout


def load_state():
    runs = json.loads(gh(
        "run", "list", "-R", REPO, "-L", "40", "--json",
        "databaseId,workflowName,status,conclusion,createdAt,updatedAt,event,url"))
    issues = json.loads(gh(
        "issue", "list", "-R", REPO, "--state", "all", "-L", "100", "--json",
        "number,title,labels,createdAt,url"))
    return runs, issues


# ---------- 判斷結果：綠勾不代表結果正確 ----------

def when(stamp):
    return datetime.fromisoformat(stamp.replace("Z", "+00:00"))


def find_issue(run, issues):
    """找出觸發這次執行的 issue：開立後兩分鐘內就會啟動，取時間最接近的。"""
    near = [i for i in issues if not i["title"].startswith("[")
            and 0 <= (when(run["createdAt"]) - when(i["createdAt"])).total_seconds() <= 120]
    return max(near, key=lambda i: i["createdAt"], default=None)


def judge(run, issues):
    """回傳（狀態, 說明, 要打開的網址）。狀態是 ok、bad 或 wait。"""
    if run["status"] != "completed":
        return "wait", "進行中", run["url"]
    if run["conclusion"] != "success":
        return "bad", "執行失敗", run["url"]

    if run["event"] == "issues":
        issue = find_issue(run, issues)
        if issue is None:
            return "bad", "跑完了，但找不到對應的 issue", run["url"]
        labels = TRIAGE_LABELS & {l["name"] for l in issue["labels"]}
        if labels:
            return "ok", f"#{issue['number']} 已貼上 {'、'.join(sorted(labels))}", issue["url"]
        return "bad", f"#{issue['number']} 跑完了，但沒有貼標籤", issue["url"]

    if run["workflowName"] in REPORTS:
        made = [i for i in issues if i["title"].startswith(REPORTS[run["workflowName"]])
                and run["createdAt"] <= i["createdAt"] <= run["updatedAt"]]
        if made:
            return "ok", f"報告在 #{made[0]['number']}", made[0]["url"]
        return "bad", "跑完了，但沒有產生報告", run["url"]

    return "ok", "流程跑完", run["url"]


def pick(runs):
    """每個 issue 的執行都列出；定時或手動的工作流程只留最新一次。"""
    kept, seen = [], set()
    for run in runs:
        if run["event"] != "issues":
            if run["workflowName"] in seen:
                continue
            seen.add(run["workflowName"])
        kept.append(run)
    return kept[:ROWS]


def ago(stamp):
    minutes = int((datetime.now(timezone.utc) - when(stamp)).total_seconds() // 60)
    if minutes < 1:
        return "剛剛"
    if minutes < 60:
        return f"{minutes} 分鐘前"
    if minutes < 1440:
        return f"{minutes // 60} 小時前"
    return f"{minutes // 1440} 天前"


def open_url(url):
    if sys.platform != "win32" and shutil.which("explorer.exe"):
        subprocess.Popen(["explorer.exe", url])
    else:
        webbrowser.open(url)


# ---------- 視窗 ----------

class Butler:
    def __init__(self, root):
        self.root, self.box = root, queue.Queue()
        self.loading, self.busy, self.small, self.timer = False, False, False, None
        root.title("GitHub 管家")
        root.configure(bg=BG)
        root.attributes("-topmost", True)
        root.resizable(False, False)

        top = tk.Frame(root, bg=BG)
        top.pack(fill="x", padx=14, pady=(12, 6))
        self.head = tk.Label(top, text="管家正在巡視…", bg=BG, fg=INK, font=(FONT, 14, "bold"), anchor="w")
        self.head.pack(side="left", fill="x", expand=True)
        self.fold = tk.Button(top, text="收合", command=self.toggle, **self.style(CARD, INK))
        self.fold.pack(side="right")

        self.main = tk.Frame(root, bg=BG)
        self.main.pack(fill="both", expand=True, padx=14)
        self.rows = []
        for _ in range(ROWS):
            card = tk.Frame(self.main, bg=CARD, cursor="hand2")
            card.pack(fill="x", pady=3)
            title = tk.Label(card, bg=CARD, fg=INK, font=(FONT, 10, "bold"), anchor="w", width=40)
            title.pack(fill="x", padx=10, pady=(6, 0))
            note = tk.Label(card, bg=CARD, fg=SOFT, font=(FONT, 10), anchor="w")
            note.pack(fill="x", padx=10, pady=(0, 6))
            self.rows.append((card, title, note))

        self.make = tk.Button(self.main, text="整理更新報告", command=self.ask_report, **self.style(OK, BG))
        self.make.pack(fill="x", pady=(8, 4))
        self.new = tk.Button(self.main, text="開一個 issue", command=self.issue_form, **self.style(CARD, INK))
        self.new.pack(fill="x")
        self.foot = tk.Label(self.main, bg=BG, fg=SOFT, font=(FONT, 9), anchor="w", justify="left", wraplength=350)
        self.foot.pack(fill="x", pady=(6, 10))

        root.update_idletasks()
        w, h = root.winfo_reqwidth(), root.winfo_reqheight()
        root.geometry(f"+{root.winfo_screenwidth() - w - 24}+{root.winfo_screenheight() - h - 90}")
        self.poll()
        self.refresh()

    @staticmethod
    def style(bg, fg):
        return dict(bg=bg, fg=fg, activebackground=bg, activeforeground=fg, disabledforeground="#7C8B82",
                    relief="flat", bd=0, highlightthickness=0, padx=10, pady=6, font=(FONT, 10, "bold"), cursor="hand2")

    def work(self, job, done):
        """在背景執行，避免視窗卡住；結果交回主執行緒處理。"""
        def go():
            try:
                self.box.put((done, job(), None))
            except Exception as error:
                self.box.put((done, None, str(error)))
        threading.Thread(target=go, daemon=True).start()

    def poll(self):
        while not self.box.empty():
            done, result, error = self.box.get()
            done(result, error)
        self.root.after(150, self.poll)

    def refresh(self):
        if self.timer:
            self.root.after_cancel(self.timer)
            self.timer = None
        if not self.loading:
            self.loading = True
            self.work(load_state, self.show)

    def show(self, state, error):
        self.loading = False
        active = False
        if error:
            self.head.config(text="連不上 GitHub", fg=BAD)
            self.foot.config(text=error)
        else:
            runs, issues = state
            seen = [(run, *judge(run, issues)) for run in pick(runs)]
            active = any(run["status"] != "completed" for run in runs)
            for i, (card, title, note) in enumerate(self.rows):
                if i >= len(seen):
                    title.config(text="")
                    note.config(text="")
                    continue
                run, kind, text, url = seen[i]
                issue = find_issue(run, issues) if run["event"] == "issues" else None
                name = issue["title"] if issue else run["workflowName"]
                mark, color = {"ok": ("✓", OK), "bad": ("✗", BAD), "wait": ("…", WAIT)}[kind]
                title.config(text=name if len(name) <= 24 else name[:23] + "…")
                note.config(text=f"{mark} {text}　{ago(run['createdAt'])}", fg=color)
                for part in (card, title, note):
                    part.bind("<Button-1>", lambda _e, u=url: open_url(u))
            if active:
                self.head.config(text="AI 正在工作", fg=WAIT)
            elif seen and seen[0][1] == "bad":
                self.head.config(text="最近一次需要你看一下", fg=BAD)
            else:
                self.head.config(text="一切正常", fg=OK)
            self.foot.config(text=f"更新於 {datetime.now():%H:%M:%S}，點項目可打開網頁")
        waiting = active or self.busy
        self.make.config(state="disabled" if waiting else "normal")
        self.new.config(state="disabled" if waiting else "normal")
        self.timer = self.root.after(10_000 if active else 30_000, self.refresh)

    def start(self, job, message):
        self.busy = True
        self.make.config(state="disabled")
        self.new.config(state="disabled")
        self.head.config(text=message, fg=WAIT)
        self.work(job, self.started)

    def started(self, _result, error):
        if error:
            self.busy = False
            self.make.config(state="normal")
            self.new.config(state="normal")
            self.head.config(text="沒有送出", fg=BAD)
            self.foot.config(text=error)
            return
        self.root.after(6000, self.after_start)

    def after_start(self):
        self.busy = False
        self.refresh()

    def ask_report(self):
        self.start(lambda: gh("workflow", "run", SUMMARY_FILE, "-R", REPO), "已請 AI 整理報告")

    def issue_form(self):
        win = tk.Toplevel(self.root, bg=BG)
        win.title("開一個 issue")
        win.attributes("-topmost", True)
        win.resizable(False, False)
        win.geometry(f"+{max(0, self.root.winfo_x() - 440)}+{self.root.winfo_y()}")
        entry = dict(bg=CARD, fg=INK, insertbackground=INK, relief="flat", highlightthickness=0, font=(FONT, 11))
        tk.Label(win, text="標題", bg=BG, fg=SOFT, font=(FONT, 10)).pack(anchor="w", padx=14, pady=(12, 2))
        title = tk.Entry(win, width=42, **entry)
        title.pack(padx=14, ipady=5)
        tk.Label(win, text="內容", bg=BG, fg=SOFT, font=(FONT, 10)).pack(anchor="w", padx=14, pady=(10, 2))
        text = tk.Text(win, width=42, height=5, **entry)
        text.pack(padx=14)

        def send():
            name = title.get().strip()
            if not name:
                title.focus_set()
                return
            body = {"title": name, "body": text.get("1.0", "end").strip()}
            win.destroy()
            self.start(lambda: gh("api", f"repos/{REPO}/issues", "--input", "-", body=body), "已送出，等 AI 分類")

        tk.Button(win, text="送出到 GitHub", command=send, **self.style(OK, BG)).pack(fill="x", padx=14, pady=12)
        title.focus_set()

    def toggle(self):
        self.small = not self.small
        if self.small:
            self.main.pack_forget()
        else:
            self.main.pack(fill="both", expand=True, padx=14)
        self.fold.config(text="展開" if self.small else "收合")


if __name__ == "__main__":
    window = tk.Tk()
    Butler(window)
    window.mainloop()
