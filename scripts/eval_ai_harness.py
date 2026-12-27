"""Offline Replay & Evaluation Harness for HexCoach Local/Cloud AI Advisor.

Usage:
    .venv\\Scripts\\python.exe scripts/eval_ai_harness.py --builtin --models qwen3:8b
    .venv\\Scripts\\python.exe scripts/eval_ai_harness.py --models qwen3:8b,qwen3.5:9b
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from hextool.ai_advisor import (  # noqa: E402
    AIAdvisor,
    AUGMENT_ADVICE_SCHEMA,
    ITEM_ADVICE_SCHEMA,
    _build_augment_system_prompt,
    _build_item_system_prompt,
)


def _builtin_cases() -> list[dict[str, Any]]:
    return [
        {
            "name": "zhao_xin_vs_fed_ap_varus",
            "scope": "items",
            "ui_lang": "zh",
            "legal_ids": ["6333", "3156", "3053"],
            "context": {
                "mode": "live",
                "my_hero": "德邦总管 (XinZhao)",
                "dmg": "AD",
                "my_profile": "近战 · 物理(AD) · 战士/前排",
                "ally_frontline": 1,
                "enemy_frontline": 1,
                "style": "重装/战士",
                "gold": 3000,
                "game_min": 14,
                "self_kda": "5-4-9",
                "my_items": ["挺进破坏者", "水银之靴"],
                "picked": [
                    {"name": "歌利亚巨人", "desc": "体型变大，获得35%生命值和15%适应之力。"},
                ],
                "allies": [
                    {"hero": "劫", "kda": "6-5-4", "items": ["星蚀"]},
                    {"hero": "奥恩", "kda": "2-4-12", "items": ["日炎圣盾"]},
                ],
                "enemies": [
                    {"hero": "韦鲁斯", "kda": "12-2-7", "build": "AP", "items": ["纳什之牙", "灭世者的死亡之帽", "影焰"]},
                    {"hero": "莫甘娜", "kda": "3-4-11", "build": "AP", "items": ["兰德里的折磨"]},
                ],
                "fed_enemies": [
                    {"hero": "韦鲁斯", "kda": "12-2-7", "build": "AP", "items": ["纳什之牙", "灭世者的死亡之帽", "影焰"]},
                ],
                "threats": {"enemy_ad_share": 0.25, "enemy_ap_share": 0.75},
                "diagnostics": ["敌方AP爆发极高"],
                "stat_top": "6333",
                "candidates": [
                    {
                        "id": "6333",
                        "name": "死亡之舞",
                        "price": 3300,
                        "wr": 0.562,
                        "tags": ["抗爆发", "护甲", "物理"],
                        "desc": "60攻击力 50护甲 15技能急速 无视痛苦 所受的一部分伤害会以流血形式在3秒里持续扣除。蔑视 参与击杀净化剩余伤害并在2秒里回复生命值。",
                    },
                    {
                        "id": "3156",
                        "name": "玛莫提乌斯之噬",
                        "price": 3100,
                        "wr": 0.551,
                        "tags": ["抗爆发", "魔抗", "续航/护盾", "物理"],
                        "desc": "60攻击力 15技能急速 40魔法抗性 救主灵刃 受到将使生命值跌破30%的魔法伤害时，提供持续3秒的魔法伤害护盾与10%全能吸血。",
                    },
                    {
                        "id": "3053",
                        "name": "斯特拉克的挑战护手",
                        "price": 3200,
                        "wr": 0.544,
                        "tags": ["抗爆发", "续航/护盾", "物理"],
                        "desc": "400生命值 20%韧性 救主灵刃 生命值低于30%时提供衰减护盾。",
                    },
                ],
            },
            "checks": {
                "forbid_substrings": ["中娅沙漏", "金身", "大帽", "虚空之杖", "死亡之舞能提供护盾", "死亡之舞提供护盾", "赵信作为AP", "德邦总管作为AP"],
            },
        },
        {
            "name": "jinx_zero_ally_frontline_vs_4_tanks",
            "scope": "items",
            "ui_lang": "zh",
            "legal_ids": ["3085", "3036", "3033"],
            "context": {
                "mode": "live",
                "my_hero": "暴走萝莉 (Jinx)",
                "dmg": "AD",
                "my_profile": "远程 · 物理(AD) · 射手/脆皮",
                "ally_frontline": 0,
                "enemy_frontline": 4,
                "style": "暴击输出",
                "gold": 2800,
                "game_min": 11,
                "self_kda": "4-3-6",
                "my_items": ["无尽之刃", "狂战士胫甲"],
                "picked": [],
                "allies": [
                    {"hero": "劫", "kda": "5-4-2", "items": ["星蚀"]},
                    {"hero": "杰斯", "kda": "3-3-5", "items": ["魔宗"]},
                    {"hero": "泰隆", "kda": "4-5-2", "items": ["幽梦之灵"]},
                    {"hero": "派克", "kda": "2-4-7", "items": ["黯影阔剑"]},
                ],
                "enemies": [
                    {"hero": "塞恩", "kda": "3-2-9", "build": "Tank", "items": ["心之钢"]},
                    {"hero": "奥恩", "kda": "2-3-8", "build": "Tank", "items": ["日炎圣盾"]},
                    {"hero": "蕾欧娜", "kda": "1-3-11", "build": "Tank", "items": ["钢铁烈阳之匣"]},
                    {"hero": "蒙多医生", "kda": "6-1-4", "build": "Tank", "items": ["心之钢", "狂徒铠甲"]},
                ],
                "fed_enemies": [
                    {"hero": "蒙多医生", "kda": "6-1-4", "build": "Tank", "items": ["心之钢", "狂徒铠甲"]},
                ],
                "threats": {"enemy_ad_share": 0.55, "enemy_ap_share": 0.45},
                "diagnostics": ["敌方多坦克堆血量护甲", "敌方存在高回复"],
                "stat_top": "3036",
                "candidates": [
                    {
                        "id": "3036",
                        "name": "多米尼克领主的致意",
                        "price": 3000,
                        "wr": 0.578,
                        "tags": ["百分比护穿", "打坦", "暴击", "物理"],
                        "desc": "35攻击力 35%护甲穿透 25%暴击几率 巨人杀手 基于敌方额外生命值至多造成15%额外伤害。",
                    },
                    {
                        "id": "3033",
                        "name": "凡性的提醒",
                        "price": 3200,
                        "wr": 0.569,
                        "tags": ["重伤", "百分比护穿", "打坦", "暴击"],
                        "desc": "35攻击力 30%护甲穿透 25%暴击几率 重伤 对敌人造成物理伤害时施加40%重伤效果。",
                    },
                    {
                        "id": "3085",
                        "name": "卢安娜的飓风",
                        "price": 2650,
                        "wr": 0.552,
                        "tags": ["暴击", "特效"],
                        "desc": "40%攻击速度 25%暴击几率 5%移动速度 风怒 攻击对目标附近2个额外敌人发射弩箭并施加攻击特效。",
                    },
                ],
            },
            "checks": {
                "forbid_substrings": ["队友多前排", "前排充足", "金克丝作为AP", "中娅沙漏", "大帽"],
            },
        },
        {
            "name": "zhao_xin_augments_grounding",
            "scope": "augments",
            "ui_lang": "zh",
            "legal_ids": ["2076", "2119", "9901"],
            "context": {
                "my_hero": "德邦总管 (XinZhao)",
                "dmg": "AD",
                "my_profile": "近战 · 物理(AD) · 战士/前排",
                "ally_frontline": 1,
                "enemy_frontline": 2,
                "tags": ["bruiser", "frontline"],
                "diags": ["敌方强控链"],
                "picked": [
                    {"id": "1001", "name": "歌利亚巨人", "desc": "体型变大，获得35%生命值和15%适应之力。"},
                ],
                "candidates": [
                    {"augment_id": "2076", "name": "保持坚定", "rarity": "gold", "wr": 0.554, "games": 4200, "unseen": False, "desc": "获得额外护甲和魔法抗性，接近敌方英雄时加成提升。"},
                    {"augment_id": "2119", "name": "过度扩张", "rarity": "silver", "wr": 0.452, "games": 3100, "unseen": False, "desc": "允许你在大乱斗中回城购买装备，并获得额外移动速度。"},
                    {"augment_id": "9901", "name": "测试新卡", "rarity": "gold", "wr": None, "games": 25, "unseen": True, "desc": "每次施放突进技能后获得短暂护盾，冷却时间8秒。"},
                ],
            },
            "checks": {
                "forbid_substrings": ["AP爆发", "远程压制", "法术强度"],
            },
        },
    ]


def _load_trace_cases(path: Path, limit: int = 20) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    cases: list[dict[str, Any]] = []
    lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
    for idx, line in enumerate(lines[-limit:], 1):
        try:
            rec = json.loads(line)
        except Exception:
            continue
        if rec.get("status") != "ready" or not isinstance(rec.get("context"), dict):
            continue
        cases.append({
            "name": f"trace_{idx}_{rec.get('scope')}",
            "scope": rec.get("scope", "items"),
            "ui_lang": rec.get("ui_lang", "zh"),
            "legal_ids": [str(x) for x in (rec.get("legal_ids") or [])],
            "context": rec["context"],
            "checks": {},
        })
    return cases


def _check_output(case: dict[str, Any], validated: dict[str, Any], raw: dict[str, Any], guardrails: list[str]) -> list[str]:
    issues: list[str] = []
    blob = json.dumps(validated, ensure_ascii=False)
    for bad in (case.get("checks") or {}).get("forbid_substrings") or []:
        if bad in blob:
            issues.append(f"hallucination:{bad}")
    if "…" in blob:
        issues.append("truncated")
    if case["scope"] == "items":
        rec = validated.get("recommended_item_id")
        if rec and str(rec) not in set(case["legal_ids"]):
            issues.append(f"illegal_rec:{rec}")
        raw_rec = str(raw.get("recommended_item_id") or "").strip()
        if raw_rec and raw_rec not in set(case["legal_ids"]):
            issues.append(f"raw_illegal_rec:{raw_rec}")
    else:
        for n in validated.get("card_notes") or []:
            if str(n.get("augment_id")) not in set(case["legal_ids"]):
                issues.append(f"illegal_aug:{n.get('augment_id')}")
    issues.extend(f"guardrail:{g}" for g in guardrails)
    return issues


def run_eval(cases: list[dict[str, Any]], models: list[str], base_url: str) -> int:
    if not cases:
        print("No cases found. Pass --builtin or accumulate traces in data_cache/ai_traces.jsonl.")
        return 1

    with tempfile.TemporaryDirectory() as tmp:
        adv = AIAdvisor(config_path=Path(tmp) / "ai_config.json")
        rows: list[dict[str, Any]] = []
        for model in models:
            cfg = adv._effective_config({
                "enabled": True,
                "provider": "ollama",
                "model": model,
                "base_url": base_url,
                "timeout_sec": 45.0,
            })
            for case in cases:
                scope = case["scope"]
                lang = case["ui_lang"]
                legal_set = set(case["legal_ids"])
                sys_prompt = _build_item_system_prompt(lang) if scope == "items" else _build_augment_system_prompt(lang)
                schema = ITEM_ADVICE_SCHEMA if scope == "items" else AUGMENT_ADVICE_SCHEMA
                user_prompt = json.dumps(case["context"], ensure_ascii=False)
                guardrails: list[str] = []
                try:
                    raw, latency_ms = adv._call_llm_json(
                        cfg=cfg,
                        system_instruction=sys_prompt,
                        user_prompt=user_prompt,
                        schema=schema,
                        max_output_tokens=1024,
                        thinking_level="low",
                    )
                    if scope == "items":
                        validated = adv._validate_item_advice(raw, legal_set, context=case["context"], flags_out=guardrails)
                    else:
                        validated = adv._validate_augment_advice(raw, legal_set, context=case["context"], flags_out=guardrails)
                    issues = _check_output(case, validated, raw, guardrails)
                    rows.append({
                        "model": model,
                        "case": case["name"],
                        "scope": scope,
                        "ok": len(issues) == 0,
                        "latency_ms": latency_ms,
                        "issues": issues,
                        "validated": validated,
                    })
                except Exception as exc:
                    rows.append({
                        "model": model,
                        "case": case["name"],
                        "scope": scope,
                        "ok": False,
                        "latency_ms": 0,
                        "issues": [f"error:{exc}"],
                        "validated": None,
                    })

        print("\n| Model | Case | Scope | Latency | Pass | Issues |")
        print("| --- | --- | --- | ---: | :---: | --- |")
        for r in rows:
            print(
                f"| {r['model']} | {r['case']} | {r['scope']} | {r['latency_ms']}ms | "
                f"{'PASS' if r['ok'] else 'WARN'} | {', '.join(r['issues']) or '-'} |"
            )

        print("\n### Sample Outputs")
        for r in rows:
            print(f"\n**[{r['model']}] {r['case']}** ({r['latency_ms']}ms)")
            print(json.dumps(r["validated"], ensure_ascii=False, indent=2))

        for model in models:
            m_rows = [r for r in rows if r["model"] == model]
            pass_cnt = sum(1 for r in m_rows if r["ok"])
            avg_ms = int(sum(r["latency_ms"] for r in m_rows) / max(1, len(m_rows)))
            print(f"\nSummary `{model}`: {pass_cnt}/{len(m_rows)} clean pass, avg latency {avg_ms}ms")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate HexCoach AI Harness against Ollama models.")
    parser.add_argument("--traces", type=Path, default=ROOT_DIR / "data_cache" / "ai_traces.jsonl")
    parser.add_argument("--builtin", action="store_true", help="Include built-in regression benchmark cases.")
    parser.add_argument("--models", type=str, default="qwen3:8b", help="Comma-separated Ollama model names.")
    parser.add_argument("--base-url", type=str, default="http://127.0.0.1:11434")
    args = parser.parse_args()

    cases: list[dict[str, Any]] = []
    if args.builtin:
        cases.extend(_builtin_cases())
    trace_cases = _load_trace_cases(args.traces)
    if trace_cases:
        cases.extend(trace_cases)
    elif not args.builtin:
        cases.extend(_builtin_cases())

    models = [m.strip() for m in args.models.split(",") if m.strip()]
    return run_eval(cases, models, args.base_url)


if __name__ == "__main__":
    raise SystemExit(main())
