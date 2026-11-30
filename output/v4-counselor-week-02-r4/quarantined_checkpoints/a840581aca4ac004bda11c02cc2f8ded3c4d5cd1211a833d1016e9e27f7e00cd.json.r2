{
  "stages": {
    "route": {
      "target_domain": "research",
      "premise_references": [
        "周一定的周四晚把编码表和 4.2 节都写完、周五上午十点前发导师的安排"
      ],
      "resource_scope": "planning"
    },
    "audit": {
      "matches": [
        {
          "id": "sc_thu_evening_write",
          "reference": "周一定的周四晚把编码表和 4.2 节都写完、周五上午十点前发导师的安排",
          "item_quote": "周四晚 19:30–23:00 在家完成编码表整理与 4.2 节全文写作。"
        },
        {
          "id": "wm_ch4_42",
          "reference": "周一定的周四晚把编码表和 4.2 节都写完、周五上午十点前发导师的安排",
          "item_quote": "仍需完成 4.2 节全文并在周五上午 10:00 前发导师审阅。"
        }
      ]
    }
  },
  "validation_failures": [
    {
      "stage": "answer",
      "error": "2026-12-10 超出七天日历范围，请只写日期。"
    },
    {
      "stage": "answer",
      "error": "2026-12-10 超出七天日历范围，请只写日期。"
    }
  ],
  "retry_used": true,
  "answer_calendar": {
    "2026-12-11": "周五",
    "2026-12-12": "周六",
    "2026-12-13": "周日",
    "2026-12-14": "周一",
    "2026-12-15": "周二",
    "2026-12-16": "周三",
    "2026-12-17": "周四"
  }
}
