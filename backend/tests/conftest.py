import sys
from pathlib import Path

# 从 backend 目录运行 pytest 时，把仓库根目录加入搜索路径，
# 保证 `import backend.*` 与顶层核心包 `import memory_core` 可用。
_ROOT = str(Path(__file__).resolve().parents[2])
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import pytest


@pytest.fixture
def constraints():
    return {
        "compute": {"vram_gb": 24, "gpu_count": 1, "max_trainable_params_b": None,
                    "has_cluster": False, "provenance": "user_reported"},
        "time_budget": {"weeks": 3, "provenance": "user_reported"},
        "existing_assets": [{"id": "pipe", "name": "特征提取", "kind": "pipeline",
                             "provenance": "imported"}],
        "skill_profile": {"tags": ["PyTorch"], "self_report": "实验", "provenance": "user_reported"},
        "notes": "原文",
    }


@pytest.fixture
def estimate():
    return {"required_vram_gb": 20, "train_weeks": 2, "required_assets": ["pipe"],
            "skill_tags": ["pytorch"]}
