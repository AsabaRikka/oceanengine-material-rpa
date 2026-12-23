"""Offline Chrome stress run for real pagination, checkbox clicks and selection checks."""
from concurrent.futures import ThreadPoolExecutor
from time import perf_counter
from pathlib import Path
import sys
import json
import threading
import psutil
from playwright.sync_api import sync_playwright
from src.features.boost.video_picker import VideoPicker, batches
from src.features.boost.boost_flow import BoostFlow

HTML = """<meta charset=utf-8>
<div class=ovui-drawer><div class=ovui-drawer__header>新建素材起量调控任务</div>
<div id=count>已添加：0/100</div><div class=create-product-add-group-list id=added></div>
<button onclick="pick.hidden=false">添加项目已选素材</button></div>
<div class=ovui-drawer hidden id=pick><div class=ovui-drawer__header>添加素材</div>
<div class=ovui-tabs__tab--active>视频</div>
<div class=table-cascader-right><div class=oc-selected-panel-title-left id=num>已选(0/100)</div><div id=ids></div></div>
<div class=ovui-pagination><span id=total></span><input value="100条/页"><ul id=pages></ul></div>
<div class=table-container-main><table><thead><tr><th onclick="bulk()"><input type=checkbox></th></tr></thead><tbody id=rows></tbody></table></div>
<div class=oc-drawer-footer><button onclick="added.innerHTML=ids.innerHTML;count.innerText='已添加：'+chosen.size+'/100';pick.remove()">确定</button></div></div>
<script>
let chosen=new Set(), current=1, n=TOTAL, turns=0;
total.innerText='共 '+n+' 条记录';
function draw(k){
  current=k; rows.innerHTML='';
  for(let i=100*(k-1)+1;i<=Math.min(k*100,n);i++)
    rows.insertAdjacentHTML('beforeend','<tr><td onclick="toggle('+i+',this)"><input type=checkbox '+(i%8===0?'disabled':'')+'></td><td>素材ID：'+i+'</td></tr>');
}
function go(k){
  turns++;
  for(let el of pages.children)el.classList.toggle('ovui-page-turner__item--active',el.innerText==k);
  setTimeout(()=>draw(k),DELAY);
}
function paint(){
  num.innerText='已选('+chosen.size+'/100)';
  ids.innerHTML=Array.from(chosen,i=>'<span>ID：'+i+'</span>').join('');
}
function toggle(i,td){
  if(i%8===0)return;
  if(chosen.has(i))chosen.delete(i);else if(chosen.size<100)chosen.add(i);
  td.firstChild.checked=chosen.has(i);paint()
}
function bulk(){
  for(let td of rows.querySelectorAll('td:first-child'))if(!td.firstChild.disabled&&chosen.size<100)td.click()
}
for(let i=1;i<=Math.ceil(n/100);i++)pages.insertAdjacentHTML('beforeend','<li class="ovui-page-turner__item" onclick="go('+i+')">'+i+'</li>');
pages.firstChild.classList.add('ovui-page-turner__item--active');draw(1);
</script>"""

def worker(index):
    with sync_playwright() as pw:
        b=pw.chromium.launch(channel="chrome",headless=True)
        ctx=b.new_context(offline=True)
        start=perf_counter()
        for account in range(repeats):
            p=ctx.new_page()
            seen=set()
            def open_page():
                p.goto("about:blank")
                p.set_content(HTML.replace("TOTAL",str(total)).replace("DELAY",str(delay)))
                return VideoPicker(BoostFlow(p,lambda:None,lambda _:None))
            picker=open_page()
            snapshot=picker.snapshot()
            for j,group in enumerate(batches(snapshot)):
                if j:
                    picker=open_page()
                selected=picker.add(group,snapshot)
                assert selected.isdisjoint(seen) and selected==set.union(*group.values())
                seen.update(selected)
                print(json.dumps(dict(worker=index,account=account,batch=j+1,count=len(selected),
                     elapsed=round(perf_counter()-start,2),turns=p.evaluate("turns"),tabs=len(ctx.pages))),flush=True)
            assert seen=={str(i) for i in range(1,total+1) if i%8}
            p.close()
            assert not ctx.pages
        b.close()


def monitor(done):
    root=psutil.Process()
    while not done.wait(5):
        mb=0
        for child in [root]+root.children(recursive=True):
            try:
                mb+=child.memory_info().rss
            except psutil.NoSuchProcess:
                continue
        print(json.dumps(dict(rss_mb=round(mb/2**20),elapsed=round(perf_counter()-start,1))),flush=True)


if __name__=="__main__":
    workers,repeats,total,delay=map(int,sys.argv[1:])
    start=perf_counter()
    done=threading.Event()
    threading.Thread(target=monitor,args=(done,),daemon=True).start()
    with ThreadPoolExecutor(workers) as pool:
        list(pool.map(worker,range(workers)))
    done.set()
    print(json.dumps(dict(completed=workers*repeats,seconds=round(perf_counter()-start,2))))
