"""Recalculate recorded linking and retrieval metrics, without GraphDB or LLM calls."""
import csv
from pathlib import Path
from collections import defaultdict, Counter
from statistics import mean
from sklearn.metrics import average_precision_score, roc_auc_score

ROOT = Path(__file__).resolve().parents[1]
def load(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f, delimiter=";"))

rows = load(ROOT / "evaluation/model_comparison_407_pairs.csv")
keys = {(r["Task_URI"], r["Cost_URI"]) for r in rows}
assert len(rows) == len(keys) == 407
assert Counter(r["FINAL_GOLD"] for r in rows) == {"VALID":61,"INVALID":336,"UNCERTAIN":10}
for folder, prefix in [("original_EN", "Original"), ("alternative_IT", "Italian")]:
    raw = load(ROOT / "experiments" / folder / "all_task_cost_candidates.csv")
    lookup = {(r["task_uri"],r["cost_uri"]):r for r in raw}
    assert len(raw) == len(lookup) == 407 and set(lookup) == keys
    for r in rows:
        source = lookup[(r["Task_URI"],r["Cost_URI"])]
        assert float(source["similarity"]) == float(r[prefix+"_similarity"])
        assert int(source["decision"] == "DECISION: YES") == int(r[prefix+"_binary_link"])

classifiable = [r for r in rows if r["FINAL_GOLD"] != "UNCERTAIN"]
print("Expert reference:", dict(Counter(r["FINAL_GOLD"] for r in rows)))
for column in ["Original_binary_link", "Italian_binary_link", "Italian_recovered_binary_link"]:
    accepted = [r for r in rows if int(r[column])]
    tp = sum(int(r[column]) and r["FINAL_GOLD"] == "VALID" for r in classifiable)
    fp = sum(int(r[column]) and r["FINAL_GOLD"] == "INVALID" for r in classifiable)
    fn = sum(not int(r[column]) and r["FINAL_GOLD"] == "VALID" for r in classifiable)
    tn = len(classifiable)-tp-fp-fn
    print(f"\n{column}: accepted={len(accepted)}, TP={tp}, FP={fp}, FN={fn}, TN={tn}")
    print(f"Precision={tp/(tp+fp):.1%}, Recall={tp/(tp+fn):.1%}, F1={2*tp/(2*tp+fp+fn):.1%}, Accuracy={(tp+tn)/len(classifiable):.1%}")
    print(f"Candidate task coverage={len({r['Task_URI'] for r in accepted})/37:.1%}, correct task coverage={len({r['Task_URI'] for r in accepted if r['FINAL_GOLD']=='VALID'})/37:.1%}")

y = [r["FINAL_GOLD"]=="VALID" for r in classifiable]
for col in ["Original_similarity", "Italian_similarity"]:
    scores = [float(r[col]) for r in classifiable]
    groups = defaultdict(list)
    for r in classifiable: groups[r["Task_URI"]].append(r)
    aps, p1, rec3, rec5 = [], [], [], []
    for group in groups.values():
        ranked = sorted(group, key=lambda r: (-float(r[col]), r["Cost_URI"]))
        flags = [r["FINAL_GOLD"]=="VALID" for r in ranked]
        p1.append(flags[0])
        if sum(flags):
            aps.append(sum(sum(flags[:i+1])/(i+1) for i,v in enumerate(flags) if v)/sum(flags))
            rec3.append(sum(flags[:3])/sum(flags))
            rec5.append(sum(flags[:5])/sum(flags))
    print(f"\n{col}: global AP={average_precision_score(y,scores):.1%}, ROC-AUC={roc_auc_score(y,scores):.1%}")
    print(f"MAP={mean(aps):.1%}, Precision@1={mean(p1):.1%}, Recall@3={mean(rec3):.1%}, Recall@5={mean(rec5):.1%}")
