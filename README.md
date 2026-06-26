# Stock Island 股票行情桌面工具

一个 Windows 桌面灵动岛风格盯盘小工具，用 Python 标准库和 Tkinter 实现轻量行情面板，默认展示 `sz002938` 鹏鼎控股。

> 本项目仅用于行情展示和桌面工具开发练习，不构成投资建议。

## 技术栈

- Python
- Tkinter
- urllib
- Sina Finance 行情接口
- JSON 配置
- Windows Desktop

## 实现功能

- 股票代码标准化：支持 `sz002938`、`sh600519` 等深市/沪市代码格式。
- 行情拉取：从新浪行情接口获取最新价、涨跌额、涨跌幅、最高价、最低价和更新时间。
- 多编码解析：兼容行情接口常见编码返回，避免中文股票名解析失败。
- 指标计算：计算涨跌幅、价格区间和成交额等展示字段。
- 灵动岛 UI：窗口置顶、可拖拽，收起态显示核心行情，点击展开详情卡片。
- 桌面交互：支持右键刷新、展开、退出。
- 可扩展数据源：通过 `StockDataProvider` 抽象预留其他行情源接入点。

## 启动

双击 `Start.cmd`，或在当前目录运行：

```powershell
python stock_island.py
```

## 更换股票

编辑 `config.json`：

```json
{
  "symbol": "sz002938",
  "display_name": "鹏鼎控股",
  "refresh_seconds": 5,
  "data_source": "sina"
}
```

也可以启动时临时指定：

```powershell
python stock_island.py --symbol sh600519 --name 贵州茅台
```

## 验证

已完成的本地验证：

```powershell
python -m py_compile stock_island.py
```
