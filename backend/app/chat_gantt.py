"""Gantt charts and timelines in a CHAT answer (a fenced ```gantt or ```timeline block of JSON): the schema, the dates CODE works
out, and the server's check of every date the AI says it took from a source.

THE AI WRITES DATA, CODE COMPUTES. A block holds tasks (or events) with the dates and durations the AI read, each with its basis:
"stated" (taken from a cited passage), "calculated" (to be worked out) or "owner assumption". Code, never the AI:
  * works out a missing date or duration (`CONVENTION`: calendar days; finish = start + N days; a task that follows others starts on
    the latest finish date of what it follows, or on the date of an anchor it follows);
  * works out the critical path and the total and free float, ONLY when every task has a duration and at least one dependency is
    given; otherwise it says which durations are missing and draws no critical path;
  * looks for every date and duration the AI gives, WHATEVER its basis, in the passages the task (or the block) cites: found / not
    found (working days never match a calendar duration; a numeric date whose day and month are both 12 or less says its order was
    assumed). A value code works out from an input not found, or from such a result, is "worked out by code from an unchecked
    input" (`from_unchecked`), never plain "by code"; only a date code itself works out is "calculated". A date not found is
    shown with a "not found in the source" mark, never hidden; a task with no date is listed as "date not stated", never invented.
The results go to the message's `visual_checks` record of the block (keyed by its hash, `chat_visual_blocks.checked_block`), under
`schedule`. THE SCREEN SHOWS "calculated by code" ONLY FROM THAT RECORD; the block's own text is never read for a check.

The way back: CHAT_GANTT_ENABLED=false (a ```gantt or ```timeline block is then not drawn, and the prompt does not offer it).
"""

from __future__ import annotations

import re
from datetime import date, timedelta

from .chat_visual_blocks import (
    _json,
    _label,
    _opt_label,
    _sources,
    check_numbers,
    numbers_in,
)

CONVENTION = (
    "calendar days; finish = start + N days; a task that follows others starts on the latest finish date of what it "
    "follows (or on the date of an anchor it follows); for the critical path a stated start is a start-no-earlier-than date"
)
BASES = ("stated", "calculated", "owner assumption")
MAX_TASKS = 80
MAX_GROUPS = 30
MAX_GROUP_DEPTH = 4
MAX_ANCHORS = 10
MAX_NOTES = 5
MAX_DEPENDS = 12
MAX_DURATION = 3650
MAX_EVENTS = 60
MAX_LANES = 12

_GANTT_KEYS = {"title", "groups", "tasks", "anchors", "notes", "sources", "check"}
_TIMELINE_KEYS = {"title", "lanes", "events", "anchors", "notes", "sources", "check"}
_GROUP_KEYS = {"id", "label", "parent"}
_ANCHOR_KEYS = {"id", "label", "date", "basis"}
_TASK_DATES = (
    "start",
    "finish",
    "baseline_start",
    "baseline_finish",
    "actual_start",
    "actual_finish",
)
_TASK_KEYS = {
    "id",
    "label",
    "group",
    "duration_days",
    "milestone",
    "depends",
    "date_basis",
    "sources",
    *_TASK_DATES,
}
_EVENT_KEYS = {"id", "label", "lane", "date", "date_basis", "sources"}
_ISO = re.compile(r"\d{4}-\d{2}-\d{2}")


def enabled() -> bool:
    from .config import settings

    return bool(getattr(settings, "chat_gantt_enabled", True))


# ------------------------------------------------------------------------------------------------------------ the schema


def _iso(v) -> tuple[bool, str | None]:
    """(ok, ISO date): absent is fine (None); present must be a real calendar date written YYYY-MM-DD."""
    if v is None:
        return True, None
    if not isinstance(v, str) or not _ISO.fullmatch(v):
        return False, None
    try:
        d = date.fromisoformat(v)
    except ValueError:
        return False, None
    return 1900 <= d.year <= 2200, v


def _basis(v) -> str | None:
    if v is None:
        return "stated"
    return v if v in BASES else None


def _ids(raw, limit: int, keys: set[str], item) -> list[dict] | None:
    """A list of at most `limit` objects with only `keys`, each rebuilt by `item` and with a unique id; None when not valid."""
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > limit:
        return None
    out: list[dict] = []
    for x in raw:
        if not isinstance(x, dict) or set(x) - keys:
            return None
        got = item(x)
        if got is None or any(o["id"] == got["id"] for o in out):
            return None
        out.append(got)
    return out


#: A schedule NAME (a bar, a group, a milestone, an event, the title) is the document's own activity name, not a judgement: it may be
#: a long phrase with any words (8 Dec 2026, live: "Commencement of Site preparation & Office Construction" is seven words, and the
#: chart-label rule of 6 words / 40 characters / no "not", "so", "under" refused the whole Gantt chart). Ids keep the strict rule.
NAME_MAX = 120
TITLE_MAX = 160
#: A note is an explanation under the chart: sentences are fine. A note that is not one is dropped alone, never the chart.
NOTE_MAX = 400
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
#: A bar is never a verdict: a NAME holding a verdict word is refused (the chart falls back to a table that says why). Ordinary words
#: of activity names ("not", "so", "under", "since") are not verdicts. Notes are explanations and are not checked for them.
_VERDICT = re.compile(
    r"\b(fail(s|ed|ing|ure)?|pass(es|ed)?|reject(s|ed)?|accept(s|ed|able)?|unacceptable|compl(y|ies|iant|iance)|non-?compliant|"
    r"violat(e|es|ed|ion))\b", re.IGNORECASE)


def _name(v, limit: int = NAME_MAX, verdicts: bool = False) -> str | None:
    if isinstance(v, bool) or not isinstance(v, (str, int, float)):
        return None
    s = " ".join(_CONTROL.sub(" ", str(v)).split())
    if not s or len(s) > limit or (not verdicts and _VERDICT.search(s)):
        return None
    return s


def _opt_name(o: dict, key: str, limit: int = NAME_MAX) -> tuple[bool, str | None]:
    v = o.get(key)
    if v is None or (isinstance(v, str) and not v.strip()):
        return True, None
    got = _name(v, limit)
    return got is not None, got


def _group(g: dict) -> dict | None:
    gid, label = _label(g.get("id")), _name(g.get("label"))
    ok, parent = _opt_label(g, "parent")
    if gid is None or label is None or not ok:
        return None
    return {"id": gid, "label": label, **({"parent": parent} if parent else {})}


def _groups_ok(groups: list[dict]) -> bool:
    """Every parent is a group of the block; no group is its own ancestor; at most MAX_GROUP_DEPTH levels."""
    parent = {g["id"]: g.get("parent") for g in groups}
    for gid in parent:
        seen, cur = [gid], parent[gid]
        while cur is not None:
            if cur not in parent or cur in seen or len(seen) >= MAX_GROUP_DEPTH:
                return False
            seen.append(cur)
            cur = parent[cur]
    return True


def _anchor(a: dict) -> dict | None:
    aid, label = _label(a.get("id")), _name(a.get("label"))
    ok, when = _iso(a.get("date"))
    basis = _basis(a.get("basis"))
    if aid is None or label is None or not ok or when is None or basis is None:
        return None
    return {"id": aid, "label": label, "date": when, "basis": basis}


def _pair_ok(task: dict, a: str, b: str) -> bool:
    return not (task.get(a) and task.get(b) and task[b] < task[a])


def _task(t: dict) -> dict | None:
    tid, label = _label(t.get("id")), _name(t.get("label"))
    ok_group, group = _opt_label(t, "group")
    basis = _basis(t.get("date_basis"))
    srcs = _sources(t.get("sources"))
    if tid is None or label is None or not ok_group or basis is None or srcs is None:
        return None
    out: dict = {"id": tid, "label": label}
    if group:
        out["group"] = group
    for key in _TASK_DATES:
        ok, when = _iso(t.get(key))
        if not ok:
            return None
        if when:
            out[key] = when
    dur, milestone = t.get("duration_days"), t.get("milestone", False)
    if dur is not None and (
        isinstance(dur, bool)
        or not isinstance(dur, int)
        or not 0 <= dur <= MAX_DURATION
    ):
        return None
    if not isinstance(milestone, bool) or (milestone and dur not in (None, 0)):
        return None
    if dur is not None:
        out["duration_days"] = dur
    if milestone:
        out["milestone"] = True
    deps = t.get("depends", [])
    if (
        not isinstance(deps, list)
        or len(deps) > MAX_DEPENDS
        or any(_label(d) is None for d in deps)
        or len({str(d).strip() for d in deps}) != len(deps)
    ):
        return None
    if deps:
        out["depends"] = [str(d).strip() for d in deps]
    if not all(
        _pair_ok(out, a, b)
        for a, b in (
            ("start", "finish"),
            ("baseline_start", "baseline_finish"),
            ("actual_start", "actual_finish"),
        )
    ):
        return None
    if (
        milestone
        and out.get("start")
        and out.get("finish")
        and out["start"] != out["finish"]
    ):
        return None
    out["date_basis"] = basis
    out["sources"] = srcs
    return out


def _acyclic(tasks: list[dict]) -> bool:
    return topo_order(tasks) is not None


def topo_order(tasks: list[dict]) -> list[str] | None:
    """Task ids in an order where every task comes after the tasks it depends on (anchors are not tasks); None on a cycle."""
    ids = [t["id"] for t in tasks]
    preds = {t["id"]: [d for d in t.get("depends", []) if d in ids] for t in tasks}
    order: list[str] = []
    left = list(ids)
    while left:
        ready = [i for i in left if all(p in order for p in preds[i])]
        if not ready:
            return None
        order += ready
        left = [i for i in left if i not in ready]
    return order


def _common(o: dict) -> tuple[bool, dict]:
    """The title, anchors, notes and sources every schedule block may carry."""
    ok, title = _opt_name(o, "title", TITLE_MAX)
    anchors = _ids(o.get("anchors"), MAX_ANCHORS, _ANCHOR_KEYS, _anchor)
    srcs = _sources(o.get("sources"))
    notes_raw = o.get("notes", [])
    notes_raw = notes_raw if isinstance(notes_raw, list) else [notes_raw]
    notes = [n for n in (_name(x, NOTE_MAX, verdicts=True) for x in notes_raw) if n][:MAX_NOTES]
    if not ok or anchors is None or srcs is None:
        return False, {}
    return True, {"title": title, "anchors": anchors, "notes": notes, "sources": srcs}


def _shape(common: dict, body: dict) -> dict:
    spec: dict = {"title": common["title"]} if common["title"] else {}
    spec.update(body)
    for key in ("anchors", "notes"):
        if common[key]:
            spec[key] = common[key]
    spec["sources"] = common["sources"]
    return spec


def parse_gantt(raw: str) -> dict | None:
    """The Gantt chart, rebuilt from its validated fields; None when it is not one (unknown key, bad date, finish before start, a
    dependency on an unknown id, a cycle, too many items, a label that is a sentence)."""
    o = _json(raw)
    if o is None or set(o) - _GANTT_KEYS:
        return None
    ok, common = _common(o)
    groups = _ids(o.get("groups"), MAX_GROUPS, _GROUP_KEYS, _group)
    tasks = _ids(o.get("tasks"), MAX_TASKS, _TASK_KEYS, _task)
    if not ok or groups is None or not tasks or not _groups_ok(groups):
        return None
    group_ids = {g["id"] for g in groups}
    known = {t["id"] for t in tasks} | {a["id"] for a in common["anchors"]}
    if {a["id"] for a in common["anchors"]} & {t["id"] for t in tasks}:
        return None
    for t in tasks:
        if t.get("group") and t["group"] not in group_ids:
            return None
        if any(d not in known or d == t["id"] for d in t.get("depends", [])):
            return None
    if not _acyclic(tasks):
        return None
    return _shape(common, {**({"groups": groups} if groups else {}), "tasks": tasks})


def _event(e: dict) -> dict | None:
    eid, label = _label(e.get("id")), _name(e.get("label"))
    ok_lane, lane = _opt_label(e, "lane")
    ok, when = _iso(e.get("date"))
    basis, srcs = _basis(e.get("date_basis")), _sources(e.get("sources"))
    if (
        eid is None
        or label is None
        or not ok_lane
        or not ok
        or basis is None
        or srcs is None
    ):
        return None
    return {
        "id": eid,
        "label": label,
        **({"lane": lane} if lane else {}),
        **({"date": when} if when else {}),
        "date_basis": basis,
        "sources": srcs,
    }


def parse_timeline(raw: str) -> dict | None:
    """The timeline (events on a date axis in lanes), rebuilt from its validated fields; None when it is not one."""
    o = _json(raw)
    if o is None or set(o) - _TIMELINE_KEYS:
        return None
    ok, common = _common(o)
    lanes = _ids(
        o.get("lanes"),
        MAX_LANES,
        {"id", "label"},
        lambda x: (
            {"id": _label(x.get("id")), "label": _name(x.get("label"))}
            if _label(x.get("id")) and _name(x.get("label"))
            else None
        ),
    )
    events = _ids(o.get("events"), MAX_EVENTS, _EVENT_KEYS, _event)
    if not ok or lanes is None or not events:
        return None
    lane_ids = {lane["id"] for lane in lanes}
    if any(e.get("lane") and e["lane"] not in lane_ids for e in events):
        return None
    return _shape(common, {**({"lanes": lanes} if lanes else {}), "events": events})


# ------------------------------------------------------------------------------------------------------------ code computes


def _d(s: str | None) -> date | None:
    return date.fromisoformat(s) if s else None


def _s(d: date | None) -> str | None:
    return d.isoformat() if d else None


def _known_inputs(t: dict) -> tuple[date | None, date | None, int | None]:
    """The start, finish and duration code may use: an AI date marked "calculated" is not an input (code works it out itself)."""
    dur = 0 if t.get("milestone") else t.get("duration_days")
    if t["date_basis"] == "calculated":
        return None, None, dur
    return _d(t.get("start")), _d(t.get("finish")), dur


def _from_dependencies(t: dict, done: dict, anchors: dict) -> tuple[date | None, str]:
    """The latest finish of what the task follows (or an anchor's date); None when one of them has no date."""
    latest, why = None, ""
    for dep in t.get("depends", []):
        when = anchors.get(dep) or (done.get(dep) or {}).get("finish_d")
        if when is None:
            return None, ""
        if latest is None or when > latest:
            latest, why = (
                when,
                f"{'the date of anchor' if dep in anchors else 'the finish of'} {dep}",
            )
    return latest, why


def _dates_of(t: dict, done: dict, anchors: dict) -> dict:
    """One task's start, finish and duration, with which of them code worked out and how."""
    from_deps = False
    s, f, dur = _known_inputs(t)
    how: list[str] = []
    calc: list[str] = []
    conflicts: list[str] = []
    if s and f:
        if dur is None:
            dur = (f - s).days
            calc.append("duration_days")
            how.append(f"duration = finish - start = {dur} days")
        elif dur != (f - s).days:
            conflicts.append(
                f"the duration ({dur} days) differs from its dates ({(f - s).days} days)"
            )
    elif s and dur is not None:
        f = s + timedelta(days=dur)
        calc.append("finish")
        how.append(f"finish = start + {dur} days")
    elif f and dur is not None:
        s = f - timedelta(days=dur)
        calc.append("start")
        how.append(f"start = finish - {dur} days")
    elif t.get("depends") and dur is not None:
        s, why = _from_dependencies(t, done, anchors)
        if s:
            f = s + timedelta(days=dur)
            calc += ["start", "finish"]
            from_deps = True
            how.append(f"start = {why} ({s.isoformat()}); finish = start + {dur} days")
    return {
        "start_d": s,
        "finish_d": f,
        "duration_days": dur,
        "calculated": calc,
        "how": how,
        "conflicts": conflicts,
        "from_deps": from_deps,
    }


def _late_starts(t: dict, got: dict, done: dict, anchors: dict) -> list[str]:
    """A task said to start before something it follows has finished (a label, never a change)."""
    out = []
    for dep in t.get("depends", []):
        before = anchors.get(dep) or (done.get(dep) or {}).get("finish_d")
        if got["start_d"] and before and got["start_d"] < before:
            out.append(f"it starts before {dep} ({before.isoformat()})")
    return out


def _ai_differs(t: dict, got: dict) -> list[str]:
    """For a task the AI marked "calculated": where the AI's own date is not the date code worked out."""
    if t["date_basis"] != "calculated":
        return []
    out = []
    for key in ("start", "finish"):
        mine = got[f"{key}_d"]
        if t.get(key) and mine and t[key] != mine.isoformat():
            out.append(
                f"{key}: the AI wrote {t[key]}, code worked out {mine.isoformat()}"
            )
    return out


def schedule_dates(
    spec: dict,
    unchecked: frozenset[str] = frozenset(),
    assumed: frozenset[str] = frozenset(),
) -> dict:
    """Every task's dates as code works them out (`CONVENTION`), in dependency order. `unchecked`: the tasks and anchors whose
    own input (a date or duration) was not found in a cited source; a value code works out from one of them, or from a task
    whose own result was, is marked `from_unchecked` ("worked out by code from an unchecked input"), never plain "by code"."""
    anchors = {a["id"]: _d(a["date"]) for a in spec.get("anchors", [])}
    by_id = {t["id"]: t for t in spec["tasks"]}
    done: dict[str, dict] = {}
    for tid in topo_order(spec["tasks"]) or []:
        t = by_id[tid]
        got = _dates_of(t, done, anchors)
        got["conflicts"] += _late_starts(t, got, done, anchors)
        got["ai_differs"] = _ai_differs(t, got)
        upstream = any(
            d in unchecked or (done.get(d) or {}).get("from_unchecked")
            for d in t.get("depends", [])
        )
        got["from_unchecked"] = bool(got["calculated"]) and (
            tid in unchecked or (got["from_deps"] and upstream)
        )
        # `assumed`: the tasks and anchors whose dates are an owner's assumption; a value worked out from one is never plain "by code"
        assumed_up = any(
            d in assumed or (done.get(d) or {}).get("from_assumption")
            for d in t.get("depends", [])
        )
        got["from_assumption"] = bool(got["calculated"]) and (
            tid in assumed or (got["from_deps"] and assumed_up)
        )
        if (
            t["date_basis"] == "calculated"
            and not got["start_d"]
            and not got["finish_d"]
            and (t.get("start") or t.get("finish"))
        ):
            got.update(
                start_d=_d(t.get("start")), finish_d=_d(t.get("finish")), by_ai=True
            )  # drawn as the AI's, labelled
        done[tid] = got
    return done


def critical_path(spec: dict, dates: dict) -> dict:
    """Critical path, total and free float, in calendar days. ONLY when every task has a duration and at least one dependency
    between tasks is given; otherwise the reason (with the tasks whose duration is missing) and no path."""
    tasks = spec["tasks"]
    ids = [t["id"] for t in tasks]
    preds = {t["id"]: [d for d in t.get("depends", []) if d in ids] for t in tasks}
    missing = [i for i in ids if dates[i]["duration_days"] is None]
    if missing:
        return {
            "state": "not_computed",
            "reason": "a duration is missing",
            "missing_duration": missing,
        }
    if not any(preds.values()):
        return {
            "state": "not_computed",
            "reason": "no dependencies between tasks are given",
            "missing_duration": [],
        }
    order = topo_order(tasks) or []
    dur = {i: dates[i]["duration_days"] for i in ids}
    # a start date is a "start no earlier than" date: any start of a task that follows no task, and a STATED start of one that does
    fixed = {
        i: dates[i]["start_d"]
        for i in ids
        if dates[i]["start_d"]
        and (not preds[i] or "start" not in dates[i]["calculated"])
    }
    # an anchor a task follows is a "start no earlier than" date too, also for a task that follows other tasks
    anchor_dates = {a["id"]: _d(a["date"]) for a in spec.get("anchors", [])}
    cons = {i: [fixed[i]] if i in fixed else [] for i in ids}
    for t in tasks:
        cons[t["id"]] += [
            anchor_dates[d] for d in t.get("depends", []) if d in anchor_dates
        ]
    every = [d for v in cons.values() for d in v]
    base = min(every) if every else None
    used_anchors = [
        a
        for a, d in anchor_dates.items()
        if d == base and any(a in t.get("depends", []) for t in tasks)
    ]
    first = [i for i in ids if fixed.get(i) == base]
    counted_from = (
        {
            "date": base.isoformat(),
            "what": f"the date of anchor {used_anchors[0]}"
            if used_anchors
            else f"the start of {first[0]}",
        }
        if base
        else {"date": None, "what": "the start of the first task (no date given)"}
    )
    es: dict[str, int] = {}
    for i in order:
        own = max([(d - base).days for d in cons[i]] or [0]) if base else 0
        es[i] = max([own] + [es[p] + dur[p] for p in preds[i]])
    end = max(es[i] + dur[i] for i in ids)
    succ = {i: [j for j in ids if i in preds[j]] for i in ids}
    lf: dict[str, int] = {}
    for i in reversed(order):
        lf[i] = min([end] + [lf[j] - dur[j] for j in succ[i]])
    floats = {
        i: {
            "total_float": lf[i] - dur[i] - es[i],
            "free_float": min([end] + [es[j] for j in succ[i]]) - es[i] - dur[i],
        }
        for i in ids
    }
    path = [i for i in order if floats[i]["total_float"] == 0]
    return {
        "state": "computed",
        "path": path,
        "project_days": end,
        "counted_from": counted_from,
        "floats": floats,
        "missing_duration": [],
    }


# ------------------------------------------------------------------------------------------------------------ the date check

_MONTHS = {
    m: i + 1
    for i, m in enumerate(
        (
            "jan",
            "feb",
            "mar",
            "apr",
            "may",
            "jun",
            "jul",
            "aug",
            "sep",
            "oct",
            "nov",
            "dec",
        )
    )
}
_MONTH = r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
_NOT_AFTER = r"(?<![\d/-])(?<!\d\.)"  # a date is not the tail of a longer number, a slash/dash chain or a version like 1.04/03/2031
_NOT_BEFORE = r"(?![\d/-])(?!\.\d)"
#: day, month and year of one printed date stay on ONE line: page text and the "\n"-joined passages put a number at a line's end
#: above a "March 2031" heading ("Page 4\nMarch 2031"), which is never the date 4 March 2031 (review B of #2234)
_SAME_LINE = r"[ \t\u00a0-]"
#: ONE matcher for every printed form (owner order W19: format-equivalent; one function for every visual path that checks a date):
#: 2031-03-04, 04/03/2031 (also . and -), 4 March 2031, March 4, 2031, 04-Mar-2031, and 04-Mar-31 (a two-digit year).
_DATE_FORMS = (
    (re.compile(_NOT_AFTER + r"(\d{4})-(\d{1,2})-(\d{1,2})" + _NOT_BEFORE), ("y", "m", "d")),
    (re.compile(_NOT_AFTER + r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})" + _NOT_BEFORE), ("d", "m", "y")),
    # dotted only with two-digit day and month: "Clause 4.1.2031" / "Table 4.12.2031" are clause numbers, never dates (review B of #2234)
    (re.compile(_NOT_AFTER + r"(\d{2})\.(\d{2})\.(\d{4})" + _NOT_BEFORE), ("d", "m", "y")),
    (re.compile(_NOT_AFTER + r"(\d{1,2})[/-](\d{1,2})[/-](\d{2})" + _NOT_BEFORE), ("d", "m", "yy")),
    (
        re.compile(
            _NOT_AFTER
            + r"(\d{1,2})(?:st|nd|rd|th)?" + _SAME_LINE + r"+"
            + _MONTH
            + r"\.?[ \t\u00a0,-]+(\d{4})(?!\d)",
            re.IGNORECASE,
        ),
        ("d", "M", "y"),
    ),
    (
        # a two-digit year only in the printed "04-Mar-31" shape: "4 March 12 pieces" is never a date
        re.compile(
            _NOT_AFTER + r"(\d{1,2})-" + _MONTH + r"\.?-(\d{2})" + _NOT_BEFORE,
            re.IGNORECASE,
        ),
        ("d", "M", "yy"),
    ),
    (
        re.compile(
            _MONTH + r"\.?[ \t\u00a0]+(\d{1,2})(?:st|nd|rd|th)?,?[ \t\u00a0]+(\d{4})(?!\d)", re.IGNORECASE
        ),
        ("M", "d", "y"),
    ),
)
_YEARS = re.compile(r"(?<![\d/-])(19|20)\d{2}(?![\d/-])")
ASSUMED_DAY_FIRST = "day-first order assumed"
TWO_DIGIT_YEAR = "2-digit year read as {cc}yy"
#: "N days" with any qualifier written before or after "day(s)": "20 working days", "20 working-days", "20-working-day",
#: "20 days (working)", "20 business days", "20 work days", "20 calendar days". Group 2 / group 3: the qualifier.
_QUALIFIER = r"calendar|working|work|business"
_DAYS = re.compile(
    r"(?<![\d.])(\d{1,4})(?:\s*|-)(?:\(?\s*(" + _QUALIFIER + r")\s*\)?[\s-]*)?days?\b"
    r"(?:[\s,-]*\(?\s*(" + _QUALIFIER + r")\b)?",
    re.IGNORECASE,
)


def _qualifier(m: re.Match) -> str:
    return (m.group(2) or m.group(3) or "").lower()


def dates_in(text: str) -> set[str]:
    """Every calendar date printed in a passage, as ISO, whatever its form (`_DATE_FORMS`)."""
    return set(dates_found(text))


def _century(text: str) -> int | None:
    """The century the passage's own four-digit years agree on (20 for 2031); None when it has none or they differ."""
    centuries = {int(m.group(1)) for m in _YEARS.finditer(text)}
    return centuries.pop() if len(centuries) == 1 else None


def _reads(text: str):
    """(order, parts) of every date-shaped string, before any decision about it."""
    for rx, order in _DATE_FORMS:
        for m in rx.finditer(text):
            yield order, dict(zip(order, m.groups(), strict=True))


def dates_found(text: str) -> dict[str, frozenset[str]]:
    """`dates_in` with, for each date, the labels it must carry: "day-first order assumed" (a numeric date whose day and month are
    both 12 or less) and "2-digit year read as 20yy". A date printed plainly anywhere in the passage carries none (the labels are
    kept only when EVERY reading of it carries them). Refused, so never found: a numeric date whose order the passage itself
    contradicts (one date only day-first, another only month-first), a two-digit year in a numeric date whose day is not above 12
    (04/03/31 is also 31 March 2004 or 3 April 2031), a two-digit year no century can be given to (only 20yy up to 69 unless the
    passage's own four-digit years name the century), and anything that is not a calendar date (31.02.2031)."""
    text = text or ""
    reads = list(_reads(text))
    day_first = any(o[:2] == ("d", "m") and int(p["d"]) > 12 for o, p in reads)
    month_first = any(o[:2] == ("d", "m") and int(p["m"]) > 12 and int(p["d"]) <= 12 for o, p in reads)
    mixed = day_first and month_first
    century = _century(text)
    out: dict[str, frozenset[str]] = {}
    for order, parts in reads:
        labels: set[str] = set()
        try:
            numeric = order[:2] == ("d", "m")
            if numeric and int(parts["d"]) <= 12 and int(parts["m"]) <= 12:
                if mixed:
                    continue  # the passage prints both orders: this one cannot be read
                labels.add(ASSUMED_DAY_FIRST)
            year = parts.get("y")
            if year is None and "yy" in parts:
                yy = int(parts["yy"])
                if numeric and (int(parts["d"]) <= 12 or mixed):
                    continue  # could be month first or year first: never read
                cc = century if century is not None else (20 if yy <= 69 else None)
                if cc is None:
                    continue
                year = cc * 100 + yy
                labels.add(TWO_DIGIT_YEAR.format(cc=cc))
            month = _MONTHS[parts["M"][:3].lower()] if "M" in parts else int(parts["m"])
            iso = date(int(year), month, int(parts["d"])).isoformat()
        except (ValueError, KeyError):
            continue  # not a calendar date (31.02.2031): nothing found, never guessed
        out[iso] = out[iso] & frozenset(labels) if iso in out else frozenset(labels)
    return out


def durations_in(text: str) -> set[int]:
    """Every CALENDAR "N days" (or "N calendar days", "N-day") printed in a passage. Working or business days are never a calendar
    duration: they are `working_days_in`, and a match there is "not found" with that said."""
    return {
        int(m.group(1))
        for m in _DAYS.finditer(text or "")
        if _qualifier(m) in ("", "calendar")
    }


def working_days_in(text: str) -> set[int]:
    """Every "N working / work / business days" printed in a passage."""
    return {
        int(m.group(1))
        for m in _DAYS.finditer(text or "")
        if _qualifier(m) not in ("", "calendar")
    }


def _named(sources: list[int], passages: list[dict]) -> list[int]:
    return [n for n in sources if 1 <= n <= len(passages)]


def _stated_values(item: dict, date_keys: tuple[str, ...]) -> list[tuple[str, str]]:
    vals = [(k, item[k]) for k in date_keys if item.get(k)]
    if item.get("duration_days") is not None and not item.get("milestone"):
        vals.append(("duration_days", str(item["duration_days"])))
    return vals


def date_status(
    item: dict,
    date_keys: tuple[str, ...],
    block_sources: list[int],
    passages: list[dict],
    owner_dates: frozenset[str] = frozenset(),
) -> dict:
    """The check of the values one task, event or anchor gives (whatever its basis: a value the AI calls "calculated" is checked
    like a stated one; only a value code itself works out is "calculated"): found / not found / owner assumption / no source /
    no values, the values not found, and the sources looked in.

    `owner_dates` (W19 F2, `chat_project_facts`): the dates of the person-confirmed project facts this turn gave the AI and the
    dates code calculated from them. Such a date the cited sources do not print is an OWNER ASSUMPTION whatever basis the AI wrote
    (listed under "assumed"), never "found in the source"; a block with no source at all is one too when every value is such a
    date."""
    basis = item.get("date_basis") or item.get("basis") or "stated"
    if basis == "owner assumption":
        return {
            "status": "owner_assumption",
            "not_found": [],
            "found": [],
            "looked_in": [],
        }
    looked = _named(item.get("sources") or block_sources, passages)
    values = _stated_values(item, date_keys)
    if not values:
        return {
            "status": "no_values",
            "not_found": [],
            "found": [],
            "looked_in": looked,
        }
    assumed = [(k, v) for k, v in values if k != "duration_days" and v in owner_dates]
    if not looked and (not assumed or len(assumed) < len(values)):
        return {
            "status": "no_source",
            "not_found": [f"{k} {v}" for k, v in values if (k, v) not in assumed],
            "found": [],
            "looked_in": [],
            **({"assumed": [f"{k} {v} ({OWNER_DATE_WORDS})" for k, v in assumed]} if assumed else {}),
        }
    text = "\n".join(str(passages[n - 1].get("text") or "") for n in looked)
    seen_dates, seen_days, working = (
        dates_found(text),
        durations_in(text),
        working_days_in(text),
    )
    found, not_found, kept = [], [], []
    for k, v in values:
        if k == "duration_days":
            hit, words = int(v) in seen_days, f"duration {v} days"
            if not hit and int(v) in working:
                words += f" (the source states {v} working days, not calendar days)"
        else:
            hit, words = v in seen_dates, f"{k} {v}"
            if hit:
                for label in sorted(seen_dates[v]):
                    words += f" ({label})"
            elif (k, v) in assumed:  # W19 F2: a project fact's date (or one code calculated from it) the sources do not print
                kept.append(f"{k} {v} ({OWNER_DATE_WORDS})")
                continue
        (found if hit else not_found).append(words)
    out = {
        "status": "stated_not_found" if not_found else "owner_assumption" if kept else "stated_found",
        "not_found": not_found,
        "found": found,
        "looked_in": looked,
    }
    if kept:
        out["assumed"] = kept
    return out


#: How a date of the turn's project facts (or calculated by code from one) is said when the cited sources do not print it (W19 F2).
OWNER_DATE_WORDS = "a person-confirmed project fact, or a date calculated by code from one; not from the source"


def _words(spec: dict) -> list[str]:
    items = spec.get("tasks") or spec.get("events") or []
    groups = spec.get("groups") or spec.get("lanes") or []
    return [
        spec.get("title") or "",
        *spec.get("notes", []),
        *(x["label"] for x in [*items, *groups, *spec.get("anchors", [])]),
    ]


def _overall(statuses: list[str], words: dict, any_source: bool) -> str:
    if (
        "stated_not_found" in statuses
        or "no_source" in statuses
        or "calculated_unchecked" in statuses
        or "calculated_from_assumption" in statuses
        or "owner_assumption"
        in statuses  # an owner's provisional date is never "found": it stays to be checked
        or words["state"] == "missing"
    ):
        return "missing" if any_source else "no_source"
    if "stated_found" in statuses or words["state"] == "found":
        return "found"
    return "no_numbers"


def _task_record(t: dict, got: dict, status: dict, floats: dict) -> dict:
    rec = {
        "start": _s(got["start_d"]),
        "finish": _s(got["finish_d"]),
        "duration_days": got["duration_days"],
        "basis": t["date_basis"],
        **status,
        "calculated": got["calculated"],
        "how": got["how"],
        "conflicts": got["conflicts"],
        "ai_differs": got["ai_differs"],
    }
    rec["from_unchecked"] = got["from_unchecked"]
    rec["from_assumption"] = got["from_assumption"]
    if got.get("by_ai"):
        rec["status"] = "calculated_by_ai"
    elif got["calculated"] and got["from_unchecked"]:
        rec["status"] = "calculated_unchecked"
    elif t["date_basis"] == "owner assumption" or status["status"] == "owner_assumption":
        pass  # its own dates are the owner's (or a project fact's, W19 F2): "owner assumption", visibly
    elif got["calculated"] and got["from_assumption"]:
        rec["status"] = "calculated_from_assumption"
    elif got["calculated"] and (
        status["status"] == "no_values" or t["date_basis"] == "calculated"
    ):
        rec["status"] = "calculated"
    if t["id"] in floats:
        rec.update(floats[t["id"]], critical=floats[t["id"]]["total_float"] == 0)
    return rec


_UNCHECKED = ("stated_not_found", "no_source")


def _input_keys(t: dict) -> tuple[str, ...]:
    """The dates of a task that are inputs to check: all of them, except the start and finish of a task the AI marked
    "calculated" (code works those out itself; where the AI's own value differs it is labelled, `_ai_differs`)."""
    if t["date_basis"] == "calculated":
        return tuple(k for k in _TASK_DATES if k not in ("start", "finish"))
    return _TASK_DATES


def check(kind: str, spec: dict, passages: list[dict], owner_dates: frozenset[str] = frozenset()) -> dict:
    """The server's stored check of a gantt or timeline block (without its hash): the state the screen's number note reads, the
    numbers written in its words, and `schedule`: each task's (event's, anchor's) dates and status, the critical path.
    `owner_dates`: see `date_status` (W19 F2)."""
    srcs = spec["sources"]
    words = check_numbers(
        [n for w in _words(spec) for n in numbers_in(w)], srcs, passages
    )
    anchors = {
        a["id"]: date_status(a, ("date",), srcs, passages, owner_dates)
        for a in spec.get("anchors", [])
    }
    sched: dict = {"convention": CONVENTION, "anchors": anchors}
    if kind == "gantt":
        inputs = {
            t["id"]: date_status(t, _input_keys(t), srcs, passages, owner_dates)
            for t in spec["tasks"]
        }
        bad = {i for i, r in {**inputs, **anchors}.items() if r["status"] in _UNCHECKED}
        assumed = {
            i
            for i, r in {**inputs, **anchors}.items()
            if r["status"] == "owner_assumption"
        }
        dates = schedule_dates(spec, frozenset(bad), frozenset(assumed))
        cp = critical_path(spec, dates)
        floats = cp.get("floats", {})
        sched["tasks"] = {
            t["id"]: _task_record(t, dates[t["id"]], inputs[t["id"]], floats)
            for t in spec["tasks"]
        }
        sched["critical_path"] = {k: v for k, v in cp.items() if k != "floats"}
        if (
            cp["state"] == "computed"
        ):  # a path from a duration or date not found in the source is never plain "by code"
            sched["critical_path"]["from_unchecked"] = bool(bad)
            sched["critical_path"]["from_assumption"] = bool(assumed)
        sched["undated"] = [
            i for i, r in sched["tasks"].items() if not r["start"] and not r["finish"]
        ]
        statuses = [r["status"] for r in sched["tasks"].values()]
    else:
        sched["events"] = {
            e["id"]: date_status(e, ("date",), srcs, passages, owner_dates) for e in spec["events"]
        }
        sched["undated"] = [e["id"] for e in spec["events"] if not e.get("date")]
        statuses = [r["status"] for r in sched["events"].values()]
    statuses += [r["status"] for r in anchors.values()]
    any_source = bool(_named(srcs, passages)) or any(
        r["looked_in"]
        for r in [*anchors.values(), *(sched.get("tasks") or sched["events"]).values()]
    )
    return {**words, "state": _overall(statuses, words, any_source), "schedule": sched}
