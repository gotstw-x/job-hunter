"""
企业池自动发现脚本
从 Excel 公司列表中，批量检测哪些公司使用 Greenhouse / Lever ATS，
自动将发现的公司追加到 config.yaml。

用法:
    uv run discover_companies.py --excel path/to/Book5.xlsx
    uv run discover_companies.py --excel path/to/Book5.xlsx --resume   # 断点续跑
    uv run discover_companies.py --excel path/to/Book5.xlsx --apply    # 发现后写入 config.yaml
"""
from __future__ import annotations
import argparse, asyncio, json, re, sys
from pathlib import Path
import httpx
import pandas as pd
import yaml

# ── 配置 ──────────────────────────────────────────────────────────────────────
PROGRESS_FILE = Path("./data/discovery_progress.json")
RESULT_FILE   = Path("./data/discovery_results.json")
CONFIG_FILE   = Path("./config.yaml")
CONCURRENCY   = 20          # 并发请求数（可适当调高）
REQUEST_TIMEOUT = 8         # 秒

# ── 法律后缀 & 噪声词（清洗用）─────────────────────────────────────────────
LEGAL_SUFFIXES = re.compile(
    r"\b(llc|inc|corp|ltd|lp|llp|plc|na|n\.a\.|co\.|co|group|holdings?"
    r"|services?|solutions?|technologies?|technology|systems?|global"
    r"|international|america[n]?|us|u\.s\.|united states?|north america)\b",
    re.IGNORECASE,
)
NOISE_WORDS = re.compile(r"\b(and|the|of|for|d/b/a|dba|f/k/a)\b", re.IGNORECASE)

# ── 行业关键词预筛（只检测可能相关的公司）──────────────────────────────────
RELEVANT_KW = {
    # 金融
    "bank","capital","investment","financial","finance","asset","wealth",
    "fund","securities","insurance","accounting","audit","credit","equity",
    "treasury","payment","fintech","trading","brokerage","reinsurance",
    # 四大 & 咨询
    "deloitte","kpmg","pwc","ernst","mckinsey","bain","bcg","accenture",
    "consulting","advisors","advisory","partners",
    # 大科技（FP&A 岗位多）
    "amazon","google","microsoft","apple","meta","salesforce","oracle",
    "sap","workday","servicenow","snowflake","stripe","airbnb","uber",
    "lyft","doordash","twilio","zendesk","intuit","paypal","shopify",
    "atlassian","nvidia","intel","qualcomm","broadcom","cisco","amd",
    "adobe","autodesk","splunk","okta","datadog","pagerduty","elastic",
    "confluent","mongodb","databricks","palantir","cloudflare","fastly",
    # 银行 & 资管
    "jpmorgan","goldman","morgan stanley","blackrock","vanguard","fidelity",
    "schwab","wells fargo","citi","bofa","american express","prudential",
    "metlife","principal","lincoln financial","massmutual","northern trust",
    "t. rowe","pimco","kkr","carlyle","apollo","blackstone","bridgewater",
}


def is_relevant(name: str) -> bool:
    n = name.lower()
    return any(kw in n for kw in RELEVANT_KW)


def normalize_name(name: str) -> str:
    """清洗公司名，得到简化英文名"""
    n = name.upper()
    # 去法律后缀
    n = LEGAL_SUFFIXES.sub("", n)
    # 去噪声词
    n = NOISE_WORDS.sub("", n)
    # 只保留字母数字空格
    n = re.sub(r"[^A-Z0-9 ]", " ", n)
    # 合并空格
    n = re.sub(r"\s+", " ", n).strip()
    return n.lower()


def make_slug_candidates(raw_name: str) -> list[str]:
    """为一个公司名生成多个 slug 候选（用于 Greenhouse token / Lever slug）"""
    base = normalize_name(raw_name)
    words = base.split()
    if not words:
        return []

    candidates: list[str] = []

    # 完整名（连字符）
    full_hyphen = "-".join(words)
    candidates.append(full_hyphen)

    # 完整名（无分隔符）
    full_nospace = "".join(words)
    candidates.append(full_nospace)

    # 只取第一个词
    candidates.append(words[0])

    # 取前两个词
    if len(words) >= 2:
        candidates.append("-".join(words[:2]))
        candidates.append("".join(words[:2]))

    # 取前三个词
    if len(words) >= 3:
        candidates.append("-".join(words[:3]))

    # 去重保序
    seen, result = set(), []
    for c in candidates:
        c = c.strip("-").strip()
        if c and c not in seen and len(c) >= 2:
            seen.add(c)
            result.append(c)
    return result


async def check_greenhouse(client: httpx.AsyncClient, token: str) -> bool:
    """检查 Greenhouse token 是否存在"""
    url = f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs"
    try:
        r = await client.get(url, timeout=REQUEST_TIMEOUT)
        if r.status_code == 200:
            data = r.json()
            return isinstance(data, dict) and "jobs" in data
    except Exception:
        pass
    return False


async def check_lever(client: httpx.AsyncClient, slug: str) -> bool:
    """检查 Lever slug 是否存在"""
    url = f"https://api.lever.co/v0/postings/{slug}?mode=json&limit=1"
    try:
        r = await client.get(url, timeout=REQUEST_TIMEOUT)
        if r.status_code == 200:
            data = r.json()
            return isinstance(data, list)
    except Exception:
        pass
    return False


async def discover_one(
    sem: asyncio.Semaphore,
    client: httpx.AsyncClient,
    raw_name: str,
) -> dict | None:
    """对单个公司检测 Greenhouse + Lever"""
    candidates = make_slug_candidates(raw_name)
    async with sem:
        for slug in candidates:
            # Greenhouse 优先
            if await check_greenhouse(client, slug):
                return {"company": raw_name, "ats": "greenhouse", "token": slug}
            # Lever 次之
            if await check_lever(client, slug):
                return {"company": raw_name, "ats": "lever", "slug": slug}
    return None


def load_progress() -> set[str]:
    if PROGRESS_FILE.exists():
        return set(json.loads(PROGRESS_FILE.read_text()))
    return set()


def save_progress(done: set[str]) -> None:
    PROGRESS_FILE.parent.mkdir(parents=True, exist_ok=True)
    PROGRESS_FILE.write_text(json.dumps(list(done)))


def load_results() -> list[dict]:
    if RESULT_FILE.exists():
        return json.loads(RESULT_FILE.read_text())
    return []


def save_results(results: list[dict]) -> None:
    RESULT_FILE.parent.mkdir(parents=True, exist_ok=True)
    RESULT_FILE.write_text(json.dumps(results, indent=2, ensure_ascii=False))


def get_existing_config_entries() -> tuple[set[str], set[str]]:
    """读取 config.yaml 里已有的 greenhouse tokens 和 lever slugs"""
    if not CONFIG_FILE.exists():
        return set(), set()
    with open(CONFIG_FILE) as f:
        cfg = yaml.safe_load(f)
    gh_tokens = {t.get("token", "") for t in (cfg.get("targets", {}).get("greenhouse") or [])}
    lv_slugs  = {t.get("slug", "")  for t in (cfg.get("targets", {}).get("lever") or [])}
    return gh_tokens, lv_slugs


def apply_to_config(results: list[dict]) -> None:
    """把发现的新公司追加到 config.yaml"""
    import shutil
    shutil.copy(CONFIG_FILE, CONFIG_FILE.with_suffix(".yaml.bak"))

    with open(CONFIG_FILE) as f:
        content = f.read()
    cfg = yaml.safe_load(content)

    existing_gh, existing_lv = get_existing_config_entries()

    gh_new = [r for r in results if r["ats"] == "greenhouse" and r["token"] not in existing_gh]
    lv_new = [r for r in results if r["ats"] == "lever"      and r["slug"]  not in existing_lv]

    # Append greenhouse entries
    if gh_new and cfg.get("targets", {}).get("greenhouse") is not None:
        for r in gh_new:
            cfg["targets"]["greenhouse"].append({
                "token": r["token"],
                "alias": _pretty_name(r["company"]),
            })

    # Append lever entries
    if lv_new and cfg.get("targets", {}).get("lever") is not None:
        for r in lv_new:
            cfg["targets"]["lever"].append({
                "slug": r["slug"],
                "alias": _pretty_name(r["company"]),
            })

    with open(CONFIG_FILE, "w") as f:
        yaml.dump(cfg, f, allow_unicode=True, default_flow_style=False, sort_keys=False)

    print(f"\n✅ config.yaml 已更新:")
    print(f"   新增 Greenhouse: {len(gh_new)} 家")
    print(f"   新增 Lever:      {len(lv_new)} 家")
    print(f"   原文件备份:      config.yaml.bak")


def _pretty_name(raw: str) -> str:
    """把全大写公司名转为 Title Case，去掉法律后缀"""
    n = normalize_name(raw)
    return " ".join(w.capitalize() for w in n.split())


async def run(excel_path: str, resume: bool, apply: bool) -> None:
    # 读取 Excel
    df = pd.read_excel(excel_path)
    col = df.columns[0]
    all_names = [str(c) for c in df[col].dropna() if isinstance(c, str) and len(str(c)) > 2]

    # 预筛（只检测相关行业）
    candidates = list({n for n in all_names if is_relevant(n)})
    print(f"Excel 总公司数: {len(all_names)}")
    print(f"行业预筛后:     {len(candidates)} 家需要检测")

    # 排除已在 config 中的
    existing_gh, existing_lv = get_existing_config_entries()
    existing_slugs = existing_gh | existing_lv

    # 断点续跑
    done = load_progress() if resume else set()
    results = load_results() if resume else []
    already_found = {r["company"] for r in results}

    todo = [n for n in candidates if n not in done]
    print(f"已完成:         {len(done)} 家")
    print(f"待检测:         {len(todo)} 家")
    print(f"已发现:         {len(results)} 家（Greenhouse/Lever）")
    print()

    sem = asyncio.Semaphore(CONCURRENCY)
    async with httpx.AsyncClient(
        headers={"User-Agent": "Mozilla/5.0"},
        follow_redirects=True,
    ) as client:
        batch_size = 100
        for i in range(0, len(todo), batch_size):
            batch = todo[i:i+batch_size]
            tasks = [discover_one(sem, client, name) for name in batch]
            batch_results = await asyncio.gather(*tasks)

            for name, result in zip(batch, batch_results):
                done.add(name)
                if result:
                    # 排除已有的
                    token_or_slug = result.get("token") or result.get("slug", "")
                    if token_or_slug not in existing_slugs:
                        results.append(result)
                        print(f"  ✅ {result['ats'].upper():12} {token_or_slug:30} ← {_pretty_name(name)}")

            save_progress(done)
            save_results(results)

            progress_pct = len(done) / len(candidates) * 100
            print(f"[{len(done)}/{len(candidates)} = {progress_pct:.1f}%] "
                  f"已发现 {len(results)} 家新公司")

    print(f"\n🎉 检测完成！共发现 {len(results)} 家新公司使用 Greenhouse/Lever")
    gh_count = sum(1 for r in results if r["ats"] == "greenhouse")
    lv_count = sum(1 for r in results if r["ats"] == "lever")
    print(f"   Greenhouse: {gh_count} 家")
    print(f"   Lever:      {lv_count} 家")
    print(f"\n结果已保存到: {RESULT_FILE}")

    if apply:
        apply_to_config(results)
    else:
        print(f"\n💡 加 --apply 参数可自动写入 config.yaml:")
        print(f"   uv run discover_companies.py --excel {excel_path} --resume --apply")


def main() -> None:
    parser = argparse.ArgumentParser(description="企业池自动发现 — 撞库 Greenhouse & Lever")
    parser.add_argument("--excel",  required=True, help="Excel 文件路径（含公司名列表）")
    parser.add_argument("--resume", action="store_true", help="从上次断点继续")
    parser.add_argument("--apply",  action="store_true", help="发现后直接写入 config.yaml")
    args = parser.parse_args()

    asyncio.run(run(args.excel, args.resume, args.apply))


if __name__ == "__main__":
    main()
