#!/usr/bin/env python3
"""Сборка народного словаря TeraTTS (раз в сутки в GitHub Actions).

Берёт у сборщика (Cloudflare Worker) сводку голосов и пишет common_stress.txt:
  • слово берётся, если одинаковое ударение поставили не меньше MIN_DEVICES разных установок
    из не меньше MIN_NETS разных подсетей;
  • и за это ударение — не меньше SHARE всех голосов по слову (иначе люди не согласны — слово не берём);
  • омографы (их ударение зависит от смысла, решает программа по предложению) — не берутся.
Переменные окружения: WORKER_URL, EXPORT_TOKEN, SUBMIT_URL (адрес приёма для шапки словаря).
"""
import json
import os
import sys
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import datetime, timezone

MIN_DEVICES = int(os.environ.get("MIN_DEVICES", "3"))
MIN_NETS = int(os.environ.get("MIN_NETS", "2"))
SHARE = float(os.environ.get("SHARE", "0.67"))
HOMODICT = ("https://raw.githubusercontent.com/9208499-ship-it/teratts-android/teratts/"
            "app/src/main/assets/homosolver/homodict.json")
OUT = os.environ.get("OUT", "common_stress.txt")


def get(url, token=None):
    req = urllib.request.Request(url, headers={"User-Agent": "teratts-dictionary-build"})
    if token:
        req.add_header("Authorization", "Bearer " + token)
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode("utf-8"))


def votes(worker, token):
    after = ""
    while True:
        page = get(worker.rstrip("/") + "/v1/export?after=" + urllib.parse.quote(after), token)
        yield from page["rows"]
        if not page.get("next"):
            return
        after = page["next"]


def build(rows, homographs):
    by_word = defaultdict(list)
    for r in rows:
        by_word[r["word"]].append(r)
    out = {}
    for word, variants in by_word.items():
        if word in homographs:
            continue
        total = sum(int(v["devices"]) for v in variants)
        best = max(variants, key=lambda v: (int(v["devices"]), int(v["nets"])))
        if int(best["devices"]) < MIN_DEVICES or int(best["nets"]) < MIN_NETS:
            continue
        if int(best["devices"]) < SHARE * total:
            continue
        out[word] = best["stressed"]
    return out


def main():
    worker, token = os.environ.get("WORKER_URL"), os.environ.get("EXPORT_TOKEN")
    submit = os.environ.get("SUBMIT_URL") or (worker.rstrip("/") + "/v1/submit" if worker else "")
    if not worker or not token:
        sys.exit("WORKER_URL и EXPORT_TOKEN не заданы")
    homo = set(get(HOMODICT))
    homo |= {w.replace("ё", "е") for w in homo}
    rows = list(votes(worker, token))
    words = build(rows, homo)
    head = [
        "# TeraTTS — народный словарь ударений",
        "# Слово берётся, если одинаковое ударение независимо поставили не меньше "
        f"{MIN_DEVICES} человек; без омографов.",
        f"# submit: {submit}",
        f"# updated: {datetime.now(timezone.utc).strftime('%Y-%m-%d')}",
        f"# words: {len(words)}",
    ]
    body = [f"{w}\t{words[w]}" for w in sorted(words)]
    new = "\n".join(head + body) + "\n"
    old = open(OUT, encoding="utf-8").read() if os.path.exists(OUT) else ""
    # дата в шапке не повод для новой версии: сравниваем без неё
    strip = lambda t: "\n".join(l for l in t.splitlines() if not l.startswith("# updated:"))
    if strip(old) == strip(new):
        print(f"без изменений: слов {len(words)}, голосов {len(rows)}")
        return
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(new)
    print(f"собрано: слов {len(words)} (было {sum(1 for l in old.splitlines() if l and l[0] != '#')}), "
          f"вариантов в голосах {len(rows)}")


if __name__ == "__main__":
    main()
