"""Direct tests of pages/leipzig.js: the standard abbreviations of the Leipzig Glossing Rules and the matcher that offers them while a gloss is typed.
The code is run by node: no page.   Run alone with:  python tests/test_leipzig.py"""
import json, subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ok = bad = 0

def check(name, got, want):
    global ok, bad
    if got == want: ok += 1
    else: bad += 1; print(f"✗ {name}\n    got : {got!r}\n    want: {want!r}")

def node(expr):
    script = "global.window = {}; require(%s); console.log(JSON.stringify(%s));" % (json.dumps(str(ROOT / "pages" / "leipzig.js")), expr)
    p = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=60)
    if p.returncode != 0: raise RuntimeError(p.stderr)
    return json.loads(p.stdout)

def sug(value, caret=None, mx=10):
    c = "undefined" if caret is None else str(caret)
    return [(i["abbr"], i["value"]) for i in node(f"window.dbtLeipzigSuggest({json.dumps(value)}, {c}, {mx}).items")]

L = node("window.DBT_LEIPZIG")
abbrs = [a for a, _ in L]
check("the Appendix has 84 standard abbreviations (1, 2, 3 and 81 letters)", len(L), 84)
check("…each once", len(set(abbrs)), 84)
check("BEN is the benefactive", dict(L)["BEN"], "Benefactive")
check("the first three are the persons", abbrs[:3], ["1", "2", "3"])
check("some from each of the three pages of the list", [a for a in ("ABL", "DEF", "DEM", "ERG", "FOC", "NMLZ", "PRF", "REL", "SBJV", "VOC", "N-") if a in abbrs], ["ABL", "DEF", "DEM", "ERG", "FOC", "NMLZ", "PRF", "REL", "SBJV", "VOC", "N-"])

check("typing b offers BEN", sug("b"), [("BEN", "BEN")])
check("…in lower or upper case", sug("B"), [("BEN", "BEN")])
check("typing the name (benef) offers the abbreviation", sug("benef"), [("BEN", "BEN")])
check("the segment after a separator is the one completed (3SG.b → 3SG.BEN)", sug("3SG.b"), [("BEN", "3SG.BEN")])
check("…after a hyphen, with what follows the caret kept (know-pf|x)", sug("know-pfx", 7), [("PFV", "know-PFV" + "x")])
check("a letter that begins no abbreviation offers nothing", sug("x"), [])
check("nothing typed since the separator offers nothing", sug("know-"), [])
check("an exact abbreviation comes first (p → P, then PASS ...)", [a for a, _ in sug("p")][:3], ["P", "PASS", "PFV"])
check("at most 10 are offered, and fewer if asked", (len(sug("p")), len(sug("p", None, 3))), (10, 3))
check("a person with its number: 1s → 1SG", sug("1s")[0], ("1SG", "1SG"))
check("…3p → 3PL, 2d → 2DU, 1incl → 1INCL", [sug("3p")[0][0], sug("2d")[0][0], sug("1incl")[0][0]], ["3PL", "2DU", "1INCL"])
check("a digit alone is the person: 1 → 1", sug("1")[0], ("1", "1"))
check("a lexical gloss is not touched when nothing matches (kn)", sug("kn"), [])
check("the legend text of an abbreviation", node("window.dbtLeipzigInfo('BEN')")["full"], "Benefactive")
check("…and nothing for one that is not in the list", node("window.dbtLeipzigInfo('XYZ')"), None)

def gh(t): return node(f"window.dbtGlossHTML({json.dumps(t)})")
check("a gloss: the capitals are small caps, the word is not", gh("know-PFV"), 'know-<span class="sc">PFV</span>')
check("…each segment of 3SG.PRF=ACC apart", gh("3SG.PRF=ACC"), '<span class="sc">3SG</span>.<span class="sc">PRF</span>=<span class="sc">ACC</span>')
check("a lower-case or capitalised word is left alone", (gh("go.down"), gh("Fabio")), ("go.down", "Fabio"))
check("digits alone are not small caps", gh("12"), "12")
check("the gloss is escaped", gh("a<b>&"), "a&lt;b&gt;&amp;")
check("nothing, and null", (gh(""), node("window.dbtGlossHTML(null)")), ("", ""))

print(f"{ok} passed, {bad} failed")
raise SystemExit(1 if bad else 0)
