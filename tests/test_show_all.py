import json
import subprocess
from pathlib import Path

from tests.chrome import needs_node

SHOW_ALL_JS = Path(__file__).resolve().parent.parent / "app" / "static" / "showall.js"

HARNESS = """
function El(tag) {
  this.tag = tag; this.children = []; this.parentNode = null; this.hidden = false;
  this.textContent = ""; this.attrs = {}; this.handlers = {};
}
El.prototype.appendChild = function (c) {
  if (c.parentNode) c.parentNode.children.splice(c.parentNode.children.indexOf(c), 1);
  c.parentNode = this; this.children.push(c); return c;
};
El.prototype.insertBefore = function (c, ref) {
  if (c.parentNode) c.parentNode.children.splice(c.parentNode.children.indexOf(c), 1);
  c.parentNode = this;
  const at = ref ? this.children.indexOf(ref) : this.children.length;
  this.children.splice(at, 0, c); return c;
};
Object.defineProperty(El.prototype, "nextSibling", { get: function () {
  const sib = this.parentNode.children; return sib[sib.indexOf(this) + 1] || null;
} });
El.prototype.setAttribute = function (k, v) { this.attrs[k] = v; };
El.prototype.addEventListener = function (t, fn) { this.handlers[t] = fn; };
El.prototype.click = function () { this.handlers.click && this.handlers.click(); };
globalThis.document = { createElement: function (t) { return new El(t); } };
const S = require(%s);
const box = new El("div");
const ul = box.appendChild(new El("ul"));
function fill(n, ticked) {
  ul.children.slice().forEach(function (li) { ul.children.splice(0, 1); });
  for (let i = 1; i <= n; i++) {
    const li = new El("li"); li.id = "r" + i; li.ticked = ticked.indexOf(i) !== -1; ul.appendChild(li);
  }
  S.apply(ul, { ticked: function (li) { return li.ticked; } });
}
function shown() { return ul.children.filter(function (li) { return !li.hidden; }).map(function (li) { return li.id; }); }
function button() { return box.children[1]; }
function state() { const b = button(); return { rows: shown(), hidden: b.hidden, text: b.textContent }; }
"""


def _node(body):
    script = HARNESS % json.dumps(str(SHOW_ALL_JS)) + body
    out = subprocess.run(
        ["node", "-e", script], capture_output=True, text=True, timeout=30, check=True
    )
    return json.loads(out.stdout)


@needs_node
def test_long_list_shows_five_ticked_first_and_keeps_open_across_rerender():
    out = _node("""
const r = {};
fill(12, [7, 11]);
r.closed = state();
button().click();
r.opened = state();
fill(13, [7, 11]);
r.rerendered = state();
button().click();
r.closedAgain = state();
fill(5, []);
r.short = state();
r.buttons = box.children.length;
console.log(JSON.stringify(r));
""")
    assert out["closed"] == {
        "rows": ["r7", "r11", "r1", "r2", "r3"],
        "hidden": False,
        "text": "Show all (12)",
    }
    assert len(out["opened"]["rows"]) == 12 and out["opened"]["text"] == "Show fewer"
    assert len(out["rerendered"]["rows"]) == 13 and out["rerendered"]["text"] == "Show fewer"
    assert out["closedAgain"]["rows"] == ["r7", "r11", "r1", "r2", "r3"]
    assert out["closedAgain"]["text"] == "Show all (13)"
    assert out["short"]["rows"] == ["r1", "r2", "r3", "r4", "r5"]
    assert out["short"]["hidden"] is True
    assert out["buttons"] == 2


@needs_node
def test_row_ticked_while_open_moves_up_and_stays_visible_after_show_fewer():
    out = _node("""
const r = {};
fill(12, [7]);
button().click();
ul.children.filter(function (li) { return li.id === "r12"; })[0].ticked = true;
button().click();
r.closed = state();
console.log(JSON.stringify(r));
""")
    assert out["closed"]["rows"] == ["r7", "r12", "r1", "r2", "r3"]
    assert out["closed"]["text"] == "Show all (12)"


@needs_node
def test_more_than_five_ticked_all_show_while_closed():
    out = _node("""
const r = {};
fill(12, [2, 4, 6, 8, 10, 12, 11]);
r.closed = state();
fill(7, [1, 2, 3, 4, 5, 6, 7]);
r.allTicked = state();
console.log(JSON.stringify(r));
""")
    assert out["closed"]["rows"] == ["r2", "r4", "r6", "r8", "r10", "r11", "r12"]
    assert out["closed"]["hidden"] is False
    assert out["allTicked"]["rows"] == ["r1", "r2", "r3", "r4", "r5", "r6", "r7"]
    assert out["allTicked"]["hidden"] is True
