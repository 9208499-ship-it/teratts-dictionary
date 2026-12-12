"""Проверка правил сборки: python3 tools/test_build.py"""
import importlib.util, os
spec = importlib.util.spec_from_file_location("b", os.path.join(os.path.dirname(__file__), "build.py"))
b = importlib.util.module_from_spec(spec); spec.loader.exec_module(b)
R = lambda w, s, d, n: {"word": w, "stressed": s, "devices": d, "nets": n}
rows = [R("творог", "твор+ог", 3, 2), R("творог", "тв+орог", 1, 1),     # 3 из 4 — берём
        R("звонит", "звон+ит", 2, 2),                                   # мало людей
        R("щавель", "щав+ель", 5, 1),                                   # одна подсеть
        R("кулинария", "кулин+ария", 3, 3), R("кулинария", "кулинар+ия", 3, 3),   # не согласны
        R("стены", "стен+ы", 9, 9)]                                     # омограф
got = b.build(rows, {"стены"})
assert got == {"творог": "твор+ог"}, got
# редактор: его слово берётся; люди уверенно за другое — их ударение; исключённое — никогда
got = b.build(rows, {"стены"}, {"звонит": "звон+ит", "творог": "тв+орог", "стены": "стен+ы"}, {"щавель"})
assert got == {"творог": "твор+ог", "звонит": "звон+ит"}, got
got = b.build(rows, set(), {}, {"творог"})
assert "творог" not in got, got
# «не согласен» от двоих — слово снимается, от одного — остаётся
got = b.build(rows, set(), {}, (), {"творог": 2})
assert "творог" not in got, got
got = b.build(rows, set(), {}, (), {"творог": 1})
assert "творог" in got, got
# сбой при запросе «не согласен» (тайм-аут, 500) — сборка останавливается, а не берёт пустой список
import urllib.error
def fails(exc):
    def get(url, token=None): raise exc
    b.get = get
    try: b.disputes("https://x", "t")
    except SystemExit: return True
    return False
assert fails(TimeoutError("timed out"))
assert fails(urllib.error.HTTPError("https://x", 500, "err", {}, None))
assert fails(urllib.error.URLError("down"))
# 404 — старый сборщик без «не согласен»: пусто
b.get = lambda url, token=None: (_ for _ in ()).throw(urllib.error.HTTPError(url, 404, "nf", {}, None))
assert b.disputes("https://x", "t") == {}
# непонятный ответ — тоже остановка; настоящий пустой список — пусто
for bad in ({"rows": "сломано"}, {"rows": {}}, {"rows": None}, {}, [], {"rows": [{"word": "x"}]}):
    b.get = lambda url, token=None, bad=bad: bad
    try: b.disputes("https://x", "t"); assert False, bad
    except SystemExit: pass
b.get = lambda url, token=None: {"rows": []}
assert b.disputes("https://x", "t") == {}
b.get = lambda url, token=None: {"rows": [{"word": "творог", "devices": 2}]}
assert b.disputes("https://x", "t") == {"творог": 2}
print("ok")
