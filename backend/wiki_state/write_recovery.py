"""兼容别名：写入恢复已迁至顶层 memory_core 包，旧导入路径保持可用。"""
import sys

from memory_core import write_recovery as _impl

sys.modules[__name__] = _impl