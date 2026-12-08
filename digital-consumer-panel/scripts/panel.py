"""Collect the host AI's choices for one fresh, local image panel."""
import argparse
import json
from pathlib import Path
import random
import shutil
import sqlite3
import sys
from collections import Counter
from contextlib import closing

from report import image_size, write_report

PANEL_SIZE = 500
PROFILES = Path(__file__).resolve().parents[1] / "assets" / "profiles.jsonl"
DATABASE = "session.sqlite3"


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def field(record, key):
    value = record.get(key) if isinstance(record, dict) else None
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{key} 须为非空文本")
    return value.strip()


def load_profiles():
    cards = [json.loads(line) for line in PROFILES.read_text(encoding="utf-8").splitlines() if line.strip()]
    ids = [field(card, "id") for card in cards]
    if len(cards) != PANEL_SIZE or len(set(ids)) != PANEL_SIZE:
        raise ValueError("技能画像库须含 500 个不同编号")
    return cards


def read_candidates(manifest_path, manifest):
    items = manifest.get("candidates")
    if not isinstance(items, list) or not 2 <= len(items) <= 12:
        raise ValueError("每轮需要 2–12 款独立候选图")
    result = []
    used = set()
    for item in items:
        candidate = {key: field(item, key) for key in ("id", "name", "style")}
        if candidate["id"] in used:
            raise ValueError(f"候选编号重复：{candidate['id']}")
        used.add(candidate["id"])
        evidence = item.get("evidence")
        if not isinstance(evidence, list) or not evidence or any(not isinstance(x, str) or not x.strip() for x in evidence):
            raise ValueError(f"{candidate['id']} 缺少可见图片线索")
        candidate["evidence"] = list(dict.fromkeys(x.strip() for x in evidence))
        source = (manifest_path.parent / field(item, "image")).resolve()
        extension, _, _ = image_size(source.read_bytes())
        result.append((candidate, source, "." + extension))
    return result


def init(args):
    path = Path(args.manifest).resolve()
    manifest = read_json(path)
    scene = field(manifest, "scene")
    inputs = read_candidates(path, manifest)
    cards = load_profiles()
    run = Path(args.run)
    run.parent.mkdir(parents=True, exist_ok=True)
    run.mkdir(mode=0o700)  # Existing runs, even empty directories, are never reused.
    try:
        images = run / "images"
        images.mkdir()
        candidates = []
        for position, (candidate, source, extension) in enumerate(inputs, 1):
            target = images / f"{position:03}{extension}"
            shutil.copyfile(source, target)
            candidate["image"] = target.relative_to(run).as_posix()
            candidates.append(candidate)

        with closing(sqlite3.connect(run / ".initializing")) as db, db:
            db.executescript("""
                CREATE TABLE setup (scene TEXT NOT NULL, candidates TEXT NOT NULL);
                CREATE TABLE profiles (
                    id TEXT PRIMARY KEY, position INTEGER UNIQUE NOT NULL,
                    card TEXT NOT NULL, presentation TEXT NOT NULL
                );
                CREATE TABLE ballots (
                    id TEXT PRIMARY KEY REFERENCES profiles(id), choice TEXT NOT NULL,
                    evidence TEXT NOT NULL, reason TEXT NOT NULL, suggestion TEXT NOT NULL
                );
            """)
            db.execute("INSERT INTO setup VALUES (?, ?)", (scene, json.dumps(candidates, ensure_ascii=False)))
            order = [c["id"] for c in candidates]
            shuffle = random.SystemRandom()
            for position, card in enumerate(cards):
                shift = position % len(order)
                if shift == 0:
                    shuffle.shuffle(order)
                presentation = order[shift:] + order[:shift]
                db.execute("INSERT INTO profiles VALUES (?, ?, ?, ?)", (
                    card["id"], position + 1, json.dumps(card, ensure_ascii=False), json.dumps(presentation)))
        (run / ".initializing").rename(run / DATABASE)
    except BaseException:
        shutil.rmtree(run)
        raise
    return {"run": str(run.resolve()), "profiles": len(cards), "candidates": len(inputs), "submitted": 0}


def connect(run):
    uri = (Path(run) / DATABASE).resolve().as_uri()
    db = sqlite3.connect(uri + "?mode=rw", uri=True, timeout=30)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


def setup(db, run):
    row = db.execute("SELECT scene, candidates FROM setup").fetchone()
    candidates = json.loads(row["candidates"])
    for candidate in candidates:
        candidate["image"] = str((Path(run) / candidate["image"]).resolve())
    return row["scene"], candidates


def progress(db):
    return db.execute("SELECT count(*) FROM ballots").fetchone()[0]


def batch(args, db):
    scene, candidates = setup(db, args.run)
    records = db.execute("""
        SELECT p.card, p.presentation FROM profiles p LEFT JOIN ballots b USING (id)
        WHERE b.id IS NULL AND p.position BETWEEN ? AND ? ORDER BY p.position LIMIT ?
    """, (args.start, args.stop, args.size))
    cards = []
    for record in records:
        card = json.loads(record["card"])
        card["order"] = json.loads(record["presentation"])
        cards.append(card)
    return {"scene": scene, "candidates": candidates, "submitted": progress(db), "total": PANEL_SIZE, "profiles": cards}


def submit(args, db):
    ballots = read_json(args.file)
    if not isinstance(ballots, list) or not ballots or len(ballots) > PANEL_SIZE:
        raise ValueError("提交文件须为 1–500 张选票组成的 JSON 列表")
    _, candidates = setup(db, args.run)
    cues = {candidate["id"]: candidate["evidence"] for candidate in candidates}
    valid_ids = {row[0] for row in db.execute("SELECT id FROM profiles")}
    seen = set()
    added = 0
    with db:
        db.execute("BEGIN IMMEDIATE")
        for ballot in ballots:
            voter, choice, evidence, reason, suggestion = (field(ballot, key) for key in (
                "id", "choice", "evidence", "reason", "suggestion"))
            if voter not in valid_ids or voter in seen:
                raise ValueError(f"画像编号未知或在本批重复：{voter}")
            seen.add(voter)
            if choice not in cues or evidence not in cues[choice]:
                raise ValueError(f"{voter} 的候选或可见线索不属于该款")
            new = (choice, evidence, reason, suggestion)
            previous = db.execute("SELECT choice, evidence, reason, suggestion FROM ballots WHERE id=?", (voter,)).fetchone()
            if previous:
                if tuple(previous) != new:
                    raise ValueError(f"{voter} 已提交其他选票，本批未写入")
            else:
                db.execute("INSERT INTO ballots VALUES (?, ?, ?, ?, ?)", (voter, *new))
                added += 1
    return {"added": added, "identical": len(ballots) - added, "submitted": progress(db), "total": PANEL_SIZE}


def finished_counts(db):
    submitted = progress(db)
    if submitted != PANEL_SIZE:
        raise ValueError(f"已收 {submitted}/{PANEL_SIZE} 票，还需 {PANEL_SIZE - submitted} 票")
    return Counter(dict(db.execute("SELECT choice, count(*) FROM ballots GROUP BY choice")))


def summary(args, db):
    counts = finished_counts(db)
    scene, candidates = setup(db, args.run)
    rankings = []
    for candidate in sorted(candidates, key=lambda c: (-counts[c["id"]], c["id"])):
        cid = candidate["id"]
        evidence = dict(db.execute(
            "SELECT evidence, count(*) AS total FROM ballots WHERE choice=? GROUP BY evidence ORDER BY total DESC, evidence", (cid,)))
        votes = counts[cid]
        rank = 1 + sum(n > votes for n in counts.values())
        rankings.append({"rank": rank, "id": cid, "name": candidate["name"], "style": candidate["style"], "votes": votes,
                         "share": f"{votes / PANEL_SIZE:.1%}", "evidence_counts": evidence})
    return {"scene": scene, "submitted": PANEL_SIZE, "rankings": rankings}


def feedback(args, db):
    _, candidates = setup(db, args.run)
    if args.choice not in {c["id"] for c in candidates}:
        raise ValueError(f"未找到候选：{args.choice}")
    if args.offset < 0:
        raise ValueError("offset 须为非负整数")
    total = db.execute("SELECT count(*) FROM ballots WHERE choice=?", (args.choice,)).fetchone()[0]
    records = db.execute("""
        SELECT b.id, b.evidence, b.reason, b.suggestion FROM ballots b JOIN profiles p USING (id)
        WHERE b.choice=? ORDER BY p.position LIMIT ? OFFSET ?
    """, (args.choice, args.size, args.offset))
    rows = [dict(row) for row in records]
    offset = args.offset + len(rows)
    return {"choice": args.choice, "total": total, "offset": args.offset,
            "next_offset": offset if offset < total else None, "feedback": rows}


def export(args, db):
    counts = finished_counts(db)
    _, candidates = setup(db, args.run)
    notes = read_json(args.notes)
    ids = {c["id"] for c in candidates}
    if not isinstance(notes, dict) or set(notes) != ids:
        raise ValueError("每款候选须有一条本轮反馈汇总")
    for candidate_id in ids:
        for key in ("summary", "pros", "issues", "advice"):
            field(notes[candidate_id], key)
    out = Path(args.out).resolve()
    if out.suffix.lower() != ".xlsx":
        raise ValueError("报告文件名须以 .xlsx 结尾")
    write_report(out, candidates, {cid: counts[cid] for cid in ids}, notes)
    return {"report": str(out), "submitted": PANEL_SIZE, "candidates": len(candidates)}


def positive(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("须为正整数")
    return number


def main():
    parser = argparse.ArgumentParser(description="收集 AI 针对本轮图片做出的逐人选择")
    commands = parser.add_subparsers(dest="command", required=True)
    items = {name: commands.add_parser(name) for name in ("init", "batch", "submit", "summary", "feedback", "export")}
    for command in items.values():
        command.add_argument("--run", required=True)
    items["init"].add_argument("--manifest", required=True)
    items["batch"].add_argument("--size", type=positive, default=20)
    items["batch"].add_argument("--start", type=positive, default=1)
    items["batch"].add_argument("--stop", type=positive, default=PANEL_SIZE)
    items["submit"].add_argument("--file", required=True)
    items["feedback"].add_argument("--choice", required=True)
    items["feedback"].add_argument("--offset", type=int, default=0)
    items["feedback"].add_argument("--size", type=positive, default=50)
    items["export"].add_argument("--notes", required=True)
    items["export"].add_argument("--out", required=True)
    args = parser.parse_args()
    if args.command == "init":
        result = init(args)
    else:
        operations = {"batch": batch, "submit": submit, "summary": summary, "feedback": feedback, "export": export}
        with closing(connect(args.run)) as db:
            result = operations[args.command](args, db)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        main()
    except (OSError, ValueError, sqlite3.Error) as error:
        print(f"错误：{error}", file=sys.stderr)
        sys.exit(1)
