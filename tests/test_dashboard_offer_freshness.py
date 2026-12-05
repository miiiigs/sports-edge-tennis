"""Verify the actual client freshness script in a deterministic JS event harness.

No live provider, browser credentials or production connection. This is a
JavaScript behavior test, not a graphical browser acceptance recording.
"""
from pathlib import Path
import shutil
import subprocess

import pytest


def test_offer_document_lease_fails_closed():
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node runtime required for client lease event harness")
    script = Path(__file__).resolve().parents[1] / "src/sports_edge_tennis/dashboard/static/offer-freshness.js"
    harness = r"""
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const source = fs.readFileSync(process.argv[1], "utf8");
function session({visible=true, online=true, age=1, navType="navigate", budget="30000"}={}) {
  const main = {hidden:true, inert:true, getAttribute(name){assert.equal(name,"data-offer-budget-ms");return budget}, setAttribute(){this.inert=true},removeAttribute(){this.inert=false}};
  const notice = {hidden:false};
  const docEvents={}, winEvents={};
  let reloads=0, callback=null, delay=null;
  const document = {
    visibilityState:visible?"visible":"hidden",
    getElementById:id=>id==="main"?main:notice,
    addEventListener:(name,fn)=>{docEvents[name]=fn}
  };
  const navigator={onLine:online};
  const window={
    addEventListener:(name,fn)=>{winEvents[name]=fn},
    location:{reload(){assert.equal(main.hidden,true);assert.equal(main.inert,true);reloads++}},
    performance:{now:()=>100+age,getEntriesByType:()=>[{type:navType,responseEnd:100}]},
    setTimeout(fn,ms){assert.ok(ms>0 && ms<=30000);delay=ms;callback=fn;return 1},
    clearTimeout(){callback=null},
  };
  vm.runInNewContext(source,{window,document,navigator});
  return {main,notice,document,navigator,winEvents,docEvents,
    show(persisted=false){winEvents.pageshow({persisted})},
    expire(){assert.ok(callback);callback()},
    reloads:()=>reloads, delay:()=>delay};
}
let s=session();
assert.equal(s.main.hidden,true);
s.show();assert.equal(s.main.hidden,false);assert.equal(s.notice.hidden,true);assert.equal(s.delay(),29899);
s.expire();assert.equal(s.main.hidden,true);assert.equal(s.notice.hidden,false);assert.equal(s.reloads(),1);
s=session();s.show();s.document.visibilityState="hidden";s.docEvents.visibilitychange();
assert.equal(s.main.hidden,true);assert.equal(s.reloads(),0);
s.document.visibilityState="visible";s.docEvents.visibilitychange();assert.equal(s.reloads(),1);
s=session();s.show();s.winEvents.pagehide();assert.equal(s.main.hidden,true);
s.show(true);assert.equal(s.reloads(),1);
s=session();s.show();s.navigator.onLine=false;s.winEvents.offline();assert.equal(s.main.hidden,true);
s.navigator.onLine=true;s.winEvents.online();assert.equal(s.reloads(),1);
s=session({online:false});s.show();assert.equal(s.main.hidden,true);assert.equal(s.reloads(),0);
s=session({age:30001});s.show();assert.equal(s.main.hidden,true);assert.equal(s.reloads(),1);
s=session({budget:"250",age:100});s.show();assert.equal(s.main.hidden,false);assert.equal(s.delay(),50);
s.expire();assert.equal(s.main.hidden,true);assert.equal(s.reloads(),1);
for (const budget of [null,""," ","invalid","0","-1","101","100"]) {
  s=session({budget});s.show();assert.equal(s.main.hidden,true);assert.equal(s.main.inert,true);assert.equal(s.notice.hidden,false);assert.equal(s.delay(),null);
}
s=session({budget:"50000"});s.show();assert.equal(s.delay(),29899);
s=session({navType:"back_forward"});s.show();assert.equal(s.main.hidden,true);assert.equal(s.reloads(),1);
s=session();s.show();s.winEvents.focus();assert.equal(s.main.hidden,true);assert.equal(s.reloads(),1);
"""
    result = subprocess.run([node, "-e", harness, str(script)], capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr


def test_offer_pages_default_hidden_and_history_excluded():
    root = Path(__file__).resolve().parents[1] / "src/sports_edge_tennis/dashboard"
    base = (root / "templates/base.html").read_text()
    assert "active_nav in ('today', 'value') and not demo_mode" in base
    assert '{% if guarded_offer_view %} hidden inert data-offer-budget-ms="{{ offer_budget_ms | default(0) }}"{% endif %}' in base
    assert '{% if guarded_offer_view %}\n  <script src="/static/offer-freshness.js">' in base
    assert "#main[hidden]" in base
    assert 'src="/static/offer-freshness.js"' in base
    assert "Enable JavaScript and reload" in base
