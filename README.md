# DocxWash

DocxWash 在本机整理 Word 文档的格式，支持导入 .doc 和 .docx、查看各段落的更改并导出副本。

## 启动和打包

开发环境需要 Windows、Python 3.13 和 uv。以下命令在项目根目录执行。

~~~powershell
uv sync --locked
uv run --locked python -m app.launcher
~~~

桌面端优先使用本机 Edge WebView2。无法启动 WebView2 时，会打开系统默认浏览器。以下命令可显式选择启动方式。

~~~powershell
uv run --locked python -m app.launcher --browser
uv run --locked python -m app.launcher --serve
~~~

服务只监听系统分配的 127.0.0.1 端口。服务模式在终端打印本机地址，按 Ctrl+C 可退出。

在 Windows 上运行打包脚本。

~~~powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\build_portable.ps1
~~~

把整个 `dist\DocxWash` 目录复制到目标电脑，然后双击 `DocxWash.exe`。便携目录带有 Python 运行时、本地界面和 Word 模板数据。处理 .docx 时只需要应用和本机 WebView2 或浏览器。旧版 .doc 转换另外需要可隔离启动的 Word 或 WPS。

## 使用流程

1. 拖放或选择 .doc 或 .docx 文件。每次最多导入 12 个文档，单个文件最多 24 MB，所有文件合计最多 72 MB。
2. 查看导入结果和文档提示。无法导入的文件会显示原因。
3. 为标点和空格选择「中文格式」或「英文格式」。「高级选项」中可以选择本机字体、处理标题和加粗标记，或将固定值行距改为 1.5 倍行距。
4. 单击「开始整理」，在结果中选择「显示更改」或「并排查看」。
5. 导出 `<原名>_cleaned.docx`，或导出包含多份 Word 副本和 `wash_report.html` 的 ZIP。离线报告也可单独下载。
6. 单击「清除临时文件」删除本次导入的副本和尚未下载的结果。关闭桌面窗口也会清除临时文件。关闭浏览器页签时，页面会请求清理。浏览器启动模式下，服务在会话停用后会自动退出。

默认修复乱码，转换全角字母和数字，删除零宽空格等不可见字符和段落末尾的空格，并整理标点、空格、空白段落和首行缩进。本机装有宋体和 Times New Roman 时会默认应用这两种字体。

## 格式保留与兼容性

正文、嵌套表格及各节页眉页脚按原有 OOXML 结构处理。排版规则在可编辑的文本节点内工作，遇到超链接、书签、批注锚点、脚注和图片即停止跨节点匹配。含有公式、尚未接受或拒绝的修订、域代码或内容控件的段落会保留原样。整理报告会列出各段落的更改和提示，较长段落只显示开头。

旧版 .doc 的转换在独立进程中调用本机 Office COM。无法确认实例归属、禁用宏和自动更新链接，或转换超时时，应用会请用户手动另存为 .docx。RTF、HTML、宏启用文件和加密文件也会在导入时拦截。对尚未下载的文件和报告，清理采用操作系统常规文件删除。

## 测试

~~~powershell
uv run pytest -v
~~~

测试覆盖运行样式和锚点守恒、表格与页眉页脚、占位符回滚、换行保留、COM 降级、Word 文件校验、批量导出和缓存清理。

## 文件清单

| 目录 | 文件 |
| --- | --- |
| 项目根目录 | `pyproject.toml`、`uv.lock`、`build_portable.ps1`、`README.md`、`.gitignore` |
| `app/` | `launcher.py`、`main.py` |
| `app/api/` | `routes.py`、`jobs.py` |
| `app/adapters/` | `doc_converter.py`、`system_fonts.py` |
| `app/schemas/` | `models.py` |
| `app/core/` | `sniffer.py`、`inspector.py`、`oxml_helpers.py`、`guard.py`、`run_rewriter.py`、`settings.py`、`pipeline.py`、`report.py` |
| `app/core/rules/` | `invisible_chars.py`、`markdown_clean.py`、`punctuation.py`、`spacing.py`、`layout.py` |
| `app/static/` | `index.html`、`mark.svg`、`icons.svg`、`css/ios-theme.css`、`css/report.css`、`js/app.js` |
| `tests/` | `conftest.py`、`test_api.py`、`test_doc_converter.py`、`test_guard_rules.py`、`test_invariants.py`、`test_launcher.py`、`test_sniffer.py` |
