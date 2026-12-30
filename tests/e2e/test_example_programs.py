"""Execute compiler examples that are not marked as strict xfails."""

from pathlib import Path
import os
import shutil
import subprocess
import sys

import pytest

from tests.e2e.native_harness import E2E_SKIP, ROOT
from tests.test_examples import CODEGEN_FAILURES, MODULE_SUPPORT_FILES, RESERVED_FEATURES, SEMANTIC_FAILURES


EXAMPLES_DIR = ROOT / "docs/examples"

EXPECTED_EXIT_CODES = {
    "01-basics/01-comments-and-layout.sl": 0,
    "01-basics/02-variables.sl": 0,
    "01-basics/03-primitive-types.sl": 0,
    "01-basics/03b-optional-values.sl": 0,
    "01-basics/04-operators.sl": 0,
    "01-basics/05b-string-methods.sl": 0,
    "01-basics/06-control-flow.sl": 0,
    "01-basics/06b-loops-over-pairs.sl": 0,
    "01-basics/07-functions.sl": 42,
    "01-basics/07b-named-and-default-arguments.sl": 52,
    "01-basics/07c-local-functions-captures-and-generics.sl": 13,
    "01-basics/07d-evaluation-order.sl": 0,
    "01-basics/08-builtins-and-casts.sl": 0,
    "02-intermediate/08b-collection-iteration-and-control-flow.sl": 104,
    "02-intermediate/08a-collection-operations.sl": 42,
    "02-intermediate/08c-collection-lifetimes.sl": 42,
    "02-intermediate/08d-collection-conversions.sl": 0,
    "02-intermediate/08e-list-methods.sl": 0,
    "02-intermediate/08f-set-methods.sl": 0,
    "02-intermediate/08g-map-methods.sl": 0,
    "02-intermediate/08h-empty-literals.sl": 0,
    "02-intermediate/08i-shared-objects.sl": 0,
    "02-intermediate/08j-get-and-remove.sl": 0,
    "02-intermediate/09-ranges.sl": 0,
    "02-intermediate/10-pipe-operator.sl": 0,
    "02-intermediate/11-classes.sl": 0,
    "02-intermediate/11b-abstract-classes.sl": 44,
    "02-intermediate/11c-generic-abstract-classes.sl": 42,
    "02-intermediate/11d-c3-next-method-resolution.sl": 12,
    "02-intermediate/11e-weak-references.sl": 0,
    "02-intermediate/12-modules-and-imports.sl": 0,
    "02-intermediate/15-constructors-and-c3.sl": 111,
    "02-intermediate/16-implicit-self-and-positional-super.sl": 10,
    "02-intermediate/17-managed-fields-and-main-status.sl": 2,
    "02-intermediate/18-destructuring.sl": 121,
    "03-advanced/15-records.sl": 0,
    "03-advanced/15b-generic-records-as-protocol-values.sl": 20,
    "03-advanced/15c-hashable-record-keys.sl": 22,
    "03-advanced/15d-record-collection-immutability.sl": 1,
    "03-advanced/16-protocols.sl": 32,
    "03-advanced/16b-generic-protocol-specializations.sl": 41,
    "03-advanced/17-result-and-try.sl": 0,
    "03-advanced/19-custom-numeric-literals.sl": 0,
    "03-advanced/20-generics.sl": 42,
}

HTTP_ADAPTER_OUTPUT = (
    '201 {"text":"draft","raw_path":"/n%6Ftes","labels":["a","b"],"tags":["first","second"]}\n404\n405\n422\n400\n'
)

EXPECTED_OUTPUTS = {
    "03-advanced/20-generics.sl": "[0.1, 0.25]\n",
    "01-basics/01-comments-and-layout.sl": "hello\n6\n",
    "01-basics/03-primitive-types.sl": (
        "42\n1+2i\ntrue\n1000000\n0.1\n0.10000000149011612\n0.3333333333333333\n5000000001\n"
    ),
    "01-basics/03b-optional-values.sl": (
        "the folder work\nnothing\nwork < home\nright under home\nsomewhere under home\ntrue\nfalse\n"
        "the front row, for ANA\nthe front row\n2\n-1\nno parent\nat 1\n"
    ),
    "01-basics/04-operators.sl": "5\n5000000001\n2\n4\n5\n3.5\n-4\n1\ntrue\ntrue\ntrue\ntrue\n",
    "01-basics/05-strings-and-interpolation.sl": "Hello, Ana!\ncount=3, doubled=6\n🙂\n3\né\nnow: 21 C\n",
    "01-basics/05b-string-methods.sl": (
        "[São Paulo, Recife, Olinda]\ntrue\nfalse\ntrue\n25\n4\n-1\nOlinda > Recife > São Paulo\nSão Paulo/Recife/Olinda\n"
    ),
    "01-basics/07-functions.sl": "42\n82\n1.5\n",
    "01-basics/06b-loops-over-pairs.sl": (
        "Ana\nBia\nAna is 31\nBia is 27\nAna lives in Recife\nBia lives in Natal\n0: Ana\n1: Bia\n2\n12\n"
        "low: 10\nhigh: 90\napril: 7\nmarch: 12\napril\nmarch\n0: Ana 31\n1: Bia 27\n"
    ),
    "01-basics/06-control-flow.sl": (
        "positive\npositive (else branch)\nLoop: 3\nLoop: 2\nLoop: 1\nStopped at: 1\n21\n0\n1\n2\nAna\nBia\n"
    ),
    "01-basics/07b-named-and-default-arguments.sl": "20\n120\n30\n308\n-128\n-1\n127\nHello\n",
    "01-basics/07c-local-functions-captures-and-generics.sl": "<roof>\nleft 2\nextra\nleft 1\nextra\n[5]\n6\n",
    "01-basics/07d-evaluation-order.sl": (
        "draft -> version 1\nversion 2 -> version 2\n[version 2, version 3, version 3]\n"
        "version 3, version 4\nfalse\nAna -> Bia\n"
    ),
    "01-basics/08-builtins-and-casts.sl": (
        "2\n2\n2\n2\n7\n7\n35\n1\n3\narray element evaluated\n1\n3\n2\n35\n42\n7\ntrue\n65\n233\n2+3i\n"
        "0.3333333333333333\n0.1\n0.3333333333333333 0.1\n"
    ),
    "01-basics/05d-text-operations.sl": (
        "olá, mundo\nOLÁ, MUNDO\nSTRASSE\nOlá\nMundo\ntext/html\ntea.....  3.50\ncoffee.. 12.25\n--------------\n"
        "2\ntrue true É\n3\n"
    ),
    "01-basics/05c-string-order.sl": "true\ntrue\ntrue\ntrue\nAna\n[Ana, Bia, Caio]\nfalse\ntrue\n",
    "01-basics/09-chained-comparisons.sl": "middle\ntrue\ntrue\nfalse\n",
    "01-basics/10-temperature-alert.sl": "Alert: 29 C exceeds 28 C\n",
    "01-basics/11-script-without-main.sl": "Hello, Ana!\nHello, Ana!\nHello, Bia!\nHello, Caio!\n",
    "02-intermediate/08a-collection-operations.sl": "7\n35\n7\n35\n40\ntrue\n20\n",
    "02-intermediate/08b-collection-iteration-and-control-flow.sl": "0: Ana\n1: Bia\n",
    "02-intermediate/08d-collection-conversions.sl": "[3, 4]\n[3, 4, 5]\n12\n2\n[3, 4, 6]\n4\n",
    "02-intermediate/08e-list-methods.sl": (
        "true\ntrue\n[Ana, Bruna, Caio, Davi]\n[Davi, Caio, Bruna, Ana]\nDavi\nAna\nempty\n0\n[-1, 0.25, 2.5]\n"
        "[apple, pear, plum, fig]\n[fig, pear, plum, apple]\n1\nNone\nfig\n"
    ),
    "02-intermediate/08f-set-methods.sl": "true\nfalse\ntrue\nfalse\n{sigil, runtime}\n0\n",
    "02-intermediate/08i-shared-objects.sl": "true\ntrue\n1\n0\n",
    "02-intermediate/08j-get-and-remove.sl": "3\nNone\n0\nNone\n20\n0\n0\n20\n10\ntrue\nfalse\n7\nNone\nNone\n0\n",
    "02-intermediate/08g-map-methods.sl": "true\n3\ntrue\ntrue\ntrue\n20\n0\n[ana, caio]\n[10, 30]\n{}\n{3: [ant, bee], 4: [wasp]}\n",
    "02-intermediate/08h-empty-literals.sl": "0\n2\nfine\nnot found\n[[], [1, 2], []]\n[{}, {ana: 9}]\ntrue\n",
    "02-intermediate/08-collections.sl": "[2, 3, 5, 7]\n[10, 20, 30]\n(10, 20)\ntrue\ntrue\n",
    "02-intermediate/09-ranges.sl": "0\n1\n2\n0\n1\n2\n3\n3\n2\n1\n0\n1\n2\n2\n3\n4\n10\n8\n6\n4\n2\n0\n10\n1\n20\n2\n30\n"
    "a\nb\ntrue\nfalse\ntrue\ntrue\nfalse\n",
    "02-intermediate/10-pipe-operator.sl": "20\n-5\n5\n18\n",
    "02-intermediate/11-classes.sl": "15\ndefault\n3.14\n[]\n[1, 2]\n",
    "02-intermediate/11e-weak-references.sl": "home/photos\nphotos\ntrue\nSaved\ntrue\n",
    "02-intermediate/14-match.sl": "one or two\neven in [3, 10]\nodd in [3, 10]\nother\nmatched even\n3\nzero\na number\nempty\nopen\nclosed\n3\n",
    "02-intermediate/18b-swap-objects.sl": "[9, 10]\n[1, 2]\nvisits: 3\n([9, 10], visits)\n",
    "02-intermediate/19-temperature-series.sl": "Alerts:\n[29, 34]\n",
    "02-intermediate/20-tests.sl": "5\n32\n",
    "02-intermediate/20b-property-tests.sl": "200 pad\n",
    "03-advanced/15-records.sl": "Ana: 30\nBia: 0\ntrue\n",
    "03-advanced/15e-union-members.sl": "true\n2\ntrue\ntrue\ntrue\ntrue\ntrue\ntrue\n(a, b)\ntrue\ntrue\n",
    "03-advanced/15f-union-patterns.sl": (
        "zero\nnegative -4\nint 7\nempty text\ntext hi\norigin home\npoint 3\nlist from a, 2 more\nempty list\n"
        "sensor 9\n0\n4\n2\nnothing\nnumber 12\ntext done\nwarm!\ntrue\ntrue\n"
        "dog rex\nhello dog rex\nhello tom\n"
    ),
    "03-advanced/15g-enums.sl": (
        "[Circle { radius: 2 }, Rect { width: 1, height: 1 }, Empty]\nsome shape: 12\na square of 1: 1\nnothing: 0\n"
        "nothing\nwhat is a blob?\nless than nothing\n3\n0\ntrue\n[1, 2, 5, 8]\nNum { value: 7 }\n"
    ),
    "03-advanced/15i-type-aliases.sl": "point 1 2\npath of 2\n1\ncircle 3\ntext hello\n[(a, 1), (b, 2)]\n4\n",
    "03-advanced/15h-gadts.sl": (
        "BR: 0\ntrue\n[250, 0]\nPT: 12.5\nfalse\n[250, 12.5]\ncompares two numbers and compares two texts\n"
        "Same { left: Country, right: Country }\n"
    ),
    "03-advanced/16c-row-types.sl": "Hello Ana\nHello Bia\nRex\nNext: Ana\n30\n<Ana><Rex>\ntrue\nfalse\n",
    "03-advanced/16d-protocol-parents.sl": "Dune 990 3\n<Dune>\n<Dune>\nEmma: 550\nUlysses\nuntitled\n",
    "03-advanced/16e-text-of-values.sl": (
        "Point { x: 0, y: 0 }\n[1.9, 2.1]\nSession\n[Session, admin ana]\nany(1, 2)\nOk(4)\nErr(7 is odd)\nNone\n{home: [Point { x: 0, y: 0 }]}\n"
        "(Point { x: 0, y: 0 }, 3.0) 27\n<5>\n<[1.5, 2.5]>\n<4.2>\nabc has 3\n{1, 2} has 2\n"
        "Point { x: 0, y: 0 } Session\n"
    ),
    "03-advanced/16f-equality-and-hashing.sl": (
        "true\nfalse\ntrue\ntrue\n{1250 cents, 100 cents}\nhome\ntrue\ntrue\nfalse\ntrue\n1\n2\n1\ntrue\ntrue\n"
    ),
    "03-advanced/16g-comparable.sl": (
        "[0.9, 1.2, 1.10]\ntrue\ntrue\n1.5\n[cook, shop, sweep, rest]\ntrue\n"
        "[(1.0, final), (2.0, alpha), (2.0, beta)]\n3\npear\n1.10\n"
    ),
    "03-advanced/16h-iterable.sl": (
        "0 Aurora\n1 Brisa\n2 Chuva\n[Aurora, Chuva]\n[Intro, Aurora, Brisa, Chuva, Fim]\n[Chuva, Brisa, Aurora]\n"
        "true\ntrue\n3 songs, with Chuva\n1 songs, without Chuva\nAurora\n7\n['c', 'b', 'a']\n[9, 6, 3, 0]\n"
    ),
    "03-advanced/16i-clone-and-derive.sl": (
        "Version { major: 1, minor: 2 }\n"
        "true\n"
        "true\n"
        "2\n"
        "Project { name: sigil, version: Version { major: 1, minor: 2 }, tags: [] }\n"
        "Project { name: sigil, version: Version { major: 9, minor: 2 }, tags: [beta] }\n"
        "[Project { name: sigil!, version: Version { major: 1, minor: 2 }, tags: [] }"
        ", Library { name: core!, version: Version { major: 0, minor: 1 }, tags: [], users: 0 }]\n"
        "[Project { name: sigil, version: Version { major: 1, minor: 2 }, tags: [] }"
        ", Library { name: core, version: Version { major: 0, minor: 1 }, tags: [], users: 0 }]\n"
        "true\n"
        "true\n"
        "true\n"
        "Box { value: [1, 2] }\n"
        "[Release { year: 2026, name: c }, Release { year: 2027, name: b }]\n"
        "[Low, Normal { weight: 1 }, Normal { weight: 2 }, High]\n"
    ),
    "03-advanced/16j-arithmetic-protocols.sl": (
        "950 cents\n"
        "-250 cents\n"
        "250 cents, 251 cents\n"
        "251 cents\n"
        "Vector { x: 3, y: -4 }\n"
        "Vector { x: -1, y: 2 }\n"
        "Progress { done: 65 }\n"
        "260 cents\n"
        "Vector { x: 4.5, y: -6 }\n"
        "6\n"
        "[2, 4]\n"
        "5\n"
        "10\n"
        "255\n"
    ),
    "03-advanced/16k-default-parse-bounds.sl": (
        "6\n0\n5\n9\n-inf\nOk([4, 5])\n"
        "Err(cannot parse 'yes' as bool)\n250\nOk(8080)\nErr(Port requires value > 0)\n255\nSettings { host: localhost, retries: 0, tags: [] }\n"
        "[first]\n80\n[]\n"
    ),
    "03-advanced/16l-errors-of-several-types.sl": (
        "closed\nloaded 7\nwrite a size: no size\nuse at most 999\nwait longer than 30 seconds\n"
        "check the path: NotFound\nthe file is closed: false\nlate: true\n1\n0\n"
    ),
    "03-advanced/17-result-and-try.sl": (
        "quantity: 3\nerror: quantity must be positive\nerror: no room for a spare item\n"
        "finished\nquantity: 2\nfinished\nquantity: 0\nquantity: 1\n"
    ),
    "03-advanced/18-junctions.sl": (
        "true\nfalse\ntrue\nany(1, 3)\nall(-2)\nany(1, -2, 3)\nall(1, 2, 3)\n"
        "any(1, 'x')\nany(all(1, 2), 3)\nany()\nany(11, 21, 12, 22)\nany(2, 3)\nany(1, 2)\nany(1, 2)\nany(false, true)\n"
        "any(2, 3)\nany(4, 9)\nany(1, 3)\nany(all(1, 2), 3)\nany(all(5, 5), 5)\n"
        "any(1, 2)\nany(2, 3)\nany(9, 9)\nany(all(2, 3), 4)\n"
        "any(all(1, 3))\nany((1, 'x'), (2, 'y'))\nany(true)\nany(true)\nany(true)\nany(true)\nany(5)\n"
    ),
    "03-advanced/19-custom-numeric-literals.sl": "10\n-10\n3.5\n40\n60\n-10\n10\n-10\n",
    "03-advanced/21-temperature-monitor.sl": (
        "Alert: roof at 29 C\n"
        "Rejected: freezer at 120 C is out of range\n"
        "Alert: greenhouse at 34 C\n"
        "Rejected: cold-room at -41 C is out of range\n"
        "Alert: hot-limit at 85 C\n"
        "Rejected: too-hot at 86 C is out of range\n"
    ),
    "02-intermediate/12-modules-and-imports.sl": "6\n8\n0.25\n",
    "02-intermediate/21-packages/main.sl": "[** sigil **]\n",
    "02-intermediate/21b-workspace/app/main.sl": "== workspace ==\n",
    "02-intermediate/36-fuzzy.sl": "0.5\n[0, 0.25, 1]\n83.3\n66.4\n16.7\nNone\n",
    "02-intermediate/12b-standard-math.sl": "5\n180\ntrue\n4\n2\n2\n5\n-3.0000000000000004\n1024\n3\n45\n1\n-1.5\ntrue\n",
    "02-intermediate/22c-paths-and-names.sl": (
        "report.tar.gz\nreport.tar\nnotes/today.md\na/c\n../in/a.csv\ntrue\ncurrent\nnotes\nnotes/old.md\n"
        "notes/today.md\nold.md\ntoday.md\nnotes/today.md\nmilk\n9\n"
    ),
    "02-intermediate/22d-program-arguments.sl": "no arguments\nhi\ntrue\n",
    "02-intermediate/25-time.sl": (
        "6150s\n102.5\n-250ms\n100ms\n200ms\n400ms\n500ms\na minute\ntrue\n1766534400s\nfalse\ntrue\ntrue\n"
    ),
    "02-intermediate/26-random.sl": (
        "[2, 2, 5, 1, 3, 6, 2, 6]\n0.8010242975288078\nfalse\nPlayer { name: Ana, strength: 16 }\nqueen\n[ten, ace]\n"
        "[ace, ten, jack, king, queen]\ntrue\ntrue\n16\nInvalidArgument\n"
    ),
    "02-intermediate/29-dates.sl": (
        "2026-12-24T21:30:00-03:00\n24/12/2026 21:30\n24 de dezembro de 2026\n2026-12-25T00:30:00Z\n"
        "2026-12-25T09:30:00-03:00\nMon 21 Dec\n31\n2027-02-24\n2028-02-29\n34\n2027-02-28\ntrue\n"
        "Thursday, 24 December 2026\ncannot read '31/02/2026' as DD/MM/YYYY: February 2026 has 28 days\n"
        'true\n{"id":8,"created":"2026-12-31T21:30:00-03:00"}\n'
        "in 3 days\nhá 2 horas\n"
    ),
    "02-intermediate/28b-json-documents.sl": (
        "Hello, Ana!\n"
        "Hello, nobody!\n"
        "line 2, column 8: expected ':' but got a number\n"
        "line 1, column 1: expected '{' but got '['\n"
        '{"name":"Ana","age":42,"tags":["new","gift"],"note":null}\n'
        "{\n"
        '  "id": 7,\n'
        '  "price": 2.0,\n'
        '  "address": {\n'
        '    "city": "São Paulo",\n'
        '    "lines": []\n'
        "  }\n"
        "}\n"
        "true\n"
        "NaN has no JSON form\n"
        "[80, 443]\n"
    ),
    "02-intermediate/28c-json-records.sl": (
        "Server { name: web, address: Address { host: ::1, port: 80 }, note: None, zone: Europe, tags: [] }\n"
        '{"name":"web","address":{"host":"::1","port":80},"note":null,"zone":"Europe","tags":[]}\n'
        "[\n"
        "  {\n"
        '    "host": "::1",\n'
        '    "port": 80\n'
        "  }\n"
        "]\n"
        "address: the field is missing\n"
        "address.host: expected a text but got null\n"
        "address.port: Port requires 1 <= value <= 65535\n"
        "tags[1]: expected a text but got 2\n"
        '{"name":"web","address":{"host":"a","port":80},"note":null,"zone":"America","tags":[]}\n'
        "zone: expected one of 'Europe', 'America' but got a text\n"
        "Range breaks its invariant low <= high\n"
        "high: an int32 cannot hold 3000000000\n"
        '{"warm":["red","orange"]}\n'
        "[1]: a color is a text\n"
    ),
    "02-intermediate/28d-toml-documents.sl": (
        "Shop\n"
        "2026-12-24\n"
        "8080\n"
        "[User { name: Ana, admin: false }, User { name: Caio, admin: true }]\n"
        'title = "Shop"\n'
        "\n"
        "[server]\n"
        "port = 8080\n"
        'hosts = ["a.example", "b.example"]\n'
        "\n"
        "[[user]]\n"
        'name = "Ana"\n'
        "admin = false\n"
        "\n"
        "[[user]]\n"
        'name = "Caio"\n'
        "admin = true\n"
        "\n"
        "limits = [1, 0.5]\n"
        "\n"
        "[log]\n"
        'level = "info"\n'
        "\n"
        "80\n"
        "line 1, column 16: expected the end of the line but got a text\n"
        'line 2, column 1: the key "title" has a value already\n'
        "server.hosts[1]: expected a text but got 2\n"
    ),
    "02-intermediate/30-regular-expressions.sl": (
        "true\n2026-12-25 at 4 to 14\n2026\n12\n[2026, 12, 25]\ndue 25/12/2026\n[a, b, c]\n"
        "name: sigil\nsize: 10\nÁgua 0\nárea 6\n42\nno user\n7\n"
        "position 0: expected a ')' for this '('\nfalse\n"
    ),
    "02-intermediate/29-csv.sl": (
        "Souza, Bia\nnobody\nline 2, column 1: expected 2 fields but got 1\n"
        "line 2, column 1: this quote is never closed\n[a, b;c]\n[two\nlines]\n"
        'name,age,tall\n"Ana ""Lu""",41,true\n"Bia, the 2nd",,\n\n1,2.5\n,\n\n'
        "name,age\nAna,41\nBia,18\n\nline 3, column 1: expected 2 fields but got 1\n"
    ),
    "02-intermediate/30-sqlite.sl": (
        "2\nAccount { id: 1, owner: Ana, cents: 700, note: None }\n"
        "Account { id: 2, owner: Bia, cents: 300, note: '); DROP TABLE accounts; -- }\n"
        "Constraint: CHECK constraint failed: cents >= 0\n"
        "Account { id: 1, owner: Ana, cents: 700, note: None }\n"
        "Account { id: 2, owner: Bia, cents: 300, note: '); DROP TABLE accounts; -- }\n"
        "{owner: Ana, total: 7}\n{owner: Bia, total: 3}\nClosed: the database is closed\n"
    ),
    "02-intermediate/28-json-values.sl": (
        "id: the number 8\npaid: the flag true\nnote: nothing\ntags: 2 items\naddress: 2 fields\n"
        "{id: 8, paid: true, note: None, tags: [new, 1.5], address: {city: Rio, number: 10}}\n2\ntrue\ntrue\nfalse\ntrue\nready\n"
    ),
    "02-intermediate/41-ip-addresses.sl": (
        "192.168.10.7 private\n2001:db8::1 other\n::ffff:7f00:1 loopback\n"
        "'192.168.010.7': a number of an address has no leading zero, at 8\n"
        "the address has bits after the /24 prefix\n192.168.10.0/24\ntrue\nfalse\ntrue\n"
        "2001:db8::\n2001:db8::1\n2001:db8::2\n2001:db8::3\n::1\n::2\n"
    ),
    "02-intermediate/32-uuids.sl": (
        "true\n7\nfalse\nBia\n4fd35a71-71ef-5a55-a9d9-aa75c889a6d0\ntrue\n"
        + "550e8400-e29b-41d4-a716-446655440000\n" * 3
        + "parse: expected 32 digits, or 36 characters with `-`\nparse: expected a digit at position 35\n16\ntrue\n"
    ),
    "02-intermediate/33-settings.sl": (
        "127.0.0.1:9000\n[a.com, b.com]\nshop #1.db\n***\ntrue\n"
        "AppConfig { host: 127.0.0.1, port: 9000, level: Info, hosts: [a.com, b.com], timeout: None, "
        "database_url: shop #1.db, api_token: *** }\n5 settings are wrong\n"
        "  SHOP_PORT: requires value in 1..65536\n  SHOP_LEVEL: expected one of 'Info', 'Debug'\n"
        "  SHOP_TIMEOUT: expected a float64\n  SHOP_DATABASE_URL is missing\n"
        "  SHOP_DATABSE_URL in build/example-settings/shop.env: did you mean SHOP_DATABASE_URL?\n"
        "  SHOP_API_TOKEN is missing\nbuild/example-settings/shop.env, line 1: expected NAME=value\n"
        "read_text 'build/example-settings/shop.env': No such file or directory\n"
    ),
    "02-intermediate/31-gzip.sl": (
        "true\ntrue\nTooLarge: the data has more than 1000 bytes inside\n"
        "Damaged: the data is damaged, or it is not in the gzip format\nGET /\nGET /about\nNone\n\n\n\n"
        "Incomplete\none two three\ncomplete\n"
    ),
    "02-intermediate/33-archives.sl": (
        "Folder data 0\nFile data/sales.csv 15\nFile README.txt 17\nSales of December\n"
        "TooLarge\nunpacked\nAlreadyExists\nunpacked\nday,total\n1,10\n\n"
    )
    * 2
    + "day,total\n",
    "02-intermediate/35-methods-as-values.sl": (
        "Ana, Bia\nUsers: Ana, Bia\nhammer\n2\n4\na,b\nc\nOk(41)\n[q, w]\n(5, true)\nadd 1\n6\nlater: 4\n"
    ),
    "02-intermediate/34-binary-data.sl": (
        "38\nDRAW\n1\nPoint { name: café, x: -3, y: 0.5 }\nPoint { name: b, x: 300, y: -2.25 }\n"
        "TooShort at 0: uint: expected 4 bytes at position 0 but the data ends after 3\n5\n"
        "NotText at 2: text: the byte at position 2 is not UTF-8\n1\n"
        "DoesNotFit: uint: with bytes=2 the value is from 0 to 65535, not 70000\n"
    ),
    "02-intermediate/36-digests.sl": (
        "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824\ntrue\ntrue\n"
        "true\nfalse\ntrue\nfalse\n907060870\n"
    ),
    "02-intermediate/36-statistics.sl": (
        "mean 32, median 13.5\nthree of four took less than 33.75 ms\n4 values from 11 to 90\n"
        "1.25\n1.6666666666666667\n1\ntrue\n5\n7\n[[0.3999999999999999],\n [1.5999999999999996]]\nvirginica\n"
        "[[4],\n [2]]\n[[4.5, 6, 3]]\n"
    ),
    "02-intermediate/39-clusters.sl": (
        "row 0, distance 0.54\nrow 3, distance 2.60\n3\n[0, 0, 1, 0, 1]\n[[4, 47],\n [32, 105]]\n77.8\ntrue\n1\n"
        "[0, 0, 1, 0, 2]\n"
    ),
    "02-intermediate/37-logging.sl": (
        'false\n"info","message":"listening","port":8080}\n"warn","message":"disk almost full","free_mb":120}\n'
        '"debug","message":"started","request":"a81f","password":"***"}\n'
        '"error","message":"payment failed","request":"a81f","reason":"time\\nout"}\n'
    ),
    "02-intermediate/40-series.sl": (
        "200\n[300, 350]\n200\n3300 watt hours\n390\n[3, 8, 1]\n[5, 5.5, 5, 5.5]\n[2.75, 5.25, 5.25, 5.25, 3.5]\n2\n"
    ),
    "02-intermediate/38-linear-algebra.sl": (
        "[4, 3]\n[11, 13]\n[2, 2]\ny = 0.85 + 2.10 x\n8\n[[0.5, 0],\n [0, 0.25]]\n"
        "5\n1\nlinalg.solve: the matrix is singular, so there is no single answer\n"
    ),
    "02-intermediate/27-encodings.sl": (
        "6f6b\n[111, 108, 195, 161]\n6f6cc3a1\nb2zDoQ==\n-_8\nolá\n2 bytes\n"
        "from_hex: expected a digit at position 3 but got the end\n"
        "from_base64: expected a digit at position 4 but got ' '\n4 bytes\no\ufffdk\n"
        "from_utf8: expected a character at position 1 but got the byte 0xff (position 1)\n"
    ),
    "02-intermediate/22b-open-files.sl": "- milk\n- bread\n- coffee\ntrue\n- milk\n4\n- MILK\n- bread\n- coffee\n- tea\n\n",
    "02-intermediate/22-files.sl": "milk\nbread\ncoffee\n[notes.txt]\nfile of 18 bytes\nfalse\nno such file\n",
    "02-intermediate/23-persistent-collections.sl": (
        "edited: oat milk, bread, coffee\nundo: milk, bread, coffee\nundo again: milk, bread\ntrue\n"
        "tea: 5, then 4\nmilk: true, then false\ntea x 4\n{tea, milk}\n{tea}\n"
        "tea: 3, then 2\n[tea, milk]\nfalse\nnoon\n"
    ),
    "02-intermediate/30-urls.sl": (
        "example.com\nsigil\n[sigil, new]\n"
        "https://example.com/search?tag=sigil&tag=new&name=Ana%20%26%20Bia\n"
        "https://example.com/help\nhttps://example.com/search?page=2\nhttps://docs.example.com/a/b\n"
        "a%2Fb%20%C3%A9\na/b é\nfrom=S%C3%A3o%20Paulo&to=Rio\ncolor: red\ncolor: blue\nsize: 10 cm\n"
        "[files, 2026/12, report]\nhttps://ana:***@example.com:8443/\n::1 on port 8080\n"
        "expected a scheme, as 'https:' at position 0\nexpected %20 in the place of a space at position 22\n"
        "expected a port from 1 to 65535 at position 19\n"
    ),
    "02-intermediate/29-multi-map.sl": (
        "sent: 5 values\n  accept: text/html\n  accept: text/plain\n  host: example.com\n  cookie: theme=dark\n"
        "  cookie: lang=pt\ntext/html\nNone\nnone\n[theme=dark, lang=pt]\ntrue\n[theme=dark, lang=pt]\n[]\n"
        "changed: 2 values\n  accept: image/png\n  host: example.com\nfalse\n[ant, bee, cat]\n[horse, tiger]\n"
    ),
    "02-intermediate/38-more-collections.sl": (
        "Zoe\n[Ana, Bia]\n[3, 4, 5]\nJob { name: email, due: 2 }\n2026-12-01: 12\n2026-12-24: 70\n(2026-11-02, 5)\n"
        "[marcos, maria]\nhome\nforgotten\n[home, park, shop, port]\n{home: 0, shop: 2, park: 5, port: 6}\n"
    ),
    "02-intermediate/24b-matrix-arithmetic.sl": (
        "[[10, 25, 40],\n [55, 70, 85]]\n[[11, 22, 33],\n [41, 52, 63]]\n[[10, 20, 30],\n [400, 500, 600]]\n"
        "[-3, -2, -1]\n[3.5, 4, 4.5]\n[3, 2, 1]\n[7, 8, 9]\n[8, 9, 10]\n[15, 17, 19]\n"
        "matrix.multiply: the shapes [3] and [2] do not fit together: "
        "axis 0 of the result would need length 3 and 2\n"
    ),
    "02-intermediate/24c-matrix-products.sl": (
        "[2.5, 5.5, 8.5]\n"
        "16.5\n"
        "2\n"
        "[[3, 4]]\n"
        "[[-2, -2],\n"
        " [0, 0],\n"
        " [2, 2]]\n"
        "[[2],\n"
        " [4],\n"
        " [6]]\n"
        "[[1, 3, 5],\n"
        " [2, 4, 6]]\n"
        "[[35, 44],\n"
        " [44, 56]]\n"
        "1.25\n"
        "false\n"
        "[[true, false]]\n"
        "[[3],\n"
        " [7],\n"
        " [11]]\n"
        "matrix.matmul: the shapes [3, 2] and [3, 2] do not fit together: "
        "a row of the first has length 2 and a column of the second 3\n"
    ),
    "02-intermediate/24d-matrix-masks.sl": (
        "[[true, false, true],\n"
        " [true, false, true]]\n"
        "[[true, false, true],\n"
        " [true, false, false]]\n"
        "true\n"
        "[[1.5, 0, 4],\n"
        " [9, 0, 16]]\n"
        "[[1.5, 0, 4],\n"
        " [9, 0.25, 10]]\n"
        "[[1.224744871391589, 0, 2],\n"
        " [3, 0.5, 4]]\n"
        "true\n"
        "4\n"
        "[[2, -2, 4],\n"
        " [9, 0, 16]]\n"
        "matrix.convert: the value 1.5 at [0, 0] has no exact int32\n"
        "[[-2, 1.5, 4],\n"
        " [0.25, 9, 16]]\n"
        "[[1, 0, 2],\n"
        " [1, 0, 2]]\n"
        "[[1.5, -0.5, 3.5],\n"
        " [9, 9.25, 25.25]]\n"
        "[[3],\n"
        " [8]]\n"
        "[[1.5, -2],\n"
        " [4, 9],\n"
        " [0.25, 16]]\n"
        "[3, 1, 2]\n"
    ),
    "02-intermediate/24e-matrix-shapes.sl": (
        "[0, 3, 6, 9]\n"
        "[0, 0.25, 0.5, 0.75, 1]\n"
        "[[1, 2],\n"
        " [3, 4],\n"
        " [10, 20],\n"
        " [30, 40]]\n"
        "[[1, 2, 10, 20],\n"
        " [3, 4, 30, 40]]\n"
        "[2, 2, 2]\n"
        "[[2, 1],\n"
        " [4, 3]]\n"
        "[[1, 2],\n"
        " [1, 2],\n"
        " [3, 4],\n"
        " [3, 4]]\n"
        "[3, 7]\n"
        "[1, 4]\n"
        "5\n"
        "[[5, 0],\n"
        " [0, 6]]\n"
        "[[0, 1],\n"
        " [1, 0],\n"
        " [1, 1]]\n"
        "[1, 2, 3]\n"
        "[0, 1, 2, 3]\n"
        "true\n"
    ),
    "02-intermediate/24-matrices.sl": (
        "[[1, 2, 3],\n [4, 5, 6]]\n[2, 3]\n6\n6\n[[1, 2, 3],\n [5, 6, 7]]\ntrue\nfalse\n"
        "[[-1.5, 2, 3],\n [5, 6, 7]]\n[true, false]\n[[0, 0],\n [0, 0]]\n[0.5, 0.5, 0.5]\n"
        "[true, true]\nint32\n[[1, 2],\n [3, 4]]\n[7, 8, 9]\n[7, 8, 9]\n[[1, 2], [3, 4]]\n[[7],\n"
        " [8],\n [9]]\n"
        "Err(MatrixError { reason: Ragged, message: matrix.from_rows: the row at [1] has length 1, but the first row has length 2 })\n"
        "Err(MatrixError { reason: Conversion, message: matrix.from_list: the value 300 at [1] has no exact int8 })\n"
    ),
    "02-intermediate/13-decorators.sl": "called\nregistered\n42\ndefault\n",
    "04-expert/20-effects.sl": (
        "hello, mocked\nfallback\nchoice cleanup\n15\nchoice cleanup\nchoice cleanup\nchoice cleanup\n23\n"
        "guarded cleanup\nguarded cleanup\nguarded cleanup\n-2\n"
    ),
    "04-expert/20b-effects-result-catch.sl": "3\n9\n",
    "04-expert/23-linear-types.sl": (
        "[done, cancelled: ana has only 30]\n{ana: 30, bia: 90}\ndone\ncancelled: ana has only 30\n\n3 names\n"
    ),
    "04-expert/20c-effect-input.sl": "Request: name?\nHello, Ada!\n",
    "04-expert/20d-effect-clauses.sl": (
        "the place\nname: empty line\nplace: empty line\nAda from London!\nplace: empty line\nno place\n"
    ),
    "04-expert/20e-effect-values.sl": "Ana: [12]\nBia: []\ntea costs 12, gift free\n",
    "04-expert/20f-effect-places.sl": (
        "any(5) buys all(3, 4), total 3, no basket\ntoo small: any(1), total 3, no basket\nno budget\n"
    ),
    "04-expert/21-async-await.sl": "user-1\nuser-2\n",
    "04-expert/21a-async-tasks.sl": "25\n49\n",
    "04-expert/21c-async-files.sl": "4\nolá\nIsDirectory\n",
    "04-expert/21d-child-processes.sl": "one\ntwo\ntrue\nexit 3: oops\n3\nhi\nping\ntrue\nsignal 15\nNotFound\n",
    "04-expert/21e-shared-memory.sl": "true\ntrue\n500500\nNotFound\n",
    "04-expert/21g-tcp-server.sl": "second: 42\nfirst: 6\nAddressInUse\nClosed\nConnectionRefused\n",
    "04-expert/21h-time-limits.sl": "no result after 50ms\nanswered\nhello Ana\nsoup: the kitchen is clean\n"
    "soup is ready\nfish: the kitchen is clean\nfish is ready\nsoup: the kitchen is clean\nsoup is ready\n"
    "fish: the kitchen is clean\nno result after 100ms\n",
    "04-expert/21n-task-groups.sl": "user 7: closed\nrights of 7: closed\nvisit counted\nuser 7, rights of 7\n"
    "user 0: closed\nrights of 0: closed\nno such user\nuser 8: closed\nvisit counted\nrights of 8: closed\n"
    "no result after 500ms\n",
    "04-expert/21j-stopping-a-service.sl": "true\nare you there?\nConnectionRefused\nthe counter is saved\n",
    "04-expert/21m-http.sl": (
        '[{"name":"Bia","age":30}]\n210\n201 {"name":"Ana","age":41}\nBia is 30\nAna is 41\n400 false\n404\n'
        "/users\nBadUrl\nstopped\n"
    ),
    "04-expert/21o-http-async-adapter.sl": HTTP_ADAPTER_OUTPUT,
    "04-expert/21p-http-sync-adapter.sl": HTTP_ADAPTER_OUTPUT,
    "04-expert/21l-tls.sl": "hello Ana\nTlsFailed: the certificate of '127.0.0.1' is for another name\n"
    "TlsFailed: the certificate of 'localhost' comes from nobody that this program trusts\ndone\n",
    "04-expert/21i-worker-pools.sl": "1479\nErr(WorkerError { reason: Failed, message: 501 is more than 500 })\n"
    "a new worker starts\nno result after 200ms\nOk(9)\n",
    "04-expert/21f-workers.sl": "168 primes from 0 to 999\n135 primes from 1000 to 1999\n"
    "127 primes from 2000 to 2999\n120 primes from 3000 to 3999\nred\ngreen\nblue\ntogether: 3000\n"
    "Trapped: Runtime error: list.get: index 2 out of range for length 2\n9\nFailed: no numbers\n",
    "04-expert/21k-async-sqlite.sl": "1\n2\n[Note { id: 2, text: read a book }]\n{text: water the plants}\n"
    "{text: read a book}\n[{notes: 2}]\n",
    "04-expert/21b-generators.sl": "10\n11\n12\n4\n5\n100\n101\n102\n0: Ana\n1: Bia\nlines released\n[1, 4, 9]\n",
    "04-expert/26-iterators.sl": "1\n2\n2\n3\n",
    "04-expert/27-lazy-pipeline.sl": "Pipeline ready\nScaling 1\nScaling 2\n[10, 20]\n",
    "04-expert/27b-pipeline-stages.sl": "[Ana, Caio]\n[3, 4, 5]\n10\nh\né\n10\n[20, 30]\ntrue\n",
    "04-expert/28-c-ffi.sl": "5\n42\nSigil has 5 letters; pi is 3.14\n31\ntrue\ntrue\n70\n65\n",
    "04-expert/28b-c-callbacks.sl": "aabcckll\nllkccbaa\n",
    "04-expert/28c-c-structs.sl": "player 2: 9.25\nplayer 1: 7.5\nplayer 3: 3\ntrue\n",
    "04-expert/33-comptime.sl": "[1, 2, 4, 8, 16, 32, 64, 128]\n[0, 0.3826834323650898, 0.7071067811865475, 0.9238795325112867, 1]\n"
    "2 3 5 7 11 13 17 19 23 29 31 37\ntrue\n1000001\n81\n"
    "{web: Route { name: web, rules: [Port { number: 8080 }] }, all: Route { name: all, rules: [Every] }}\n"
    "[2, 2, 2]\n[3, 3]\n",
    "04-expert/29-pure-functions.sl": "2\n480\n[100, 300]\n[5]\n[360, 120]\n[301, 101]\n150\nCarts: [2 prices]\n[300, 100]\n",
    "04-expert/31-refinement-types.sl": "web:8080\nmail:25\nName requires 0 < len(value) <= 12\n"
    "Port requires 1 <= value <= 65535\n8081\n[22, 8081, 8080]\nboth are ports\n7\n3\n",
    "04-expert/30b-loop-contracts.sl": "5050\n9\n35\n",
    "04-expert/30c-recursion-contracts.sl": "12\n3\n2\n1\ntrue\n",
    "04-expert/30d-tail-recursion.sl": "0\n50000005000000\n",
    "04-expert/30-contracts.sl": "Account { owner: ana, balance: 70 }\nOk(Account { owner: ana, balance: 60 })\n"
    "Err(ana has only 100)\n9\n1\n",
    "04-expert/32-static-verification.sl": "2147483323\n100\n1\n25\n22\n22\ntrue\n5050\n",
    "04-expert/32a-verified-lists.sl": "12 to 95\n1\n-1\n[2, 200]\n[4, 3]\n",
    "04-expert/32b-verified-strings.sl": "30\n2\n1\nUser { name: nobody, city: unknown }\n",
    "04-expert/32c-lemmas.sl": "5050\n5050\n9\n10\n",
    "04-expert/34-web-service/main.sl": "401\n403\n1 milk\n2 bread\n2 new notes\n"
    'notes?limit=1: 200 [{"id":1,"text":"milk"}]\n'
    "notes?limit=x: 400 limit: cannot parse 'x' as int64\n"
    'notes/2: 200 {"id":2,"text":"bread"}\n'
    "notes/9: 404 no such note\nnowhere: 404 not found\nsave: 200 milk\nbread\neggs\nflour\n"
    'about: 200 [package]\nname = "notes"\nversion = "0.1.0"\n'
    "400 text: expected a text but got 1\n",
}


def _passing_examples() -> list[object]:
    cases = []
    included = set()
    excluded = MODULE_SUPPORT_FILES | RESERVED_FEATURES.keys() | SEMANTIC_FAILURES.keys() | CODEGEN_FAILURES.keys()
    for path in sorted(EXAMPLES_DIR.rglob("*.sl")):
        example = path.relative_to(EXAMPLES_DIR).as_posix()
        if example in excluded:
            continue
        included.add(example)
        cases.append(pytest.param(path, id=example))
    expected = EXPECTED_OUTPUTS.keys() | EXPECTED_EXIT_CODES.keys()
    missing = expected - included
    assert not missing, f"Expected runnable examples missing or excluded: {sorted(missing)}"
    uncovered = included - expected
    assert not uncovered, f"Runnable examples without an output or exit code expectation: {sorted(uncovered)}"
    return cases


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_missing_expected_example_fails_collection(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(EXPECTED_OUTPUTS, "missing-example.sl", "")
    with pytest.raises(AssertionError, match="missing-example.sl"):
        _passing_examples()


def test_runnable_example_without_expectation_fails_collection(monkeypatch: pytest.MonkeyPatch) -> None:
    example = "01-basics/02-variables.sl"
    monkeypatch.delitem(EXPECTED_EXIT_CODES, example)
    with pytest.raises(AssertionError, match=example):
        _passing_examples()


def _compile_and_run(path: Path, build_dir: Path, *options: str) -> subprocess.CompletedProcess[str]:
    compile_result = subprocess.run(
        [
            sys.executable,
            "-m",
            "src.main",
            str(path),
            "--build-dir",
            str(build_dir),
            *options,
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=600,  # A slow machine that runs other tests too
    )

    assert compile_result.returncode == 0, f"{path} {options}:\n{compile_result.stdout}\n{compile_result.stderr}"

    executable = build_dir / path.stem
    return subprocess.run(
        [str(executable)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        input="",
        check=False,
        timeout=30,
    )


@pytest.fixture(scope="module")
def build_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """One folder for the examples of all workers: the compiler builds the C runtime there once, behind a lock."""
    folder = tmp_path_factory.getbasetemp()
    if "PYTEST_XDIST_WORKER" in os.environ:
        folder = folder.parent
    folder /= "examples"
    folder.mkdir(exist_ok=True)
    return folder


@pytest.mark.parametrize("path", _passing_examples())
def test_passing_example_executes(path: Path, build_dir: Path, tmp_path: Path) -> None:
    if path.stem == "main":  # Several projects have one, and the workers would replace each other's files.
        build_dir = tmp_path
    run_result = _compile_and_run(path, build_dir)
    relative_path = path.relative_to(EXAMPLES_DIR).as_posix()
    expected_exit_code = EXPECTED_EXIT_CODES.get(relative_path, 0)
    assert run_result.returncode == expected_exit_code, (
        f"{path}: expected exit {expected_exit_code}, got {run_result.returncode}"
    )
    if relative_path in EXPECTED_OUTPUTS:
        assert run_result.stdout == EXPECTED_OUTPUTS[relative_path]

    if shutil.which("opt") is not None:
        optimized = _compile_and_run(path, build_dir, "--optimize")
        assert (optimized.returncode, optimized.stdout, optimized.stderr) == (
            run_result.returncode,
            run_result.stdout,
            run_result.stderr,
        )
