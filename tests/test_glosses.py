# Direct tests of dbt/glosses.py
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from dbt import glosses

fails = 0
def check(name, ok, detail=""):
    global fails
    print(("  ok  " if ok else "  FAIL ") + name + ("" if ok else f"  {detail}"))
    fails += 0 if ok else 1

comparative = {"tokens": {"l1": ["Tolo", "vo-"], "l2": ["Rora", "pa-"]}, "glosses": ["day", "ST"], "confirmed": True}
plain = {"tokens": ["Rora", "a", "rora"], "glosses": ["day", "", "day"]}
stores = [("t1", "", {"s1": comparative}), ("t2", "l2", {"a": plain, "b": {"tokens": ["x"], "glosses": []}, "c": "junk"})]

cols = list(glosses.columns(comparative, ""))
check("a column gives one row for each language that has a form", cols == [(0, "l1", "Tolo", "day"), (0, "l2", "Rora", "day"), (1, "l1", "vo-", "ST"), (1, "l2", "pa-", "ST")], str(cols))
check("a plain list of tokens belongs to the text's language, an empty gloss is skipped",
      list(glosses.columns(plain, "l2")) == [(0, "l2", "Rora", "day"), (2, "l2", "rora", "day")])
check("an entry that is not a gloss is ignored", list(glosses.columns("junk", "l2")) == [] and list(glosses.columns({"tokens": 3}, "x")) == [])

groups = {(g["lang"], g["form"], g["gloss"]): g for g in glosses.tally(stores)}
rora = groups[("l2", "Rora", "day")]
check("a form is counted case-blind, under its commonest spelling", rora["n"] == 3 and rora["form"] == "Rora", str(rora))
check("the places are listed once each", rora["at"] == [["t1", "s1"], ["t2", "a"]], str(rora["at"]))
check("a form of another language is a group of its own", ("l1", "Tolo", "day") in groups)
check("places stop at the limit", len(glosses.tally([("t", "x", {str(i): {"tokens": ["w"], "glosses": ["g"]} for i in range(50)})], max_places=5)[0]["at"]) == 5)

e = {"tokens": {"l1": ["Tolo", "vo-"], "l2": ["Rora", "pa-"]}, "glosses": ["day", "ST"]}
check("a gloss changed on one form", glosses.replace(e, "", "l2", "rora", "day", "light") == 1 and e["glosses"] == ["light", "ST"], str(e))
e = {"tokens": {"l1": ["Tolo", "vo-"], "l2": ["Rora", "pa-"]}, "glosses": ["day", "ST"]}
check("another form is left alone", glosses.replace(e, "", "l2", "pa-", "day", "light") == 0 and e["glosses"] == ["day", "ST"])
check("a gloss changed wherever it stands in a language", glosses.replace(e, "", "l1", None, "ST", "STT") == 1 and e["glosses"] == ["day", "STT"])
e2 = {"tokens": ["a", "b", "c"], "glosses": ["x", "y", "x"]}
check("a gloss changed in every language", glosses.replace(e2, "l2", None, None, "x", "z") == 2 and e2["glosses"] == ["z", "y", "z"])
check("a language that has no such form changes nothing", glosses.replace(e2, "l2", "l3", None, "z", "q") == 0 and e2["glosses"] == ["z", "y", "z"])
check("the confirmation stays", glosses.replace(comparative, "", None, None, "ST", "STT") == 1 and comparative["confirmed"] is True)

punct = {"tokens": ["\u2018rora\u2019,", "rora:", "-rora"], "glosses": ["day", "day", "day"]}
group = glosses.tally([("t3", "l2", {"p": punct})])
check("punctuation and quotation marks around a form do not make another form", len(group) == 1 and group[0]["n"] == 3, str(group))
check("a gloss changed on a form reaches its spellings with punctuation", glosses.replace(punct, "l2", "l2", "rora", "day", "light") == 3 and punct["glosses"] == ["light"] * 3, str(punct))
check("what is inside a form stays", glosses.form_key("a-b") != glosses.form_key("ab") and glosses.form_key("\u2018x\u2019:") == "x")

print(f"\n{fails} failed" if fails else "\nall passed")
sys.exit(1 if fails else 0)
