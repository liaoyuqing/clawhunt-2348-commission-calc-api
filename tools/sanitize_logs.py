"""把测试日志里的本机绝对路径替换成占位符（交付物不暴露本机目录结构）。

用法：
  python tools/sanitize_logs.py docs/checks/pytest.log
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ABS_PATH = re.compile(r"[A-Za-z]:\\[^\s]+")


def sanitize(text: str) -> str:
    return ABS_PATH.sub("<路径>", text)


def main() -> int:
    if len(sys.argv) < 2:
        print("用法: python tools/sanitize_logs.py <文件> [<文件> ...]", file=sys.stderr)
        return 2
    for name in sys.argv[1:]:
        target = Path(name)
        if not target.exists():
            print(f"跳过（不存在）: {target}")
            continue
        original = target.read_text(encoding="utf-8", errors="replace")
        cleaned = sanitize(original)
        if cleaned != original:
            target.write_text(cleaned, encoding="utf-8")
            print(f"已脱敏: {target}")
        else:
            print(f"无需脱敏: {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
