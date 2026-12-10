"""Build the offline documentation reader; Markdown remains the source."""
from pathlib import Path
import hashlib
import html
import re

from markdown_it import MarkdownIt

ROOT = Path(__file__).resolve().parent
SOURCES = ["README", "handoff", "01-setup", "02-identity-data"]
md = MarkdownIt("commonmark", {"html": False}).enable("table")
sections, navigation = [], []
source_digest = hashlib.sha256()
overview_source = (ROOT / "project-overview.md").read_text(encoding="utf-8")
source_digest.update(overview_source.encode())
overview_tokens = md.parse(overview_source)
overview_navigation = []
for index, token in enumerate(overview_tokens):
    if token.type == "heading_open" and token.tag == "h2":
        anchor = f"overview-part-{len(overview_navigation) + 1}"
        token.attrSet("id", anchor)
        title = re.sub(r"^\d+\.\s*", "", overview_tokens[index + 1].content)
        overview_navigation.append(f'<li><a href="#{anchor}">{html.escape(title)}</a></li>')
overview_html = '<p>按六部分阅读：</p><ol>' + "".join(overview_navigation) + '</ol>'
overview_html += md.renderer.render(overview_tokens, md.options, {})
overview_html = re.sub(r"<table>(.*?)</table>", r'<div class="table-wrap" tabindex="0"><table>\1</table></div>', overview_html, flags=re.S)

frontend_source = (ROOT / "frontend-design.md").read_text(encoding="utf-8")
source_digest.update(frontend_source.encode())
frontend_html = md.render(frontend_source)
frontend_html = re.sub(r"<table>(.*?)</table>", r'<div class="table-wrap" tabindex="0"><table>\1</table></div>', frontend_html, flags=re.S)

for name in SOURCES:
    source = (ROOT / f"{name}.md").read_text(encoding="utf-8")
    source_digest.update(source.encode())
    tokens = md.parse(source)
    headings = []
    count = 0
    for index, token in enumerate(tokens):
        if token.type == "heading_open":
            count += 1
            anchor = name if count == 1 else f"{name}-{count}"
            token.attrSet("id", anchor)
            title = tokens[index + 1].content
            if token.tag in ("h1", "h2"):
                headings.append((token.tag, anchor, title))
        if token.children:
            for child in token.children:
                if child.type == "link_open":
                    href = child.attrGet("href") or ""
                    target = href.removesuffix(".md")
                    if target in SOURCES:
                        child.attrSet("href", "#" + target)
                    elif href.startswith("https://"):
                        child.attrSet("rel", "noreferrer noopener")
    body = md.renderer.render(tokens, md.options, {})
    body = re.sub(r"<table>(.*?)</table>", r'<div class="table-wrap" tabindex="0"><table>\1</table></div>', body, flags=re.S)
    # Chapter-sized searchable sections keep results readable.
    parts = re.split(r'(?=<h2 id=")', body)
    sections.append(f'<article data-document="{name}">' + "".join('<section class="chapter">' + part + '</section>' for part in parts) + '</article>')
    navigation.append('<div class="nav-group">')
    for tag, anchor, title in headings:
        navigation.append(f'<a class="nav-{tag}" href="#{anchor}">{html.escape(title)}</a>')
    navigation.append('</div>')

CSS = """
:root{color-scheme:light;--blue:#215bc1;--ink:#202b3d;--muted:#64748b;--line:#e1e6ee;--paper:#fff;--bg:#f6f8fb}
*{box-sizing:border-box}html{scroll-padding-top:88px}body{margin:0;overflow-wrap:anywhere;background:var(--bg);color:var(--ink);font:15px/1.85 system-ui,'Microsoft YaHei',sans-serif}a{color:var(--blue);text-decoration:none}a:hover{text-decoration:underline}button,input{font:inherit}button{cursor:pointer;background:white;border:1px solid var(--line);border-radius:6px;padding:6px 12px;color:var(--ink)}button:hover{background:#edf3ff}a:focus-visible,button:focus-visible,input:focus-visible{outline:3px solid #8cb4ff;outline-offset:2px}
header{height:64px;position:sticky;top:0;z-index:5;background:#ffffffef;border-bottom:1px solid var(--line);display:flex;align-items:center;gap:20px;padding:0 24px;backdrop-filter:blur(8px)}.brand{font-weight:750;font-size:19px;white-space:nowrap}.brand span{font-weight:400;font-size:13px;color:var(--muted);margin-left:12px}.search{position:relative;max-width:440px;flex:1;margin-left:auto}.search svg{position:absolute;left:11px;top:11px;width:18px;height:18px;color:var(--muted)}#search{width:100%;height:40px;border:1px solid var(--line);border-radius:6px;padding:7px 35px;background:#f8fafc}#clear{position:absolute;right:3px;top:4px;border:0;background:transparent;padding:0 8px;font-size:20px}#menu{display:none}.layout{display:grid;grid-template-columns:286px minmax(0,1fr);max-width:1600px;margin:auto}aside{position:sticky;top:64px;height:calc(100vh - 64px);overflow:auto;padding:22px 18px;border-right:1px solid var(--line);background:var(--bg)}.nav-group{margin-bottom:18px}nav a{display:block;padding:6px 10px;line-height:1.5;border-radius:5px;font-size:13px;color:#526174}.nav-h1{font-weight:700;color:var(--ink);margin-bottom:5px}.nav-h2{margin-left:8px}nav a.active{background:#e6efff;color:#174a9a}main{min-width:0;padding:32px 48px 80px;max-width:1100px}.intro{border-bottom:1px solid var(--line);padding-bottom:22px;margin-bottom:28px}.eyebrow{color:var(--blue);font-size:12px;letter-spacing:.08em;font-weight:700}.intro h1{font-size:30px;margin:6px 0}.intro p{margin:6px 0;color:var(--muted)}.meta{display:flex;gap:10px;flex-wrap:wrap;margin-top:14px}.meta span{background:#eaf0f8;color:#465b77;font-size:12px;padding:2px 9px;border-radius:4px}article{margin-bottom:60px}article>section:first-child h1{font-size:25px;line-height:1.5}h2{font-size:22px;margin:38px 0 18px;line-height:1.5;border-bottom:1px solid var(--line);padding-bottom:12px}h3{font-size:17px;margin:26px 0 10px;color:#243e65}p{margin:12px 0}li{margin:6px 0}strong{font-weight:650}code{font-family:Consolas,monospace;font-size:.9em;background:#eaf0f7;border-radius:3px;padding:2px 4px;overflow-wrap:anywhere}pre{background:#142237;color:#e7efff;padding:22px;border-radius:8px;overflow:auto;line-height:1.65;font-size:13px;position:relative}pre code{background:none;color:inherit;padding:0;overflow-wrap:normal}pre .copy{position:absolute;right:8px;top:8px;background:#283a53;color:white;border-color:#4b607e;font-size:11px;padding:2px 8px}.table-wrap{overflow:auto;margin:18px 0;border:1px solid var(--line);border-radius:7px;background:white}table{border-collapse:collapse;width:100%;font-size:13px;line-height:1.7;min-width:520px}th{text-align:left;background:#edf2f8;color:#344761;font-weight:650}td,th{padding:11px 13px;border-bottom:1px solid var(--line);vertical-align:top}tr:last-child td{border-bottom:0}td:first-child{font-weight:550}blockquote{margin:16px 0;border-left:3px solid var(--blue);padding:1px 18px;color:var(--muted)}#search-status{font-size:13px;color:var(--muted);margin:0 0 15px}#empty{padding:35px;background:white;border:1px solid var(--line);border-radius:8px}footer{font-size:12px;color:var(--muted);border-top:1px solid var(--line);padding-top:20px;overflow-wrap:anywhere}.skip{position:absolute;left:10px;top:-60px;z-index:10;background:white;padding:8px}.skip:focus{top:5px}[hidden]{display:none!important}details{margin:16px 0;padding:12px 16px;border:1px solid var(--line);border-radius:6px;background:white}summary{cursor:pointer;color:var(--blue);font-weight:600}details h1{font-size:24px}details h2{font-size:20px}.pager{display:flex;justify-content:space-between;align-items:center;gap:12px;margin:35px 0}.nav-label{font-size:11px;color:var(--muted);padding:0 10px 12px;letter-spacing:.12em}#top{position:fixed;right:20px;bottom:20px;box-shadow:0 3px 12px #18294412}
@media(min-width:1700px){main{max-width:1180px}}@media(max-width:1050px){main{padding:25px}.layout{grid-template-columns:250px minmax(0,1fr)}.brand span{display:none}}
@media(max-width:760px){header{height:auto;min-height:64px;padding:12px 16px;gap:10px;flex-wrap:wrap}.brand{font-size:17px}.search{order:4;flex-basis:100%;max-width:none}#menu{display:block;margin-left:auto}header>#print{display:none}.layout{display:block}aside{display:none;position:fixed;top:116px;left:0;bottom:0;height:auto;width:85vw;z-index:6;box-shadow:8px 0 24px #20345322}body.menu-open aside{display:block}main{padding:24px 16px 60px}.intro h1{font-size:25px}h2{font-size:21px}button{min-height:40px}#clear{min-height:30px}html{scroll-padding-top:140px}#top{font-size:12px;right:12px;bottom:12px}}
@media print{header,aside,#search-status,#empty,#top,.copy,.pager{display:none!important}.layout{display:block}main{padding:0;max-width:none}.chapter[hidden],article[hidden]{display:block!important}body{background:white;font-size:11pt}h2,h3{break-after:avoid}pre{white-space:pre-wrap;color:black;background:#f2f2f2;break-inside:avoid}.table-wrap{overflow:visible}table{min-width:0}td,th{padding:6px}a{color:inherit}article{break-before:page}.intro{border:0}}
"""
JS = """
const search=document.querySelector('#search'),status=document.querySelector('#search-status'),overview=document.querySelector('#project-overview');
const chapters=[...document.querySelectorAll('.chapter')],articles=[...document.querySelectorAll('article')],links=[...document.querySelectorAll('nav a')];
const texts=chapters.map(x=>x.textContent.toLowerCase());let current=0;
function filter(){const q=search.value.trim().toLowerCase(),terms=q.split(/\\s+/).filter(Boolean),readingOverview=overview.open&&!q;let count=0;chapters.forEach((el,i)=>{el.hidden=!!q&&!terms.every(t=>texts[i].includes(t));if(!el.hidden)count++});articles.forEach((el,i)=>el.hidden=q?![...el.children].some(x=>!x.hidden):i!==current);status.textContent=q?'找到 '+count+' 个相关小段':(readingOverview?'当前阅读完整项目方案；下方为尚待补齐的开发教程':'当前：第 '+(current+1)+' 部分 · '+(articles[current]?.querySelector('h1')?.textContent||'项目文档'));document.querySelector('#empty').hidden=!q||count!==0;document.querySelector('#clear').hidden=!q;links.forEach(link=>{const el=document.getElementById(link.hash.slice(1));const article=el?.closest('article');link.hidden=link.classList.contains('nav-h2')&&(readingOverview|| (q?!!el?.closest('.chapter')?.hidden:article!==articles[current]));link.classList.toggle('active',link.classList.contains('nav-overview')?readingOverview:!readingOverview&&link.classList.contains('nav-h1')&&article===articles[current])});document.querySelector('#previous').disabled=current===0;document.querySelector('#next').disabled=current===articles.length-1;document.querySelector('#part-count').textContent=(current+1)+' / '+articles.length;document.querySelector('.pager').hidden=!!q||articles.length<2}
function followHash(){const id=decodeURIComponent(location.hash.slice(1));const target=document.getElementById(id);const targetOverview=target?.closest('#project-overview');if(targetOverview){targetOverview.open=true;requestAnimationFrame(()=>target.scrollIntoView())}const index=articles.indexOf(target?.closest('article'));if(index>=0){overview.open=false;current=index;search.value='';filter();requestAnimationFrame(()=>target.scrollIntoView())}else filter()}
overview.addEventListener('toggle',filter);search.addEventListener('input',()=>{if(search.value.trim())overview.open=false;filter()});document.querySelector('#clear').onclick=()=>{search.value='';filter();search.focus()};
document.querySelector('#menu').onclick=()=>{const open=document.body.classList.toggle('menu-open');document.querySelector('#menu').setAttribute('aria-expanded',String(open))};
document.querySelector('#print').onclick=()=>window.print();document.querySelector('#top').onclick=()=>window.scrollTo({top:0,behavior:'smooth'});
document.querySelector('#previous').onclick=()=>{if(current>0)location.hash=articles[current-1].dataset.document};document.querySelector('#next').onclick=()=>{if(current<articles.length-1)location.hash=articles[current+1].dataset.document};
document.addEventListener('keydown',e=>{if((e.ctrlKey||e.metaKey)&&e.key==='k'){e.preventDefault();search.focus()}if(e.key==='Escape'){document.body.classList.remove('menu-open');document.querySelector('#menu').setAttribute('aria-expanded','false');if(document.activeElement===search){search.value='';filter()}}});
document.addEventListener('click',e=>{const a=e.target.closest('a[href^="#"]');if(!a)return;const target=document.getElementById(decodeURIComponent(a.hash.slice(1)));const index=articles.indexOf(target?.closest('article'));if(index>=0){current=index;search.value='';filter()}if(a.closest('nav')){document.body.classList.remove('menu-open');document.querySelector('#menu').setAttribute('aria-expanded','false')}});
window.addEventListener('hashchange',followHash);
document.querySelectorAll('pre').forEach(pre=>{const button=document.createElement('button');button.textContent='复制';button.className='copy';button.setAttribute('aria-label','复制代码示例');button.onclick=async()=>{const text=pre.querySelector('code').textContent;try{await navigator.clipboard.writeText(text);button.textContent='已复制'}catch{const area=document.createElement('textarea');area.value=text;document.body.append(area);area.select();const ok=document.execCommand('copy');area.remove();button.textContent=ok?'已复制':'请手动选中复制'}setTimeout(()=>button.textContent='复制',2000)};pre.append(button)});
followHash();
"""

page = '''<!doctype html><html lang="zh-CN"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="description" content="DataPilot 六段手写教程，从依赖管理到前后端、AI和部署"><title>DataPilot · 从零开发</title><style>''' + CSS + '''</style></head><body><a class="skip" href="#content">跳到正文</a><header><a class="brand" href="#content">DataPilot<span>从零开发</span></a><div class="search"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/></svg><input id="search" type="search" aria-label="搜索已写教程" placeholder="搜索开发教程…  Ctrl K"><button id="clear" aria-label="清空搜索" hidden>×</button></div><button id="menu" aria-controls="toc" aria-expanded="false">目录</button><button id="print">打印 / PDF</button></header><div class="layout"><aside id="toc"><div class="nav-label">运行说明 · 验收 · 学习参考</div><nav aria-label="文档目录"><div class="nav-group"><a class="nav-overview" href="#project-overview">完整项目方案 · 六部分</a></div>''' + "".join(navigation) + '''</nav></aside><main id="content"><div class="intro"><h1>DataPilot 完整项目开发</h1><p>本轮已授权完整工程重写与依赖同步。先阅读运行说明和实际验收；原编号教程保留作学习参考，完整产品目标保持不变。</p><p><a href="#project-overview">阅读完整项目方案</a> · <a href="README.md">六段路线与文件导航</a> · <a href="../USERS.md">学习分级</a> · <a href="handoff.md">当前进度</a></p><details id="project-overview"><summary>完整项目方案：产品、协作、RAG、架构、验收与交付</summary>__PROJECT_OVERVIEW__</details></div><p id="search-status" role="status" aria-live="polite"></p><div id="empty" hidden>没有找到匹配内容。试试“依赖”“锁文件”或“虚拟环境”，也可以清空搜索。</div>''' + "".join(sections) + '<div class="pager"><button id="previous">上一段</button><span id="part-count"></span><button id="next">下一段</button></div><footer>更新：2026-12-10 · Markdown 为维护源 · 内容校验：' + source_digest.hexdigest()[:16] + '''<br>实际测试与未验收项见当前进度；模拟模型不代表真实模型质量。</footer></main></div><button id="top" aria-label="返回顶部">回到顶部 ↑</button><script>''' + JS + '</script></body></html>'
page = page.replace("__PROJECT_OVERVIEW__", overview_html)
page = page.replace('<details id="project-overview">', '<details id="frontend-design"><summary>前端设计规范：排版、主题、组件、布局与严格验收</summary>' + frontend_html + '</details><details id="project-overview">')
(ROOT / "index.html").write_text(page, encoding="utf-8")
print(f"Built index.html: {len(page.encode('utf-8')):,} bytes, {len(SOURCES)} sources")
