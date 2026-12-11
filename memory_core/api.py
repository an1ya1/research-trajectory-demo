"""记忆核心对外门面：去掉 HTTP 包装后的写入 / 查询 / 快照入口。

语义与 /api/wiki 端点一致：同 turn_id 幂等重试、版本冲突抛
RevisionConflict、时间单调校验抛 ValidationError。模型通过
model_config 注入；未注入时使用环境变量默认配置。
"""

from .agent import WikiStateAgent
from .model_config import ModelConfig, live_model
from .state_engine import StateEngine


def _injected_model(config):
    """把注入配置绑定到默认在线模型入口，签名保持 (prompt, payload)。"""
    def model(system_prompt, payload):
        return live_model(system_prompt, payload, config=config)
    return model


class MemoryStore:
    """一个目录一份版本化记忆存储；写入走裁决管道，查询按领域隔离。"""

    def __init__(self, root, *, domain_profiles=None, model_config=None, model=None):
        self.engine = StateEngine(root, domain_profiles=domain_profiles)
        if model is None:
            config = model_config if isinstance(model_config, ModelConfig) else (
                ModelConfig(**model_config) if model_config else None)
            model = _injected_model(config)
        self.agent = WikiStateAgent(self.engine, model)

    @property
    def root(self):
        return self.engine.root

    def write(self, timestamp, user_msg, assistant_msg="", *, turn_id):
        """提交一轮对话；同 turn_id 同内容重试返回已提交快照。"""
        return self.agent.ingest({"turn_id": str(turn_id), "timestamp": timestamp,
                                  "user": user_msg, "assistant": assistant_msg,
                                  "domain_hint": None})

    def query(self, timestamp, question, domain=None):
        """按 research / work / cross_domain 查询；返回结构与 HTTP 端点一致。"""
        return self.agent.query(timestamp, question, domain)

    def snapshot(self, revision=None):
        return self.engine.snapshot(revision)

    def receipt(self, revision):
        return self.engine.receipt(revision)

    def history(self):
        return self.engine.history()

    def views(self, revision=None):
        return self.engine.views(revision)

    # 底层引擎协议的直通委托：供需要直接提交裁决结果的高级调用方
    # （如实验脚本与既有测试）使用；常规写入请走 write()。
    def find_turn(self, turn_id):
        return self.engine.find_turn(turn_id)

    def apply_turn(self, timestamp, user_msg, assistant_msg, extraction, decision,
                   expected_revision, turn_id):
        return self.engine.apply_turn(timestamp, user_msg, assistant_msg, extraction,
                                      decision, expected_revision, turn_id)


def create_store(root, *, domain_profiles=None, model_config=None):
    """创建记忆存储门面；root 为版本化 JSON 目录。"""
    return MemoryStore(root, domain_profiles=domain_profiles, model_config=model_config)