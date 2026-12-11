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


def identity_note(profiles):
    """把 domain_profiles 中的身份说明编译成提示词前缀。

    内部域键 research/work 与存储结构保持不变；身份的业务含义由
    project/role/anchors 描述，模型按说明理解两个域各自代表什么身份。
    """
    if not profiles:
        return ""
    lines = ["身份档案（内部域键与业务身份的对应关系，按此理解各域内容）："]
    labels = {"research": "research（第一身份）", "work": "work（第二身份）"}
    for domain in ("research", "work"):
        profile = profiles.get(domain) or {}
        parts = []
        if profile.get("role"):
            parts.append(f"角色：{profile['role']}")
        if profile.get("project"):
            parts.append(f"业务：{profile['project']}")
        if profile.get("anchors"):
            parts.append("关键词：" + "、".join(profile["anchors"]))
        lines.append(f"- {labels[domain]}：" + ("；".join(parts) if parts else "未提供说明"))
    lines.append("两个身份的业务细节互相隔离；时间、精力、算力等资源约束照常跨域穿透。")
    return "\n".join(lines) + "\n\n"


class MemoryStore:
    """一个目录一份版本化记忆存储；写入走裁决管道，查询按领域隔离。"""

    def __init__(self, root, *, domain_profiles=None, model_config=None, model=None):
        self.engine = StateEngine(root, domain_profiles=domain_profiles)
        self.domain_profiles = domain_profiles
        if model is None:
            config = model_config if isinstance(model_config, ModelConfig) else (
                ModelConfig(**model_config) if model_config else None)
            model = _injected_model(config)
        note = identity_note(domain_profiles)
        if note:
            inner = model

            def model(system_prompt, payload):
                return inner(note + system_prompt, payload)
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


def create_store(root, *, domain_profiles=None, model_config=None, model=None):
    """创建记忆存储门面；root 为版本化 JSON 目录。

    model 仅供测试注入离线回包；生产路径用 model_config 或环境变量。
    """
    return MemoryStore(root, domain_profiles=domain_profiles,
                       model_config=model_config, model=model)