---
name: ai-job-search
description: 全自动求职流水线——每天从 80+ 家公司的 ATS 接口拉新岗并预筛 JD、按方向选简历、派子代理填表投递、清邮箱更新状态、刷新进度看板。用户说“投简历 / 找岗 / 继续申请 / jobright / 看看邮件 / 更新进度”时用。
---

# ai-job-search

个人资料和设定都在**本机数据目录**，不在这个插件里：

```
DATA = ~/.claude/cyberchick-skills/ai-job-search/   （Claude Code 和 Codex 都用这个位置；设置了 CLAUDE_CONFIG_DIR 就在它下面；AI_JOB_SEARCH_DATA 可覆盖）
SCRIPTS = 本 SKILL.md 所在目录下的 scripts/（Claude Code 里就是 ${CLAUDE_PLUGIN_ROOT}/skills/ai-job-search/scripts）
```

第一次用：`DATA/profile.md` 不存在 → 跑 `python3 SCRIPTS/init_data.py` 生成模板，让用户填好 `profile.md`、`local.md`、`config.json` 再继续。

授权范围、看板链接、简历怎么选、方向优先级，**以 `DATA/local.md` 为准**。只有硬停项（见 `DATA/profile.md` 末尾）和外发邮件一定要停下来。

## 文件地图（先读对应的，别凭记忆）

| 文件 | 管什么 | 什么时候读 |
|---|---|---|
| `DATA/local.md` | 个人设定：授权、看板链接、简历选择、方向优先级 | **每次开始时** |
| `DATA/profile.md` | 答案库：联系方式、地址、学历、签证答法、常见题、pitch、硬停 | **每次派填表子代理前** |
| `DATA/quotas.md` | 各公司投递上限 / 冷却 / 稀缺名额 | 选岗时 |
| `DATA/ats_playbook.md` | 填表手册：通用流程、表单技巧、账号登录、各 ATS 系统、公司特例（固定 5 章） | 子代理开工前必读 |
| `DATA/watchlist.json` | 目标公司 + 已验证的 ATS slug | 加公司时 |
| `DATA/config.json` | 路径（jobdir、简历仓库、简历输出名、简历变体）+ **`filters` 筛岗偏好**：跳过的公司、直接排除的 flag、毕业年份、地点、Amazon 搜索词、方向排序 | 路径不对、筛岗结果不对时 |
| `SCRIPTS/source_jobs.py` | 拉岗 + 预筛 JD + 去重 → `<jobdir>/queue_YYYYMMDD.md/.json`。来源（watchlist 键）：`greenhouse`/`ashby`/`lever`、`workday`（`tenant|wdN|site|名`）、`eightfold`（Microsoft/Qualcomm/Netflix）、`oracle`（Oracle HCM：JPMorgan/Oracle/Dell/Honeywell）、`radancy`（Synopsys/Comcast/NetApp/Intuit）、`smartrecruiters`（ServiceNow）、`jibe`（AMD）、`linkedin`（guest 接口按公司 ID，兜底：LinkedIn/Walmart）、`bigco`（Google/Apple/IBM），以及当天 `DATA/browser_jobs_*.json`（见下行） | 每天第一步 |
| `SCRIPTS/browser_sources.py` | 要浏览器的站（Meta、TikTok/ByteDance/USDS、Uber、Expedia、Nutanix、EA、Tesla）：真 Chrome（`_browser.attach`）截获页面自己的接口或抓 DOM，写 `DATA/browser_jobs_<date>.json`，同日按公司合并。用 `DATA/.venv/bin/python` 跑，要在 source_jobs.py 之前 | 每天第一步之前 |
| `SCRIPTS/record_login.py` / `replay_login.py` / `trim_recording.py` / `sys_record.py` / `sys_replay.py` | 登录录制回放：网页级（DOM+像素块，含跨域 iframe、弹窗）和系统级（全局键鼠+AX 元素），录完 `trim_recording.py` 清首尾空白和无效操作 | 新站登录时 |
| `SCRIPTS/render_site.py` + `site_template.html` | CSV → 看板 HTML | 每批投完 |

数据：
- **`<jobdir>/applications.csv` = 唯一事实来源**。列：`id,applied_date,company,role,location,track,ats,link,status,resume,notes,last_update`；status ∈ submitted / rejected / interview / offer / skipped / blocked / queued / withdrawn；track ∈ SDE / FDE / Robotics / MLE / Research / Other。
- 看板：`render_site.py` 生成 `<jobdir>/site/index.html`。Claude Code 里用 Artifact 工具 publish（链接见 `DATA/local.md`，带 `url` 参数更新同一个链接）；没有 Artifact 的宿主（如 Codex）直接给出这个本地 HTML 的路径。

## 每日流程

1. **邮箱**（用 Gmail 连接器 / MCP 搜 `in:inbox newer_than:2d`；Claude Code 里是 Gmail MCP 的 `search_threads`；隔了几天就按 CSV 里最新 `applied_date` 往后搜）
   - 拒信 / 面试 / OA / take-home → 改 CSV 对应行的 status + last_update + notes，**在回复里高亮**，需要用户本人行动的放最前
   - 投递确认 → **先查 CSV 有没有这一行，没有就追加**（用户会自己投，CSV 缺行是常态，不能因为“找不到行”就跳过）；拒信 / 上限提示同理，缺行就补一行再标状态。LinkedIn 确认邮件的岗位名要读正文（片段里只有公司名），读不到就 role 填 `?` 并在汇报里列出。补完再归档（去掉 INBOX、UNREAD 标签）
   - 营销、招聘推送、通知类 → 直接移到垃圾箱，不用问
   - 银行 / 学校 / 签证 / 账号安全 / 个人 → 不动，提一句
2. **找岗**：`python3 SCRIPTS/source_jobs.py --days 3`（首次或隔久了用 `--days 14`）。输出三档：✅ 可直投 / ⚠️ 写了 3+ 年要看 JD / ⛔ 已排除。再补 **JobRight**（两边互补，实测重合很少）：在已登录的 `jobright.ai/jobs/recommend` 页面里用浏览器自动化工具执行 JS（Claude Code 里是 Chrome 扩展的 javascript_tool）调它的内部接口 `fetch('/swan/recommend/list/jobs?refresh=false&sortCondition=0&position=<0,20,40…>&count=20&syncRerank=false')` 翻页拿全量（页面是虚拟列表，别滚动抓 DOM）。每条的 `jobResult` 有 jobTitle / jobSeniority / employmentType / isCitizenOnly / isClearanceRequired / originalUrl；`companyResult.companyName`。只留 jobSeniority 含 Intern/New Grad/Entry 的（它 60% 是 Mid Level）。**它的 publishTime 是重新抓取时间，不是真实发布日期；H1B 标记是公司级估计，全都是 true，没区分度。** originalUrl 里出现新的 greenhouse/ashby/lever slug → `--probe` 验证后加进 `DATA/watchlist.json`。JobRight 付费 autofill 不用。结果输出不能太长（Claude Code 的 javascript_tool 返回约 1KB 就截断）→ 在页面里算好再分批取。
   用户丢过来的链接照常处理。
3. **选一批 4–5 个**：按 `DATA/local.md` 的方向优先级；查 `DATA/quotas.md`；稀缺名额只列给用户选。
4. **派填表子代理**（用较快的模型：Claude Code 里 `model: "sonnet"`，Codex 里用快速档；一次只一个，浏览器串行）——用下面的模板，**引用文件，不要把规则抄进 prompt**。
5. 子代理回来 → 核对它写进 CSV 的行 → `render_site.py` → 重新 publish 看板。
6. **汇报**：先核对当前浏览器 tab 和子代理的实际状态，不拿旧状态汇报；然后给表格（公司/岗位/状态/卡点）+「要你做的」+ 看板链接。

### 子代理 prompt 模板
```
你是填表子代理。开工前读：
- DATA/profile.md（答案库+硬停，照实答）
- DATA/ats_playbook.md（先读第 1–3 章，再看对应 ATS 和公司）
（DATA 换成实际路径）
队列：<4–5 行：公司 | 岗位 | 链接 | 用哪版简历>
规则：先读 JD，写明不给 sponsorship / 要公民或 clearance / 要 PhD → 跳过记原因。单岗卡 3 次就标 blocked 换下一个。只有看到确认页才算 submitted。每投完一个立刻追加/更新 <jobdir>/applications.csv（csv 模块写，别手拼逗号）。遇到硬停项 → 开一个独立浏览器 tab 停在那步不关，汇报里写 tab 标题。
学到新坑 → 不要自己写文件，在汇报里写清楚「做法 — 原因（公司）」，由主代理合并进 ats_playbook.md。
汇报：每岗一行 公司 | 岗位 | 状态 | 原因。
```

## 简历

- 选哪版、仓库位置：按 `DATA/local.md` 的「简历怎么选」。通用流程：`python3 src/jd.py <jd.txt> -c <公司>` → 自动选 title、生成 `src/jobs/<公司>.md`、导出 PDF，只打印一行；定制只改那个 jobs md 再跑同一命令。
- 素材只从 `src/master.md`（含 `## pool`）取，不编、不 cp 旧文件。
- 编译错误会直接报且不出 PDF，**别绕过**——以前有过简历带着一行乱码被投了十几次。
- 中文进 LaTeX 会静默丢字；中文名用拼音。Skills 栏 ≤3 行、每行 ≤8 项。改完 commit。
- **每投一个岗生成一份新的，不复用、不保存。** `src/jobs/<公司>.md` 是一次性的，按这个 JD 重新挑条目；不要翻出上次某家的 md 改两处就投。
- **目标永远是 1 页**（学术 CV 除外）。先按 JD 挑够内容，超出 1 页再压，顺序是：**先压 `gap`（行间距，如 `-8pt` → `-10pt`）等偷空间的版面参数** → 换更短的同义条目 → **删条目是最后手段**。内容是按 JD 挑出来的，不能为了排版把贴题的东西删掉。
- **专利是最低优先级。** PUBLICATIONS 段里论文永远在前、专利殿后；超页要砍时专利第一个砍。两项中国发明专利（pub-4 / pub-5）只在版面还有余量时才留。
- 出 PDF 后快速自检：页数、有没有乱码、Skills 栏行数、公司名拼写。一分钟的事，别跳过。

## 硬规则
- **诚实**：签证照 profile.md 答；不编经历、学历、技能；自由文本只用简历里有的事实和数字。
- **注册 / 登录失败的**：追加一行到 `<jobdir>/needs_signup.md`（日期|公司|岗位|链接|失败原因），CSV 标 blocked，接着投下一个。
- **确认页才算投了**。404 不等于失败（去候选人 dashboard 核实）。
- **外发邮件**：先给用户一行大纲（给谁 / 说啥 / 要啥）→ 他点头 → 再发正式版。
- **需要用户本人操作的页面**（SSO 账号选择、Apple ID、验证码、短信）：开独立 tab 停住，不在同一 tab 继续跳走。
- **子代理用较快的模型**（Claude: sonnet）；浏览器同一时刻只有一个代理。
- 一批 4–5 个。批次太大子代理会在“评估规模”上耗光预算、一个都不投。

## 自我维护（结构固定，禁止无限追加）
所有会变的东西都写进 `DATA/`，不要改插件目录里的文件（插件更新会覆盖）。只有主代理写这些文件，子代理把新经验写在汇报里。
- **`ats_playbook.md`**：固定 5 章（通用流程 / 表单技巧 / 账号登录验证码 / 各 ATS 系统 / 公司特例）。新经验**并入对应章节**：同主题已有条目就改写或替换它，没有才加一条；不新建章节、不写「新增」「补充」「日期」类标题；每条一行「做法 — 原因（公司 月-日）」；过时的直接删。
- **`local.md`**：只放个人设定，固定 6 章（授权 / 看板 / 数据 / 方向优先级 / 简历怎么选 / 其他偏好），就地改写。操作步骤不要写进来。
- **`profile.md`**：用户给的新事实（地址、学历更正）和作答口径（某道题怎么答）当轮写这里，不写进 ats_playbook.md。
- 子代理 prompt 里第二次抄同一条规则 → 那条规则该进文件了。
- **改完上面任一文件，必须跑 `python3 SCRIPTS/lint_data.py`**。不通过就合并、精简、删过时条目，直到通过；不能靠新增章节绕过。
- 撞到新配额 / 冷却 → 改 `DATA/quotas.md`，并把公司加进 `DATA/config.json` 的 `filters.skip`（写原因和到期日），到期后删掉。
- 筛岗偏好变了（地点、排除条件、毕业年份…）→ 改 `DATA/config.json` 的 `filters`，不要改脚本。
- 加目标公司 → `source_jobs.py --probe <ats>:<slug>` 验证通过再进 `DATA/watchlist.json`（Ashby 要 UA 头、不能并发，脚本已处理）。
- **Workday 公开接口** `POST https://<tenant>.<wdN>.myworkdayjobs.com/wday/cxs/<tenant>/<site>/jobs`：必须带浏览器 UA + Origin/Referer，否则全是 429；并发别超过 3。422 = site 名不对（打开公司招聘页看 URL 里 myworkdayjobs.com/ 后面那段）。Microsoft 的 pcsx 接口限流很紧，脚本里 429 会指数退避。Meta（metacareers.com）的 robots.txt 禁止未经许可的自动抓取；是否抓由使用者在本机 local.md 里自行决定（watchlist `bigco` 里列了 meta 才会抓）。
- 想把通用的 ATS 经验分享出去：去掉个人信息后，同步到插件仓库里的 `ats_playbook.md`（也要通过 `lint_data.py --seed`）。
