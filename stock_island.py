from __future__ import annotations

import argparse
import json
import math
import re
import sys
import threading
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Protocol

import tkinter as tk


APP_DIR = Path(__file__).resolve().parent
CONFIG_PATH = APP_DIR / "config.json"
DEFAULT_CONFIG = {
    "symbol": "sz002938",
    "display_name": "鹏鼎控股",
    "refresh_seconds": 5,
    "data_source": "sina",
}


@dataclass(frozen=True)
class StockConfig:
    symbol: str = "sz002938"
    display_name: str = "鹏鼎控股"
    refresh_seconds: int = 5
    data_source: str = "sina"


@dataclass(frozen=True)
class StockQuote:
    symbol: str
    name: str
    current: float
    previous_close: float
    open_price: float
    high: float
    low: float
    volume: int
    amount: float
    date: str
    time: str

    @property
    def change(self) -> float:
        return self.current - self.previous_close

    @property
    def change_percent(self) -> float:
        if self.previous_close == 0:
            return 0.0
        return self.change / self.previous_close * 100


class StockDataProvider(Protocol):
    def fetch_quote(self, symbol: str, display_name: str = "") -> StockQuote:
        ...


class SinaStockDataProvider:
    endpoint = "https://hq.sinajs.cn/list={symbol}"

    def fetch_quote(self, symbol: str, display_name: str = "") -> StockQuote:
        normalized = normalize_symbol(symbol)
        request = urllib.request.Request(
            self.endpoint.format(symbol=normalized),
            headers={
                "Referer": "https://finance.sina.com.cn/",
                "User-Agent": "Mozilla/5.0 StockIsland/1.0",
            },
        )
        with urllib.request.urlopen(request, timeout=8) as response:
            raw = response.read()

        text = decode_quote_bytes(raw)
        match = re.search(r'="(.*)";', text)
        if not match:
            raise ValueError(f"行情接口返回格式异常: {text[:120]}")

        fields = match.group(1).split(",")
        if len(fields) < 32 or not fields[1]:
            raise ValueError(f"未获取到 {normalized} 的有效行情数据")

        name = fields[0].strip() or display_name or normalized
        if display_name:
            name = display_name

        return StockQuote(
            symbol=normalized,
            name=name,
            open_price=parse_float(fields[1]),
            previous_close=parse_float(fields[2]),
            current=parse_float(fields[3]),
            high=parse_float(fields[4]),
            low=parse_float(fields[5]),
            volume=parse_int(fields[8]),
            amount=parse_float(fields[9]),
            date=fields[30],
            time=fields[31],
        )


def decode_quote_bytes(raw: bytes) -> str:
    for encoding in ("gb18030", "gbk", "utf-8"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def parse_float(value: str) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def parse_int(value: str) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return 0


def normalize_symbol(symbol: str) -> str:
    value = symbol.strip().lower().replace(".", "")
    if re.fullmatch(r"\d{6}", value):
        return ("sh" if value.startswith(("5", "6", "9")) else "sz") + value
    if re.fullmatch(r"(sh|sz)\d{6}", value):
        return value
    raise ValueError("股票代码格式应为 sz002938、sh600519 或 002938")


def load_config() -> StockConfig:
    if not CONFIG_PATH.exists():
        return StockConfig()
    with CONFIG_PATH.open("r", encoding="utf-8") as file:
        data = json.load(file)
    return StockConfig(
        symbol=str(data.get("symbol", DEFAULT_CONFIG["symbol"])),
        display_name=str(data.get("display_name", DEFAULT_CONFIG["display_name"])),
        refresh_seconds=max(2, int(data.get("refresh_seconds", DEFAULT_CONFIG["refresh_seconds"]))),
        data_source=str(data.get("data_source", DEFAULT_CONFIG["data_source"])),
    )


def create_provider(data_source: str) -> StockDataProvider:
    if data_source.lower() == "sina":
        return SinaStockDataProvider()
    raise ValueError(f"暂不支持的数据源: {data_source}")


class StockIslandApp:
    def __init__(self, config: StockConfig, provider: StockDataProvider) -> None:
        self.config = config
        self.provider = provider
        self.root = tk.Tk()
        self.root.title("Stock Island")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.attributes("-alpha", 0.96)
        self.root.configure(bg="#050507")

        self.width = 560
        self.collapsed_height = 64
        self.expanded_height = 290
        self.height = self.collapsed_height
        self.drag_start_x = 0
        self.drag_start_y = 0
        self.dragging = False
        self.expanded = False
        self.last_quote: Optional[StockQuote] = None
        self.is_fetching = False
        self.pulse = 0.0

        self.canvas = tk.Canvas(
            self.root,
            width=self.width,
            height=self.height,
            bg="#050507",
            highlightthickness=0,
            bd=0,
        )
        self.canvas.pack(fill="both", expand=True)
        self._place_window()
        self._bind_events()
        self._draw_loading()
        self._schedule_fetch(150)
        self._animate()

    def _place_window(self) -> None:
        screen_width = self.root.winfo_screenwidth()
        x = max(0, math.floor((screen_width - self.width) / 2))
        self.root.geometry(f"{self.width}x{self.height}+{x}+10")

    def _bind_events(self) -> None:
        self.canvas.bind("<ButtonPress-1>", self._start_drag)
        self.canvas.bind("<B1-Motion>", self._drag)
        self.canvas.bind("<ButtonRelease-1>", self._release_click)
        self.canvas.bind("<Double-Button-1>", lambda _event: self.root.destroy())
        self.canvas.bind("<Button-3>", self._show_menu)

    def _start_drag(self, event: tk.Event) -> None:
        self.drag_start_x = event.x
        self.drag_start_y = event.y
        self.dragging = False

    def _drag(self, event: tk.Event) -> None:
        x = self.root.winfo_x() + event.x - self.drag_start_x
        y = self.root.winfo_y() + event.y - self.drag_start_y
        if abs(event.x - self.drag_start_x) > 4 or abs(event.y - self.drag_start_y) > 4:
            self.dragging = True
        self.root.geometry(f"+{x}+{y}")

    def _release_click(self, _event: tk.Event) -> None:
        if not self.dragging:
            self._toggle_expanded()

    def _toggle_expanded(self) -> None:
        self.expanded = not self.expanded
        self.height = self.expanded_height if self.expanded else self.collapsed_height
        self.root.geometry(f"{self.width}x{self.height}+{self.root.winfo_x()}+{self.root.winfo_y()}")
        if self.last_quote:
            self._draw_quote(self.last_quote)
        else:
            self._draw_loading()

    def _show_menu(self, event: tk.Event) -> None:
        menu = tk.Menu(self.root, tearoff=0)
        menu.add_command(label="\u5237\u65b0", command=lambda: self._schedule_fetch(0))
        menu.add_command(label="\u5c55\u5f00/\u6536\u8d77", command=self._toggle_expanded)
        menu.add_command(label="\u9000\u51fa", command=self.root.destroy)
        menu.tk_popup(event.x_root, event.y_root)

    def _schedule_fetch(self, delay_ms: int) -> None:
        self.root.after(delay_ms, self._fetch_async)

    def _fetch_async(self) -> None:
        if self.is_fetching:
            return
        self.is_fetching = True
        thread = threading.Thread(target=self._fetch_worker, daemon=True)
        thread.start()

    def _fetch_worker(self) -> None:
        try:
            quote = self.provider.fetch_quote(self.config.symbol, self.config.display_name)
            self.root.after(0, lambda: self._on_quote(quote))
        except Exception as exc:
            self.root.after(0, lambda: self._on_error(str(exc)))

    def _on_quote(self, quote: StockQuote) -> None:
        self.is_fetching = False
        self.last_quote = quote
        self._draw_quote(quote)
        self._schedule_fetch(self.config.refresh_seconds * 1000)

    def _on_error(self, message: str) -> None:
        self.is_fetching = False
        self._draw_shell(
            title="\u884c\u60c5\u83b7\u53d6\u5931\u8d25",
            summary=message[:32],
            badge="ERROR",
            accent="#FBBF24",
            details=[],
            status="\u53f3\u952e\u5237\u65b0",
        )
        self._schedule_fetch(max(5, self.config.refresh_seconds) * 1000)

    def _draw_quote(self, quote: StockQuote) -> None:
        color = "#F87171" if quote.change >= 0 else "#5EEAD4"
        sign = "+" if quote.change >= 0 else ""
        trend = "UP" if quote.change >= 0 else "DOWN"
        summary = (
            f"{quote.current:.2f}  {sign}{quote.change_percent:.2f}%  "
            f"{sign}{quote.change:.2f}  H {quote.high:.2f}  L {quote.low:.2f}  {quote.time}"
        )
        details = [
            ("\u4eca\u65e5\u533a\u95f4", f"{quote.low:.2f} - {quote.high:.2f}", self._range_percent(quote)),
            ("\u6210\u4ea4\u989d", self._format_amount(quote.amount), 0.72),
        ]
        status = f"{quote.symbol.upper()}  |  {quote.date} {quote.time}  |  {self.config.refresh_seconds}s"
        self._draw_shell(quote.name, summary, trend, color, details, status)

    def _draw_loading(self) -> None:
        self._draw_shell(
            title=self.config.display_name,
            summary="\u6b63\u5728\u8fde\u63a5...",
            badge="WAIT",
            accent="#5EEAD4",
            details=[],
            status="\u52a0\u8f7d\u884c\u60c5\u4e2d",
        )

    def _draw_shell(
        self,
        title: str,
        summary: str,
        badge: str,
        accent: str,
        details: list[tuple[str, str, float]],
        status: str,
    ) -> None:
        self.canvas.delete("all")
        self._round_rect(0, 0, self.width, self.height, 32, fill="#11141B", outline="")
        self.canvas.create_text(22, 31, text=title, fill="#EEF2F8", font=("Microsoft YaHei UI", 17, "bold"), anchor="w")
        self.canvas.create_text(142, 31, text=summary, fill=accent, font=("Consolas", 16, "bold"), anchor="w")
        self._round_rect(480, 19, 542, 45, 13, fill="#214743" if badge == "UP" else "#2D323E", outline="")
        self.canvas.create_text(511, 32, text=badge, fill=accent if badge != "ERROR" else "#FBBF24", font=("Segoe UI", 11, "bold"), anchor="center")

        if badge in {"UP", "DOWN"}:
            self.canvas.create_line(18, 61, 104, 61, fill=accent, width=3, capstyle=tk.ROUND, tags="scan")

        if self.expanded:
            self._draw_details(details, status, accent)

    def _draw_details(self, details: list[tuple[str, str, float]], status: str, accent: str) -> None:
        y = 78
        for label, value, ratio in details:
            self._round_rect(18, y, 542, y + 78, 12, fill="#1B202B", outline="")
            self.canvas.create_text(32, y + 22, text=label, fill="#EEF2F8", font=("Microsoft YaHei UI", 14, "bold"), anchor="w")
            self.canvas.create_text(528, y + 22, text=value, fill=accent, font=("Consolas", 16, "bold"), anchor="e")
            self._round_rect(32, y + 44, 528, y + 53, 5, fill="#323A4A", outline="")
            fill_width = max(0, min(496, int(496 * ratio)))
            self._round_rect(32, y + 44, 32 + fill_width, y + 53, 5, fill=accent, outline="")
            y += 92
        self.canvas.create_text(24, 268, text=status, fill="#949EB2", font=("Microsoft YaHei UI", 10), anchor="w")

    def _format_amount(self, value: float) -> str:
        if value >= 100000000:
            return f"{value / 100000000:.2f} \u4ebf"
        if value >= 10000:
            return f"{value / 10000:.2f} \u4e07"
        return f"{value:.0f}"

    def _range_percent(self, quote: StockQuote) -> float:
        span = quote.high - quote.low
        if span <= 0:
            return 0.0
        return (quote.current - quote.low) / span

    def _round_rect(self, x1: int, y1: int, x2: int, y2: int, radius: int, **kwargs: object) -> None:
        points = [
            x1 + radius, y1,
            x2 - radius, y1,
            x2, y1,
            x2, y1 + radius,
            x2, y2 - radius,
            x2, y2,
            x2 - radius, y2,
            x1 + radius, y2,
            x1, y2,
            x1, y2 - radius,
            x1, y1 + radius,
            x1, y1,
        ]
        self.canvas.create_polygon(points, smooth=True, splinesteps=20, **kwargs)

    def _animate(self) -> None:
        self.pulse = (self.pulse + 0.08) % (math.pi * 2)
        if self.last_quote:
            quote = self.last_quote
            color = "#F87171" if quote.change >= 0 else "#5EEAD4"
            left = 18 + ((math.sin(self.pulse) + 1) / 2) * 420
            self.canvas.delete("scan")
            self.canvas.create_line(left, 61, left + 86, 61, fill=color, width=3, capstyle=tk.ROUND, tags="scan")
        self.root.after(80, self._animate)

    def run(self) -> None:
        self.root.mainloop()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Windows 灵动岛风格股票盯盘工具")
    parser.add_argument("--symbol", help="股票代码，例如 sz002938、sh600519、002938")
    parser.add_argument("--name", help="界面显示名称，例如 鹏鼎控股")
    parser.add_argument("--refresh", type=int, help="刷新间隔，单位秒")
    parser.add_argument("--source", help="数据源，目前支持 sina")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    config = load_config()
    config = StockConfig(
        symbol=args.symbol or config.symbol,
        display_name=args.name or config.display_name,
        refresh_seconds=max(2, args.refresh or config.refresh_seconds),
        data_source=args.source or config.data_source,
    )
    provider = create_provider(config.data_source)
    app = StockIslandApp(config, provider)
    app.run()
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"启动失败: {exc}", file=sys.stderr)
        raise
