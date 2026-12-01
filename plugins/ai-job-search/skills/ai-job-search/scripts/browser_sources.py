#!/usr/bin/env python3
"""用真 Chrome（_browser.attach，非自动化启动）抓需要浏览器的招聘站，写 DATA/browser_jobs_<date>.json 给 source_jobs.py 读。

  .venv/bin/python browser_sources.py [meta ...]

Meta：截获 metacareers 搜索页自己发出的 GraphQL（job_search_with_featured_jobs_v2）拿全量列表，
标题粗筛后逐个打开岗位页取 JD（随机间隔）。Meta 列表不带发布日期。
"""
import datetime as dt, json, random, re, sys, time
from pathlib import Path
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _config import DATA
from _browser import attach, bg_page

ENG = re.compile(r"engineer|scientist|developer|research|machine learning|\bml\b|software|data|intern|grad", re.I)
SKIP = re.compile(r"\b(senior|sr\.?|staff|principal|lead|manager|director|head|ii|iii|iv)\b|manager|recruit|sales|partner|marketing|designer|counsel|policy|account", re.I)


def nap(a=2, b=4):
    time.sleep(random.uniform(a, b))


def meta(ctx):
    pg = bg_page(BROWSER, ctx); jobs = {}
    def on(r):
        try:
            if "graphql" in r.url and r.request.method == "POST":
                d = r.json()
                for j in ((d.get("data") or {}).get("job_search_with_featured_jobs_v2") or {}).get("all_jobs") or []:
                    jobs[j["id"]] = j
        except Exception:
            pass
    pg.on("response", on)
    for q in ["", "university grad", "intern", "software engineer", "machine learning", "research"]:
        pg.goto(f"https://www.metacareers.com/jobsearch/?q={q.replace(' ', '%20')}&offices[0]=North%20America", wait_until="domcontentloaded")
        pg.wait_for_timeout(8000); nap()
    print(f"  meta: list {len(jobs)}", file=sys.stderr)
    # 只看初级档：Meta 的 "Software Engineer" 等通用标题看不出级别、JD 多要多年经验；默认只取 NG/实习档
    JUNIOR = re.compile(r"intern|university|new grad|early career|graduate|apprentice|residency|\bentry", re.I)
    cand = [j for j in jobs.values() if ENG.search(j.get("title", "")) and JUNIOR.search(j.get("title", "")) and not SKIP.search(j.get("title", ""))
            and any(re.search(r", (CA|WA|NY|TX|MA|IL|CO|GA|PA|NJ|VA|NC|AZ|UT|OR|DC)\b|Remote, US|United States", l) for l in j.get("locations") or [])]
    print(f"  meta: candidates {len(cand)}", file=sys.stderr)
    out = []
    for j in cand:
        url = f"https://www.metacareers.com/jobs/{j['id']}/"
        jd = ""
        try:
            pg.goto(url, wait_until="domcontentloaded"); pg.wait_for_timeout(2500)
            jd = pg.inner_text("main")[:20000] if pg.locator("main").count() else pg.inner_text("body")[:20000]
        except Exception as e:
            print(f"  ! meta {j['id']}: {e!s:.80}", file=sys.stderr)
        out.append(dict(company="Meta", title=j.get("title", ""), location=" / ".join(j.get("locations") or []), url=url,
                        posted="", etype="", jd=jd, ats="meta"))
        nap(2, 4)
    pg.close()
    return out


def bytedance_family(ctx, company, url, job_url_tpl, pages=60):
    """字节系招聘站（TikTok / ByteDance / TikTok USDS）：拦截页面自己发出的 search/job/posts，
    把请求体里的 limit 改成 100、offset 逐页后移（URL 参数页面不认，固定 12 条）。"""
    pg = bg_page(BROWSER, ctx); jobs = {}; state = {"offset": 0}
    def route(r):
        try:
            body = json.loads(r.request.post_data or "{}")
            body["limit"] = 100; body["offset"] = state["offset"]; body["keyword"] = ""
            r.continue_(post_data=json.dumps(body))
        except Exception:
            r.continue_()
    def on(resp):
        try:
            if "search/job/posts" in resp.url and resp.request.method == "POST":
                d = resp.json().get("data") or {}
                state["count"] = d.get("count") or state.get("count")
                for j in d.get("job_post_list") or []:
                    jobs[j["id"]] = j
        except Exception:
            pass
    pg.route("**/search/job/posts**", route)
    pg.on("response", on)
    for i in range(pages):
        state["offset"] = i * 100; n0 = len(jobs)
        pg.goto(url, wait_until="domcontentloaded"); pg.wait_for_timeout(6000); nap()
        if len(jobs) == n0 or (state.get("count") and len(jobs) >= state["count"]):
            break
    pg.close()
    out = []
    for j in jobs.values():
        ci = j.get("city_info") or {}
        country = ((ci.get("parent") or {}).get("parent") or {}).get("en_name") or ""
        out.append(dict(company=company, title=j.get("title", ""), location=", ".join(filter(None, [ci.get("en_name") or "", country])),
                        url=job_url_tpl.format(id=j["id"]), posted="", etype=((j.get("recruit_type") or {}).get("en_name") or ""),
                        jd=(j.get("description") or "") + "\n" + (j.get("requirement") or ""), ats="browser"))
    print(f"  {company}: {len(out)} (site count {state.get('count')})", file=sys.stderr)
    return out


def dom_site(ctx, company, urls, link_rx, max_detail=60):
    """通用：搜索页抓岗位链接+卡片文字；标题粗筛后打开详情页取 JD。"""
    pg = bg_page(BROWSER, ctx); seen = {}
    for u in urls:
        try:
            pg.goto(u, wait_until="domcontentloaded", timeout=45000); pg.wait_for_timeout(6000)
            for _ in range(3):
                pg.mouse.wheel(0, 4000); pg.wait_for_timeout(800)
            items = pg.eval_on_selector_all("a[href]", r"""els => els.map(e => {
                const card = e.closest('li, article, [class*=job], [class*=card], tr, div') || e;
                return [e.href, (e.innerText || '').trim().split('\n')[0].slice(0, 140), (card.innerText || '').replace(/\s+/g, ' ').slice(0, 300)]; })""")
            for href, title, card in items:
                if re.search(link_rx, href) and title and href not in seen:
                    seen[href] = (title, card)
        except Exception as e:
            print(f"  ! {company} {u[:60]}: {e!s:.80}", file=sys.stderr)
        nap()
    cand = [(h, t, c) for h, (t, c) in seen.items() if ENG.search(t) and not SKIP.search(t)][:max_detail]
    print(f"  {company}: links {len(seen)}, candidates {len(cand)}", file=sys.stderr)
    out = []
    for href, title, card in cand:
        jd = ""
        try:
            pg.goto(href, wait_until="domcontentloaded", timeout=40000); pg.wait_for_timeout(2500)
            jd = (pg.inner_text("main") if pg.locator("main").count() else pg.inner_text("body"))[:20000]
        except Exception:
            pass
        loc = card.replace(title, "", 1)[:160]
        out.append(dict(company=company, title=title, location=loc, url=href, posted="", etype="", jd=jd, ats="browser"))
        nap(1.5, 3)
    pg.close()
    return out


Q = ["software engineer", "machine learning", "new grad", "intern"]


BROWSER = None

SOURCES = {
    "meta": meta,
    "tiktok": lambda c: bytedance_family(c, "TikTok", "https://lifeattiktok.com/search?keyword=", "https://lifeattiktok.com/search/{id}"),
    "bytedance": lambda c: bytedance_family(c, "ByteDance", "https://joinbytedance.com/search?keyword=", "https://joinbytedance.com/search/{id}"),
    "usds": lambda c: bytedance_family(c, "TikTok USDS", "https://careers.tiktokusds.com/usds/?keywords=", "https://careers.tiktokusds.com/usds/position/{id}/detail"),
    "uber": lambda c: dom_site(c, "Uber", [f"https://jobs.uber.com/en/jobs/?query={q.replace(' ', '+')}" for q in Q], r"/jobs/\d+|/careers/list/\d+"),
    "expedia": lambda c: dom_site(c, "Expedia", [f"https://careers.expediagroup.com/jobs/?keyword={q.replace(' ', '+')}&location=United+States" for q in Q], r"careers\.expediagroup\.com/job/[^/]+/"),
    "nutanix": lambda c: dom_site(c, "Nutanix", [f"https://careers.nutanix.com/en/jobs/?search={q.replace(' ', '+')}" for q in Q], r"/en/jobs/\d+"),
    "ea": lambda c: dom_site(c, "EA", [f"https://jobs.ea.com/en_US/careers/SearchJobs/{q.replace(' ', '%20')}?jobRecordsPerPage=100" for q in Q], r"/JobDetail/"),
    "tesla": lambda c: dom_site(c, "Tesla", [f"https://www.tesla.com/careers/search/?query={q.replace(' ', '%20')}&site=US" for q in Q], r"/careers/search/job/"),
    "walmart": lambda c: dom_site(c, "Walmart", [f"https://careers.walmart.com/us/en/results?q={q.replace(' ', '%20')}" for q in Q], r"/jobs/"),
}


def main():
    sys.stdout.reconfigure(line_buffering=True)
    names = sys.argv[1:] or list(SOURCES)
    with sync_playwright() as p:
        global BROWSER
        browser, ctx, _ = attach(p)
        BROWSER = browser
        res = []
        for n in names:
            try:
                res += SOURCES[n](ctx)
            except Exception as e:
                print(f"  ! {n}: {e}", file=sys.stderr)
    f = DATA / f"browser_jobs_{dt.date.today():%Y%m%d}.json"
    old = json.loads(f.read_text()) if f.exists() else []
    fresh = {j["company"] for j in res}
    res = [j for j in old if j.get("company") not in fresh] + res   # 只替换本次重抓的公司
    f.write_text(json.dumps(res, ensure_ascii=False, indent=1))
    print(f"{len(res)} jobs -> {f}")


if __name__ == "__main__":
    main()
