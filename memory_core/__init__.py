"""记忆核心包：写入时裁决、版本化状态存储与领域隔离查询。

本包不依赖 Flask 与应用层服务，可独立 import。对外稳定入口见
``memory_core.api``（create_store / MemoryStore）；模型调用配置见
``memory_core.model_config``。评测与实验脚本仍位于 ``backend/wiki_state``。
"""

from .api import MemoryStore, create_store
from .model_config import LLMError, ModelConfig, live_model, mode
from .state_engine import RevisionConflict, StateEngine, ValidationError

__all__ = [
    "MemoryStore",
    "create_store",
    "LLMError",
    "ModelConfig",
    "live_model",
    "mode",
    "RevisionConflict",
    "StateEngine",
    "ValidationError",
]