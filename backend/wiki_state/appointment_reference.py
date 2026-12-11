"""兼容别名：预约指代消解已迁至顶层 memory_core 包，旧导入路径保持可用。"""
import sys

from memory_core import appointment_reference as _impl

sys.modules[__name__] = _impl