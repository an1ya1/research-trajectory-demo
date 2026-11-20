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
