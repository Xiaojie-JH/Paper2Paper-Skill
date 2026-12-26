# Paper2Paper-Skill

> **跨领域通用的“实证对照学习式”中文学术论文多轮成稿与修改 Agent Skill（Learn-from-Exemplars）**

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)
[![Format: Agent Skill](https://img.shields.io/badge/Agent%20Skill-SKILL.md-green.svg)](./SKILL.md)

---

## 为什么做这个 Skill？

大多数论文写作提示词或 Skill 都是**把某种固定写作套路写死成模板**（例如写死引言几段、摘要几百字、必须附带几张表）。一旦换学科、换目标期刊，固定模板往往格格不入，还会产生浓重的“AI 模板腔”和“防御性堆砌”。

`Paper2Paper-Skill`（技能 ID：`paper2paper-skill`）的核心完全相反——它是一套**双层驱动的学习式写作引擎**：

1. **第一层（核心活引擎）：实证对照学习引擎（Learn-from-Exemplars）**  
   换到任何新研究领域、任何目标中文期刊，结构怎么搭、字数写多少、保留哪些统计检验、每节怎么起笔/嵌数/转折、表格列哪些字段、图怎么画、引用怎么分布——**全部不预先写死**，而是现场检索目标期刊及同级中文顶刊的**“同研究内容/同方法 + 同章节所处位置”**零省略真原文、真原表、真原图，通过横向拆解、择优选样与 **【实刊完整原样 ↔ 本研究数据/原稿 ↔ 择优仿写新稿】三方对照** 活学活用。
2. **第二层（个人细节护栏）：防踩坑与审美校准层**  
   在向实刊学习模仿的同时，内置从多轮实战沉淀下来的硬性纪律：
   - **反偷懒纪律**：凡提及“已刊一致”必须亮出处与零省略原样对照（≥3–5 篇，本地不足则联网检索中文实刊存本地）；每轮输出必附**防遗忘自检**；所有图文修改须经作者确认/预览后再按文本锚点写入唯一 `.docx`；
   - **反防御四问审查**（同时覆盖正文、表格、图件与图注）：坚决清除“只防质疑不推论证”的冗余检验/附表/图元素、预先辩解与自我设限词、后期修改留下的突兀“补丁痕”以及跨文献胡套的未实测机理词；
   - **四级文字优先级（防润色打架）**：`① 语义与实证边界 100% 保真` > `② 保通顺大气、绝不为改而改` > `③ 长短句节奏力度 + 去 AI 腔/直译腔/生造词` > `④ 正文尽量零分号、极简括号`；
   - **六维代码级自动化终检**：数值一致、旧值旧词零残留、术语统一且保护参考文献原题名、拉丁名/统计符/原生 OMML 公式、底层 XML 清理与 0.00% 拉伸嵌图、底线逻辑硬伤复核。

---

## 全流程架构（6 轮 + 2 个大确认节点 + 2 处轻量选样点）

```mermaid
flowchart TD
    IN["输入：新研究数据分析结果 + 目标期刊 + 中文实刊语料库"] --> R1

    subgraph P1["阶段一：定活标尺、照实刊学选材"]
        R1["Round 1：源数据三重体检 + 实刊动态量化标尺 + 对照实刊定选材蓝图"]
        G1{"⏸️ 确认节点 1\n拍板主线、指标/检验砍留与图表分工"}
        R1 --> G1
    end

    subgraph P2["阶段二：同内容同位置三方对照学习起草（倒序推进）"]
        R2["Round 2：2 结果 → 3 讨论\n📌 选样点 1：2.1 结果首节 & 3.1 讨论框架\n呈 3~5 篇零省略实刊原文供亲手选样，其余自动连跑"]
        R3["Round 3：4 结论 → 1 方法 → 引言 → 标题/中英文摘要\n📌 选样点 2：摘要首句全量中文实刊逐篇仿写比选"]
        G2{"⏸️ 确认节点 2\n审阅完整初定稿（附实刊参照+五维体检）+ 逐表逐图方案"}
        R2 --> R3 --> G2
    end

    subgraph P3["阶段三：真表真图对标、双层验真与锁版定稿（自动连跑）"]
        R4["Round 4：对照已刊原表/真图重构三线表与双版 600 DPI 矢量图\n（AI 读图自检 + 预览确认 + 0.00% 拉伸嵌入）"]
        R5["Round 5：实刊引用生态优化 + API/PDF 原文双层验真 + 四级优先级终极润色"]
        R6["Round 6：按锚点安全写回唯一 .docx + 六维代码终检至 0 错 + 全稿转黑锁版"]
        R4 --> R5 --> R6
    end

    G1 -->|"确认通过"| R2
    G2 -->|"确认通过"| R4
    R6 --> OUT["交付：可投稿定稿 .docx + 冻结备份 + 锁版核验单"]
    OUT -.->|"若遇导师/数据变更"| RW["附：返工穿透闭环\n方法学把关 → 重算重绘 → 零残留穿透同步"]
    RW -.-> OUT
```

---

## 目录结构

```text
Paper2Paper-Skill/
├── SKILL.md                                  # 主技能入口（含 YAML frontmatter 与 6 轮流程）
├── references/
│   ├── learning-and-writing-rules.md         # 三方对照学习法、内容选取、反防御四问与四级文字铁律
│   └── tables-figures-qa-protocol.md         # 真表/真图对标、文献双层验真、六维终检与返工转接协议
├── README.md                                 # 项目说明与安装使用指南
└── LICENSE                                   # MIT License
```

---

## 安装方式（多平台通用）

本 Skill 遵循标准 `SKILL.md` 渐进式披露目录规范，兼容 **Antigravity**、**Claude Code**、**Cursor**、**Codex** 等主流 Agent 平台。

### 1. Antigravity（推荐全局安装，跨项目通用）
将本仓库目录复制到全局技能目录：
- **Windows**：`%USERPROFILE%\.gemini\config\skills\paper2paper-skill\`
- **macOS / Linux**：`~/.gemini/config/skills/paper2paper-skill/`

或仅针对单个项目放在工作区根目录下：`.agents/skills/paper2paper-skill/`。

### 2. Claude Code
将本仓库目录复制到：
- 全局：`~/.claude/skills/paper2paper-skill/`
- 或单项目：`.claude/skills/paper2paper-skill/`

### 3. 其他支持 `.skill` 导入的工具
直接下载 GitHub Releases 中的 `Paper2Paper-Skill.skill` 或 `Paper2Paper-Skill.zip` 解压/导入即可。

---

## 快速上手：新研究一键启动提示词

在任意新研究领域完成数据分析后，发送以下提示词即可自动唤醒 `paper2paper-skill`：

```text
请严格调用 `paper2paper-skill`（Paper2Paper-Skill）技能，从我的新研究数据分析结果出发，完成内容选取、同内容同位置中文实刊三方对照学习、图表对标重构、文献双层验真、反防御润色直至可投稿 Word 定稿。

【项目输入】
1. 研究主题/初步题目：【填写】
2. 源数据表、统计分析结果与脚本目录：【填写路径】
3. 目标投稿期刊：【填写期刊名】（官方模板/须知路径：【如有则填，无则联网核查】）
4. 已刊中文实刊语料库目录：【如有则填路径；若不足 15 篇，请先按同研究内容/同方法联网检索高质量中文实刊全文保存到本地】
5. 唯一主工作稿输出路径：【填写 .docx 路径】
```

---

## 可选协同技能（非必须，装了效果更佳）

本技能已内置全部核心细则，可独立运行；若你的环境中同时安装了以下技能，Round 5 会自动协同调用：
- `humanizer-zh`（去除中文 AI 模板腔与空话）
- `stylish-academic-writing`（强化学术动词与长短句节奏）
- `anti-defensive-writing`（反防御性写作深度审查）
- `nature-ref-verifier`（多源 API 参考文献逐字段交叉验真）

---


---

## 支持作者（Buy Me a Coffee）

如果 `Paper2Paper-Skill` 帮你少走了弯路、顺利推进了论文写作或投稿，欢迎点个 **Star ⭐** 让更多人看到；也欢迎随缘请作者喝杯咖啡 ☕

<table>
  <tr>
    <td align="center">
      <img src="./assets/wechat-reward.png" width="220" alt="微信赞赏码"/><br/>
      <sub>微信赞赏</sub>
    </td>
  </tr>
</table>

## License

本项目采用 [MIT License](./LICENSE) 开源，欢迎自由使用、修改与二次分发。
