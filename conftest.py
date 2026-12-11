"""根级 pytest 引导：把仓库根目录加入搜索路径。

核心包 memory_core 位于仓库根目录。无论从仓库根还是 backend 目录运行
pytest，本文件都会先被加载，保证 `import memory_core` 与
`import backend.*` 两种导入都可用。
"""

import sys
from pathlib import Path

_ROOT = str(Path(__file__).resolve().parent)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)