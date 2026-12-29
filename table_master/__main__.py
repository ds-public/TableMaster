"""CLI の入口。tm.bat から `-m table_master` で呼び出す。"""

from .bootstrap import main

if __name__ == "__main__":
    raise SystemExit(main())
