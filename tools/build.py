#!/usr/bin/env python3
"""Сборка народного словаря TeraTTS (раз в сутки в GitHub Actions).

Берёт у сборщика (Cloudflare Worker) сводку голосов и пишет common_stress.txt:
  • слово берётся, если одинаковое ударение поставили не меньше MIN_DEVICES разных установок
    из не меньше MIN_NETS разных подсетей;
  • и за это ударение — не меньше SHARE всех голосов по слову (иначе люди не согласны — слово не берём);
  • омографы (их ударение зависит от смысла, решает программа по предложению) — не берутся;
  • reviewed.txt — слова, проверенные редактором (пока людей мало): берутся сразу, если люди уверенно
    (по правилам выше) не поставили другое ударение;
  • excluded.txt — слова, которые не берутся никогда (омографы, которых нет в словаре программы);
  • «не согласен» (кнопка в программе) от MIN_DISPUTES разных людей — слово снимается и ждёт перепроверки.
CANDIDATES=файл — ещё и список слов, которые пока не прошли (для проверки редактором).
Переменные окружения: WORKER_URL, EXPORT_TOKEN, SUBMIT_URL (адрес приёма для шапки словаря).
"""
import json
import os
import sys
import urllib.parse
import urllib.error
import urllib.request
from collections import defaultdict
from datetime import datetime, timezone

MIN_DEVICES = int(os.environ.get("MIN_DEVICES", "3"))
MIN_NETS = int(os.environ.get("MIN_NETS", "2"))
SHARE = float(os.environ.get("SHARE", "0.67"))
MIN_DISPUTES = int(os.environ.get("MIN_DISPUTES", "2"))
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


def read_list(name):
    """«слово<TAB>ударение» (или только слово) по строке; # — комментарий."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", name)
    out = {}
    if os.path.exists(path):
        for line in open(path, encoding="utf-8"):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            f = line.split("\t")
            out[f[0].strip().lower()] = f[1].strip() if len(f) > 1 else ""
    return out


def disputes(worker, token):
    """{слово: сколько людей не согласны}; сборщик без «не согласен» (старая версия, 404) — пусто.

    Любой другой сбой (тайм-аут, обрыв, ошибка сервера, непонятный ответ) — сборка останавливается:
    раньше он считался пустым списком, и снятые по «не согласен» слова возвращались в словарь.
    Прежний словарь тогда остаётся опубликованным до следующей удачной сборки.
    """
    try:
        page = get(worker.rstrip("/") + "/v1/disputes", token)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return {}
        sys.exit(f"не удалось получить «не согласен»: HTTP {e.code} — словарь не обновляется")
    except Exception as e:
        sys.exit(f"не удалось получить «не согласен»: {e} — словарь не обновляется")
    try:
        rows = page["rows"]
        # только настоящий список: {"rows": {}} или строка давали «пусто» — и снятые слова возвращались
        if not isinstance(rows, list):
            raise ValueError(f"rows — {type(rows).__name__}, а не список")
        return {r["word"]: int(r["devices"]) for r in rows}
    except Exception as e:
        sys.exit(f"непонятный ответ на «не согласен»: {e} — словарь не обновляется")


def build(rows, homographs, reviewed=None, excluded=(), disputed=None):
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
    for word, stressed in (reviewed or {}).items():
        if word not in out and word not in homographs and stressed:
            out[word] = stressed
    for word in excluded:
        out.pop(word, None)
    for word, n in (disputed or {}).items():
        if n >= MIN_DISPUTES:
            out.pop(word, None)
    return out


def candidates(rows, words, homographs, excluded):
    """Слова, которые люди прислали, но они пока не в словаре: слово, ударения и сколько людей за каждое."""
    by_word = defaultdict(list)
    for r in rows:
        if r["word"] not in words and r["word"] not in homographs and r["word"] not in excluded:
            by_word[r["word"]].append(r)
    lines = []
    for word in sorted(by_word, key=lambda w: (-sum(int(v["devices"]) for v in by_word[w]), w)):
        vs = sorted(by_word[word], key=lambda v: -int(v["devices"]))
        lines.append(word + "\t" + "\t".join(f'{v["stressed"]}:{v["devices"]}' for v in vs))
    return lines


def main():
    worker, token = os.environ.get("WORKER_URL"), os.environ.get("EXPORT_TOKEN")
    submit = os.environ.get("SUBMIT_URL") or (worker.rstrip("/") + "/v1/submit" if worker else "")
    if not worker or not token:
        sys.exit("WORKER_URL и EXPORT_TOKEN не заданы")
    homo = set(get(HOMODICT))
    homo |= {w.replace("ё", "е") for w in homo}
    rows = list(votes(worker, token))
    excluded = set(read_list("excluded.txt"))
    disputed = disputes(worker, token)
    words = build(rows, homo, read_list("reviewed.txt"), excluded, disputed)
    off = sorted(w for w, n in disputed.items() if n >= MIN_DISPUTES)
    if off:
        print("сняты по «не согласен»:", ", ".join(off))
    if os.environ.get("CANDIDATES"):
        with open(os.environ["CANDIDATES"], "w", encoding="utf-8") as f:
            f.write("\n".join(candidates(rows, words, homo, excluded)) + "\n")
            for w, n in sorted(disputed.items()):
                f.write(f"#не согласны {n}: {w}\n")
    head = [
        "# TeraTTS — народный словарь ударений",
        "# Слово берётся, если одинаковое ударение независимо поставили не меньше "
        f"{MIN_DEVICES} человек или его проверил редактор; без омографов.",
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
