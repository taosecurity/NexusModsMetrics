r"""SiteKit examples pipeline (DESIGN.md section 11): run a pinned PMT tool, clean its output and write public-safe
example files that pages show with `@example <set>/<id>`.

    python -I tools\sitekit\sitekit.py examples run <project>\examples\<set>.json [--dry-run]

A set file is private (its swap map names real mods and paths) and lives at <project>\examples\<set>.json. Its outputs
go to <project>\examples\<set>\<id>.txt, plus <set>\_run.json (tool, version, date, ids; no paths). Each run is
`[program, *args]` with no shell, in the set's workdir, with no input and a 600-second limit. Its text then goes
through: CRLF to LF, drop the first `drop_first` lines, drop lines matching a `drop` pattern, `swap` pairs (longest
first), `swap_re` pairs. The leak scan then checks every line for the set's `leak` words (any case), the DENY terms of
tools\pagekit\deny.py and the private-name patterns of tools\sitestyle\check_style.py. Outputs are written only when
every run passes (all or nothing); an output whose text didn't change keeps its bytes.

From Python: examples.run(set_file, resolver=None, dry_run=False). A resolver is `resolver(tool) -> (program, version)`
where program is a path or a list (the command before the args); tests pass a stand-in script this way. The default
resolver runs the pinned release through tools\pmt\pmt_get.py.

Exit codes of the command: 0 written (or nothing to change), 1 a run failed or leaked, 2 a bad set file.
"""
import datetime
import importlib.util
import json
import logging
import os
import re
import subprocess
import sys

KIT = os.path.dirname(os.path.abspath(__file__))
if KIT not in sys.path:
    sys.path.insert(0, KIT)
sys.dont_write_bytecode = True
import sitekit  # noqa: E402  (the kit's own sitekit.py, next to this file)

log = logging.getLogger("sitekit")

TIMEOUT = 600
NAME_RX = re.compile(r"^[\w-]+$")
VAR_RX = re.compile(r"\{([A-Za-z_]\w*)\}")
SET_KEYS = {"schema", "tool", "workdir", "vars", "drop_first", "drop", "swap", "swap_re", "leak", "runs"}
RUN_KEYS = {"id", "args", "exit", "stream"}
STREAMS = ("stdout", "both")
RUN_FILE = "_run.json"
PMT_GET = os.path.join(sitekit.TOOLS, "pmt", "pmt_get.py")
CHECK_STYLE = os.path.join(sitekit.TOOLS, "sitestyle", "check_style.py")


class SetError(Exception):
    """A bad set file (schema, unknown variable, unknown tool): exit 2."""


class RunError(Exception):
    """One or more runs failed or leaked: exit 1. .errors holds one message per problem."""

    def __init__(self, errors):
        super().__init__(f"{len(errors)} problem(s)")
        self.errors = errors


def _load_by_path(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def private_patterns():
    """check_style.PRIVATE as (label, compiled pattern)."""
    cs = _load_by_path("sitekit_examples_check_style", CHECK_STYLE)
    return [(label, re.compile(pat)) for label, pat in cs.PRIVATE]


def pmt_resolver(tool):
    """(program, version) of the release pmt_get pins for tool; a .py entry runs with this Python."""
    pg = _load_by_path("sitekit_examples_pmt_get", PMT_GET)
    try:
        pins = pg.load_pins()
        version = pg.pin_of(tool, pins)["version"]
        entry = str(pg.get(tool, pins=pins))
    except pg.PinError as e:
        raise SetError(f"tool {tool!r}: {e}")
    if entry.lower().endswith(".py"):
        return [sys.executable, "-I", entry], version
    return entry, version


# ---------------------------------------------------------------- the set file

def _str_list(v, where):
    if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
        raise SetError(f"{where} must be a list of strings")
    return v


def _pairs(v, where):
    if not isinstance(v, list) or not all(isinstance(p, list) and len(p) == 2 and all(isinstance(x, str) for x in p)
                                          for p in v):
        raise SetError(f'{where} must be a list of ["from", "to"] string pairs')
    return v


def _regex(pat, where):
    try:
        return re.compile(pat)
    except re.error as e:
        raise SetError(f"{where}: bad pattern {pat!r}: {e}")


def fill(text, vars_, where):
    """{name} filled from vars_; an unknown name is an error."""
    def one(m):
        if m.group(1) not in vars_:
            raise SetError(f"{where}: unknown variable {{{m.group(1)}}} (known: {', '.join(sorted(vars_))})")
        return vars_[m.group(1)]
    return VAR_RX.sub(one, text)


def load_set(set_file):
    """The checked set: a dict with the set name, output folder and everything filled and compiled."""
    if not os.path.isfile(set_file):
        raise SetError(f"no set file {set_file}")
    name = os.path.splitext(os.path.basename(set_file))[0]
    if not set_file.lower().endswith(".json") or not NAME_RX.match(name):
        raise SetError(f"{set_file}: a set file is <set>.json, where <set> is letters, digits, _ and - only")
    try:
        with open(set_file, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError) as e:
        raise SetError(f"can't read {set_file}: {e}")
    if not isinstance(d, dict):
        raise SetError(f"{set_file}: the set file must be a JSON object")
    unknown = sorted(set(d) - SET_KEYS)
    if unknown:
        raise SetError(f"{set_file}: unknown key(s) {unknown} (known: {sorted(SET_KEYS)})")
    if d.get("schema") != 1:
        raise SetError(f'{set_file}: "schema" must be 1')
    for k in ("tool", "workdir"):
        if not isinstance(d.get(k), str) or not d[k]:
            raise SetError(f'{set_file}: "{k}" must be a non-empty string')
    if not os.path.isabs(d["workdir"]):     # relative would follow the caller's current folder (A7 round 4)
        raise SetError(f'{set_file}: "workdir" must be a full path, such as D:\\Work\\<set>')
    vars_ = d.get("vars", {})
    if not isinstance(vars_, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in vars_.items()):
        raise SetError(f'{set_file}: "vars" must be an object of strings')
    if "work" in vars_:
        raise SetError(f'{set_file}: "work" is built in (the workdir); pick another variable name')
    vars_ = dict(vars_, work=d["workdir"])
    drop_first = d.get("drop_first", 0)
    if not isinstance(drop_first, int) or isinstance(drop_first, bool) or drop_first < 0:
        raise SetError(f'{set_file}: "drop_first" must be a whole number, 0 or more')
    drop = [_regex(p, f'{set_file}: "drop"') for p in _str_list(d.get("drop", []), f'{set_file}: "drop"')]
    swap = [(fill(a, vars_, f'{set_file}: "swap"'), fill(b, vars_, f'{set_file}: "swap"'))
            for a, b in _pairs(d.get("swap", []), f'{set_file}: "swap"')]
    if any(not a for a, _ in swap):
        raise SetError(f'{set_file}: "swap": a pair has an empty "from"')
    swap.sort(key=lambda p: -len(p[0]))     # longest first (stable for equal lengths)
    swap_re = [(_regex(a, f'{set_file}: "swap_re"'), b) for a, b in _pairs(d.get("swap_re", []), f'{set_file}: "swap_re"')]
    leak = [w for w in _str_list(d.get("leak", []), f'{set_file}: "leak"') if w]
    runs_in = d.get("runs")
    if not isinstance(runs_in, list) or not runs_in:
        raise SetError(f'{set_file}: "runs" must be a non-empty list')
    runs, seen = [], set()
    for i, r in enumerate(runs_in, 1):
        where = f"{set_file}: run {i}"
        if not isinstance(r, dict):
            raise SetError(f"{where} must be an object")
        bad = sorted(set(r) - RUN_KEYS)
        if bad:
            raise SetError(f"{where}: unknown key(s) {bad} (known: {sorted(RUN_KEYS)})")
        rid = r.get("id")
        if not isinstance(rid, str) or not NAME_RX.match(rid) or rid.startswith("_"):
            raise SetError(f'{where}: "id" must be letters, digits, _ and - only, not starting with _')
        if rid in seen:
            raise SetError(f"{where}: id {rid!r} is used twice")
        seen.add(rid)
        args = [fill(a, vars_, f"{where} ({rid}) args") for a in _str_list(r.get("args", []), f"{where} args")]
        exits = r.get("exit", [0])
        if not isinstance(exits, list) or not exits or not all(isinstance(x, int) and not isinstance(x, bool)
                                                                 for x in exits):
            raise SetError(f'{where}: "exit" must be a non-empty list of whole numbers')
        stream = r.get("stream", "stdout")
        if stream not in STREAMS:
            raise SetError(f'{where}: "stream" must be one of {list(STREAMS)}')
        runs.append({"id": rid, "args": args, "exit": exits, "stream": stream})
    return {"name": name, "file": set_file, "out": os.path.join(os.path.dirname(os.path.abspath(set_file)), name),
            "tool": d["tool"], "workdir": d["workdir"], "drop_first": drop_first, "drop": drop, "swap": swap,
            "swap_re": swap_re, "leak": leak, "runs": runs}


# ---------------------------------------------------------------- running and cleaning

def clean(text, s):
    """The output text after CRLF to LF, drop_first, drop, swap and swap_re, ending in one LF."""
    lines = text.replace("\r\n", "\n").split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    lines = [ln for ln in lines[s["drop_first"]:] if not any(p.search(ln) for p in s["drop"])]
    text = "\n".join(lines)
    for a, b in s["swap"]:
        text = text.replace(a, b)
    for rx, b in s["swap_re"]:
        text = rx.sub(b, text)
    return text.rstrip("\n") + "\n"


def leak_hits(text, leak, deny, private):
    """(line number, word) of each leak word (any case), DENY term (as the build checks it) and private pattern."""
    hits = []
    for n, ln in enumerate(text.split("\n"), 1):
        low = ln.lower()
        hits += [(n, w) for w in leak if w.lower() in low]
        hits += [(n, w) for w in sitekit.deny_hits(ln, deny, [])]
        hits += [(n, f"{label}: {m.group(0)}") for label, rx in private for m in rx.finditer(ln)]
    return hits


def run_one(prefix, r, workdir):
    """(exit code, text) of one run; raises RunError on a missing program or the time limit."""
    cmd = prefix + r["args"]
    log.info("run %s: %s (in %s)", r["id"], cmd, workdir)
    try:
        p = subprocess.run(cmd, cwd=workdir, stdin=subprocess.DEVNULL, capture_output=True, timeout=TIMEOUT)
    except FileNotFoundError as e:
        raise RunError([f"{r['id']}: can't start {prefix[0]}: {e}"])
    except subprocess.TimeoutExpired:
        raise RunError([f"{r['id']}: no result in {TIMEOUT} seconds"])
    out = p.stdout.decode("utf-8", errors="replace")
    if r["stream"] == "both":
        err = p.stderr.decode("utf-8", errors="replace")
        out = out + ("" if not out or out.endswith("\n") else "\n") + err
    return p.returncode, out, p.stderr.decode("utf-8", errors="replace")


def read_bytes(path):
    try:
        with open(path, "rb") as f:
            return f.read()
    except FileNotFoundError:
        return None


def run(set_file, resolver=None, dry_run=False, today=None):
    """Run a set. Returns a list of (id or _run.json, state) with state "new", "changed" or "unchanged" (with dry_run
    True nothing is written). Raises SetError for a bad set file, RunError when any run fails or leaks."""
    s = load_set(set_file)
    program, version = (resolver or pmt_resolver)(s["tool"])
    prefix = list(program) if isinstance(program, (list, tuple)) else [str(program)]
    if not os.path.isdir(s["workdir"]):
        os.makedirs(s["workdir"], exist_ok=True)    # the tool's own scratch folder, never public
    deny, private = sitekit.load_deny(), private_patterns()
    errors, texts = [], {}
    for r in s["runs"]:
        try:
            code, raw, err = run_one(prefix, r, s["workdir"])
        except RunError as e:
            errors += e.errors
            continue
        if code not in r["exit"]:
            tail = err.strip().splitlines()[-3:]
            errors.append(f"{r['id']}: exit code {code}, expected {r['exit']}" + (f" (stderr: {' | '.join(tail)})"
                                                                                  if tail else ""))
            continue
        text = clean(raw, s)
        for n, word in leak_hits(text, s["leak"], deny, private):
            errors.append(f"{r['id']}: line {n}: private word {word!r} left after the swaps")
        texts[r["id"]] = text
    for rid in texts:
        for _, word in leak_hits(rid, s["leak"], deny, private):
            errors.append(f"{rid}: the run id holds the private word {word!r}")
    if errors:
        raise RunError(errors)
    states, data = [], {}
    for rid, text in texts.items():
        data[rid + ".txt"] = text.encode("utf-8")
    ids = [r["id"] for r in s["runs"]]
    changed = any(read_bytes(os.path.join(s["out"], f)) != b for f, b in data.items())
    old_run = read_bytes(os.path.join(s["out"], RUN_FILE))
    try:
        old = json.loads(old_run.decode("utf-8")) if old_run else {}
    except ValueError:
        old = {}
    meta = {"tool": s["tool"], "version": version, "ids": ids}
    if not changed and all(old.get(k) == v for k, v in meta.items()) and old.get("date"):
        data[RUN_FILE] = old_run     # nothing changed: keep the old date and bytes
    else:
        date = today or datetime.date.today().isoformat()
        data[RUN_FILE] = (json.dumps({"tool": s["tool"], "version": version, "date": date, "ids": ids}, indent=2)
                          + "\n").encode("utf-8")
    for f, b in data.items():
        cur = read_bytes(os.path.join(s["out"], f))
        state = "new" if cur is None else ("unchanged" if cur == b else "changed")
        states.append((f, state))
        if not dry_run and state != "unchanged":
            sitekit.write_if_changed(os.path.join(s["out"], f), b)
            log.info("wrote %s", os.path.join(s["out"], f))
    stale = sorted(f for f in (os.listdir(s["out"]) if os.path.isdir(s["out"]) else [])
                   if f.endswith(".txt") and f not in data)
    for f in stale:
        states.append((f, "stale"))
    return states


def cmd_run(a, resolver=None):
    try:
        states = run(a.set_file, resolver=resolver, dry_run=a.dry_run)
    except SetError as e:
        print(f"ERROR: {e}")
        return 2
    except RunError as e:
        for msg in e.errors:
            print(f"ERROR: {msg}")
        print(f"EXAMPLES FAILED: {len(e.errors)} problem(s); nothing written.")
        return 1
    verb = "would write" if a.dry_run else "wrote"
    for f, state in states:
        if state == "stale":
            print(f"warning: {f} is not a run of this set any more (not deleted)")
        elif state != "unchanged":
            print(f"{verb} {f} ({state})")
    n = sum(1 for _, st in states if st in ("new", "changed"))
    print(f"RESULT: {n} file(s) {'to change (dry run, nothing written)' if a.dry_run else 'written'}, "
          f"{sum(1 for _, st in states if st == 'unchanged')} unchanged")
    return 0
