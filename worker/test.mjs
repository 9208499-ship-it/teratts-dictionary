// node worker/test.mjs — проверка разбора слов сборщиком
import assert from "node:assert/strict";
import { clean, subnet } from "./src/index.js";
assert.deepEqual(clean(["Стены", "стен+ы"]), ["стены", "стен+ы"]);
assert.deepEqual(clean(["все", "вс+ё"]), ["все", "вс+ё"]);
assert.equal(clean(["стены", "ст+ен+ы"]), null);          // два ударения
assert.equal(clean(["стены", "стены"]), null);            // без ударения
assert.equal(clean(["стены", "с+тены"]), null);           // ударение не на гласной
assert.equal(clean(["стены", "стен+а"]), null);           // другое слово
assert.equal(clean(["у стены", "у стен+ы"]), null);       // фраза
assert.equal(clean(["windows", "w+indows"]), null);
assert.equal(clean("стены"), null);
assert.equal(subnet("1.2.3.4"), "1.2.3.0/24");
assert.equal(subnet("2001:db8:1:2::5"), "2001:db8:1::/48");
console.log("ok");
