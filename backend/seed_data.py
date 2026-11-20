"""A reproducible low-resource multimodal emotion recognition workspace."""

from copy import deepcopy


# These are demonstration budgets and planning estimates rather than measured run times.
_AUDIO = {"id": "audio_features", "name": "PyTorch 音频特征提取脚本",
          "kind": "pipeline", "provenance": "synthetic"}
_EMOTION = {"id": "emotion_500", "name": "500 条已清洗的音频与文本情感标注",
            "kind": "dataset", "provenance": "synthetic"}
CONSTRAINT_PRESETS = {
    "tight": {
        "compute": {"vram_gb": 24, "gpu_count": 1, "max_trainable_params_b": None,
                    "has_cluster": False, "provenance": "synthetic"},
        "time_budget": {"weeks": 3, "provenance": "synthetic"},
        "existing_assets": [deepcopy(_AUDIO), deepcopy(_EMOTION)],
        "skill_profile": {"tags": ["pytorch", "prototyping"],
                          "self_report": "擅长 PyTorch 实验和系统原型，能独立实现轻量训练与消融实验",
                          "provenance": "synthetic"},
        "notes": "单卡 RTX 4090；三周内完成可复现的 MVP 实验。",
    },
    "rich": {
        "compute": {"vram_gb": 80, "gpu_count": 8, "max_trainable_params_b": None,
                    "has_cluster": True, "provenance": "synthetic"},
        "time_budget": {"weeks": 26, "provenance": "synthetic"},
        "existing_assets": [
            deepcopy(_AUDIO), deepcopy(_EMOTION),
            {"id": "train_eval_pipeline", "name": "完整训练和评测管线", "kind": "pipeline",
             "provenance": "synthetic"},
            {"id": "cross_corpus", "name": "跨语料情感标注集", "kind": "dataset",
             "provenance": "synthetic"},
        ],
        "skill_profile": {"tags": ["pytorch", "distributed_training", "statistics", "prototyping"],
                          "self_report": "完整团队覆盖模型训练、数据工程、统计分析与系统实现",
                          "provenance": "synthetic"},
        "notes": "8 张 A100 共用集群。6 个月长文周期按 26 周估算。",
    },
}


def make_seed():
    constraints = deepcopy(CONSTRAINT_PRESETS["tight"])
    papers = [
        {
            "id": "L1",
            "title": "Multimodal Transformer for Unaligned Multimodal Language Sequences",
            "authors_year": "Tsai et al., 2019",
            "abstract": "摘要意译：语言、声音与视觉序列的采样频率不同。MulT 利用定向跨模态注意力学习不同时间步之间的关联，在对齐及未对齐的多模态序列上进行了比较。",
            "facets": {
                "problem_rq": "如何在采样率不同、时间步未对齐的多模态序列间建模长距离依赖？",
                "method": "用成对的定向跨模态注意力，将一种模态的信号融入另一种模态的表示。",
                "evaluation": "在对齐和未对齐的多模态时间序列上比较预测效果，并分析跨模态注意力。",
                "limitation": "该结果未直接验证只有 500 条私有标注时的效果，迁移到此演示场景仍需对照实验。",
            },
        },
        {
            "id": "L2",
            "title": "LoRA: Low-Rank Adaptation of Large Language Models",
            "authors_year": "Hu et al., 2021",
            "abstract": "摘要意译：为降低大模型适配开销，LoRA 冻结预训练权重，在 Transformer 中学习低秩更新。作者在多种语言模型上与全量微调等方法比较了任务表现和训练开销。",
            "facets": {
                "problem_rq": "如何在减少可训练参数的同时，使预训练语言模型适应下游任务？",
                "method": "冻结预训练权重，将权重增量表示为可训练的低秩矩阵乘积。",
                "evaluation": "在 RoBERTa、DeBERTa、GPT-2 和 GPT-3 上考察下游质量及训练成本。",
                "limitation": "论文实验聚焦语言模型。多模态情感识别中的秩与插入位置需要单独验证。",
            },
        },
    ]

    initial = {
        "problem_rq": "只有 500 条标注时，联合音频和文本能否改善对少数类情绪的识别？",
        "proposed_design": "对 7B 多模态主干进行全量微调，联合更新音频编码器、文本编码器与融合层。",
        "evaluation_method": "按说话人划分训练集与测试集，以 Macro-F1 比较文本、音频和双模态模型，记录峰值显存。",
        "contribution_impact": "给出小样本条件下融合音频与文本的收益和计算成本，公开可复现的训练配置。",
    }
    adapted = {**initial, "proposed_design": "冻结主干，接入轻量低秩适配器，复用已有音频特征提取脚本，仅训练适配器与融合分类头。@ref[L2]"}
    reason = "单卡 24G OOM，且 3 周内无法完成全量训练"

    full_estimate = {"required_vram_gb": 112, "train_weeks": 8,
                     "required_assets": ["emotion_500"], "skill_tags": ["pytorch"]}
    adapter_estimate = {"required_vram_gb": 16, "train_weeks": 2,
                        "required_assets": ["audio_features", "emotion_500"], "skill_tags": ["pytorch"]}

    def node(key, kind, origin, t, x, y, title, summary="", facets=None, blocked=False, estimate=None):
        result = {
            "id": key, "type": kind, "source_origin": origin, "temporal_index": t,
            "position": {"x": x, "y": y}, "title": title, "summary": summary,
            "status": "blocked_by_constraint" if blocked else "active",
            "facets": dict(facets or {}), "abandon_reason": reason if blocked else None,
        }
        if estimate is not None:
            result["resource_estimate"] = deepcopy(estimate)
        return result

    nodes = [
        node("RQ1", "RQ", "user", 1, 12, 0, "低资源多模态情感识别", "小样本下，声音能为文本情感分类增加多少信息？"),
        node("L1", "L", "literature", 2, 330, 0, "跨模态注意力", papers[0]["facets"]["method"]),
        node("I1", "I", "user", 3, 12, 210, "全量微调多模态主干", facets=initial, estimate=full_estimate),
        node("L2", "L", "literature", 4, 330, 210, "低秩参数适配", papers[1]["facets"]["method"]),
        node("I1_blocked", "I", "user", 5, 12, 440, "全量训练受限", facets=initial, blocked=True, estimate=full_estimate),
        node("I2", "I", "ai_suggestion", 6, 330, 440, "冻结主干与轻量适配", facets=adapted, estimate=adapter_estimate),
    ]
    edges = [
        {"id": "E1", "source_ids": ["RQ1", "L1"], "target_id": "I1", "temporal_index": 3,
         "trigger_type": "evidence", "changed_facet": "none",
         "reasoning": "跨模态注意力可以融合不同采样率的序列 @ref[L1]。以此为依据，提出联合训练音频和文本主干的初始研究方案。"},
        {"id": "E2", "source_ids": ["I1"], "target_id": "I1_blocked", "temporal_index": 5,
         "trigger_type": "abandonment", "changed_facet": "none",
         "reasoning": reason + "。保留失败路线及其资源条件，供后续建议检索。"},
        {"id": "E3", "source_ids": ["I1", "L2"], "target_id": "I2", "temporal_index": 6,
         "trigger_type": "constraint_adaptation", "changed_facet": "proposed_design",
         "reasoning": "单卡显存与三周时间预算限制了全量训练。借鉴低秩更新 @ref[L2]，仅替换设计切面，复用已有特征脚本以缩短首轮实验周期。"},
    ]
    return {"schema_version": 2, "next_temporal_index": 7, "researcher_constraints": constraints, "papers": papers,
            "nodes": nodes, "edges": edges}
