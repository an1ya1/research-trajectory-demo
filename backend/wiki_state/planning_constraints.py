"""兼容别名：排程约束已迁至顶层 memory_core 包，旧导入路径保持可用。"""
import sys

from memory_core import planning_constraints as _impl

sys.modules[__name__] = _impl